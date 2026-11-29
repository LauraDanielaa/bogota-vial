"""Herramientas del chatbot: consultas fijas y seguras que el LLM puede pedir.

El modelo nunca escribe SQL. Solo elige una herramienta y sus parámetros; aquí se validan
(listas cerradas, límites, localidad resuelta contra la base) y se ejecuta SQL fijo con
parámetros. Cada resultado es pequeño (máx. LIMITE_MAX filas) para cuidar la cuota de tokens.

Nunca se devuelve el puntaje del modelo de atípicos. El contratista solo aparece en el
detalle de una obra (es un dato público del visor del IDU y de SECOP II).
"""

import unicodedata
from datetime import date, datetime
from decimal import Decimal

from app.db import fetch_all, fetch_one
from app.routers.atipicos import atipicos_disponible, fuente_atipicos
from app.routers.dashboard import ESTADOS, NOMBRE_LOCALIDAD
from app.routers.modelo import NOTA_RIESGO, UMBRALES, fuentes_riesgo

LIMITE_MAX = 10
NIVELES_RIESGO = ["Alto", "Medio", "Bajo", "Prorrogada", "No aplica", "Sin dato", "Sin calcular"]


class ErrorHerramienta(ValueError):
    """Parámetro inválido: el mensaje se le devuelve al modelo para que corrija la llamada."""


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def _norm(texto) -> str:
    """'Engativá ' -> 'engativa' (sin tildes, minúsculas, sin espacios extra)."""
    t = unicodedata.normalize("NFD", str(texto or ""))
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").lower().split())


def _json(v):
    """Decimal, fechas y estructuras anidadas -> tipos que se pueden pasar a JSON."""
    if isinstance(v, Decimal):
        return round(float(v), 2)
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    if isinstance(v, dict):
        return {k: _json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json(x) for x in v]
    return v


def _limite(limite) -> int:
    try:
        n = int(limite or 5)
    except (TypeError, ValueError):
        n = 5
    return max(1, min(n, LIMITE_MAX))


def _orden(orden) -> str:
    return "ASC" if str(orden or "").lower() in ("asc", "ascendente", "menor") else "DESC"


def resolver_localidad(texto):
    """Nombre o código de localidad -> (código, nombre). None si no se pidió localidad."""
    if texto is None or str(texto).strip() == "":
        return None
    filas = fetch_all("SELECT localidad_codigo AS codigo, localidad_nombre AS nombre FROM v_localidad_stats")
    q = _norm(texto).removeprefix("localidad de ").removeprefix("localidad ")
    for f in filas:
        nombre = NOMBRE_LOCALIDAD.get(f["codigo"], f["nombre"])
        if q in (_norm(f["codigo"]), _norm(f["codigo"]).lstrip("0"), _norm(nombre), _norm(f["nombre"])):
            return f["codigo"], nombre
    parecidas = [f for f in filas if q and q in _norm(NOMBRE_LOCALIDAD.get(f["codigo"], f["nombre"]))]
    if len(parecidas) == 1:
        f = parecidas[0]
        return f["codigo"], NOMBRE_LOCALIDAD.get(f["codigo"], f["nombre"])
    opciones = ", ".join(NOMBRE_LOCALIDAD.get(f["codigo"], f["nombre"]) for f in filas)
    raise ErrorHerramienta(f"No encontré la localidad '{texto}'. Localidades válidas: {opciones}.")


def _estado(texto):
    if texto is None or str(texto).strip() == "":
        return None
    for e in ESTADOS:
        if _norm(texto) in (_norm(e), _norm(e) + "s", _norm(e).rstrip("a") + "as"):
            return e
    raise ErrorHerramienta(f"Estado no válido: '{texto}'. Usa uno de: {', '.join(ESTADOS)}.")


def _nivel(texto):
    if texto is None or str(texto).strip() == "":
        return None
    for n in NIVELES_RIESGO:
        if _norm(texto) in (_norm(n), "riesgo " + _norm(n)):
            return n
    raise ErrorHerramienta(f"Nivel de riesgo no válido: '{texto}'. Usa uno de: {', '.join(NIVELES_RIESGO)}.")


def _con_localidad(f):
    f = dict(f)
    f["localidad"] = NOMBRE_LOCALIDAD.get(f.pop("localidad_codigo", None)) or (f.pop("localidad_nombre", None) or "")
    f.pop("localidad_nombre", None)
    return f


# Consulta base de obras: estado, atraso, riesgo y marca de atípico (mismo cruce que /obras/mapa)
def _sql_obras(where: str, orden: str = "s.objectid", limite: str = "%(limite)s") -> str:
    f = fuentes_riesgo()
    return f"""
        SELECT s.objectid, s.nombre, s.localidad_codigo, s.localidad_nombre, s.estado_seguimiento,
               s.avance_programado, s.avance_ejecutado, s.brecha_pp AS atraso_pp,
               s.valor_contrato, s.fecha_fin,
               coalesce(r.nivel, 'Sin calcular') AS riesgo_nivel,
               r.probabilidad AS riesgo_probabilidad,
               (a.id_contrato IS NOT NULL) AS contrato_atipico
        FROM v_obras_seguimiento s
        LEFT JOIN {f["riesgo_obra"]} r ON r.objectid = s.objectid AND r.version = {f["version"]}
        LEFT JOIN {fuente_atipicos()} a ON a.id_contrato = s.secop_id_contrato
        WHERE {where}
        ORDER BY {orden}
        LIMIT {limite}
    """


# ---------------------------------------------------------------------------
# Herramientas
# ---------------------------------------------------------------------------
def resumen_general(localidad=None):
    loc = resolver_localidad(localidad)
    fila = fetch_one("SELECT * FROM fn_indicadores_obras(%(loc)s)", {"loc": loc[0] if loc else None})
    return {"ambito": loc[1] if loc else "Toda Bogotá", **_json(fila)}


CRITERIOS_OBRAS = {
    "atraso": "s.brecha_pp",
    "avance_ejecutado": "s.avance_ejecutado",
    "valor_contrato": "s.valor_contrato",
    "fecha_fin": "s.fecha_fin",
    "riesgo": "r.probabilidad",
}


def ranking_obras(criterio="atraso", orden="desc", localidad=None, estado_seguimiento=None, nivel_riesgo=None,
                  limite=5):
    if criterio not in CRITERIOS_OBRAS:
        raise ErrorHerramienta(f"Criterio no válido: '{criterio}'. Usa uno de: {', '.join(CRITERIOS_OBRAS)}.")
    loc = resolver_localidad(localidad)
    estado = _estado(estado_seguimiento)
    nivel = _nivel(nivel_riesgo)
    expr = CRITERIOS_OBRAS[criterio]
    where = f"""{expr} IS NOT NULL
        AND (%(loc)s::text IS NULL OR s.localidad_codigo = %(loc)s)
        AND (%(estado)s::text IS NULL OR s.estado_seguimiento = %(estado)s)
        AND (%(nivel)s::text IS NULL OR coalesce(r.nivel, 'Sin calcular') = %(nivel)s)"""
    params = {"loc": loc[0] if loc else None, "estado": estado, "nivel": nivel, "limite": _limite(limite)}
    filas = fetch_all(_sql_obras(where, f"{expr} {_orden(orden)}, s.objectid"), params)
    total = fetch_one(f"SELECT count(*) AS n FROM ({_sql_obras(where, 's.objectid', 'ALL')}) t", params)["n"]
    return {
        "criterio": criterio, "orden": _orden(orden).lower(), "localidad": loc[1] if loc else "Toda Bogotá",
        "estado_seguimiento": estado, "nivel_riesgo": nivel,
        "total_que_cumplen": total, "mostradas": len(filas),
        "obras": [_con_localidad(_json(f)) for f in filas],
    }


CRITERIOS_LOCALIDADES = ["n_obras", "n_contratos", "valor_total", "avance_ejecutado_promedio",
                         "n_suspendidas", "n_terminadas", "n_en_ejecucion"]


def ranking_localidades(criterio="n_obras", orden="desc", limite=5):
    if criterio not in CRITERIOS_LOCALIDADES:
        raise ErrorHerramienta(f"Criterio no válido: '{criterio}'. Usa uno de: {', '.join(CRITERIOS_LOCALIDADES)}.")
    filas = fetch_all(
        f"""
        SELECT localidad_codigo, localidad_nombre, n_obras, n_contratos, valor_total,
               avance_ejecutado_promedio, n_en_ejecucion, n_suspendidas, n_terminadas
        FROM v_localidad_stats
        WHERE {criterio} IS NOT NULL
        ORDER BY {criterio} {_orden(orden)}, localidad_nombre
        LIMIT %(limite)s
        """,
        {"limite": _limite(limite)},
    )
    return {"criterio": criterio, "localidades": [_con_localidad(_json(f)) for f in filas]}


def buscar_obras(texto, limite=5):
    q = _norm(texto)
    if len(q) < 3:
        raise ErrorHerramienta("El texto de búsqueda debe tener al menos 3 letras.")
    filas = fetch_all(
        "SELECT objectid, nombre, contrato, contratista, localidad_codigo, localidad_nombre, estado_seguimiento, "
        "avance_ejecutado FROM v_obras_seguimiento ORDER BY objectid"
    )
    encontradas = [f for f in filas if any(q in _norm(f[c]) for c in ("nombre", "contrato", "contratista"))]
    return {
        "texto": texto, "total_encontradas": len(encontradas),
        "obras": [_con_localidad(_json({k: v for k, v in f.items() if k != "contratista"}))
                  for f in encontradas[:_limite(limite)]],
    }


def detalle_obra(objectid):
    try:
        oid = int(objectid)
    except (TypeError, ValueError):
        raise ErrorHerramienta("objectid debe ser un número (sale de ranking_obras o buscar_obras).") from None
    f = fuentes_riesgo()
    fila = fetch_one(
        f"""
        SELECT s.objectid, s.nombre, s.etapa, s.contrato, s.contrato_tipo AS tipo_contrato,
               s.contratista, s.interventoria_contratista AS interventoria,
               s.localidad_codigo, s.localidad_nombre, s.estado_contrato, s.estado_seguimiento,
               s.avance_programado, s.avance_ejecutado, s.brecha_pp AS atraso_pp,
               s.valor_contrato, s.total_pagado, s.fecha_inicio, s.fecha_fin, s.secop_url,
               c.dias_adicionados,
               coalesce(r.nivel, 'Sin calcular') AS riesgo_nivel, r.probabilidad AS riesgo_probabilidad,
               r.factores AS riesgo_factores,
               a.motivos AS motivos_atipico
        FROM v_obras_seguimiento s
        LEFT JOIN clean_secop c ON c.id_contrato = s.secop_id_contrato
        LEFT JOIN {f["riesgo_obra"]} r ON r.objectid = s.objectid AND r.version = {f["version"]}
        LEFT JOIN {fuente_atipicos()} a ON a.id_contrato = s.secop_id_contrato
        WHERE s.objectid = %(id)s
        """,
        {"id": oid},
    )
    if fila is None:
        raise ErrorHerramienta(f"No existe una obra con objectid {oid}.")
    fila = _con_localidad(_json(fila))
    fila["riesgo_factores"] = [x.get("texto") + f" ({x.get('efecto')} el riesgo)" for x in fila["riesgo_factores"] or []]
    fila["contrato_atipico"] = fila["motivos_atipico"] is not None
    fila["motivos_atipico"] = fila["motivos_atipico"] or []
    fila["nota_riesgo"] = NOTA_RIESGO
    return fila


def contar_por_estado(localidad=None):
    loc = resolver_localidad(localidad)
    filas = fetch_all(
        """
        SELECT estado_seguimiento AS estado, count(*) AS n
        FROM v_obras_seguimiento
        WHERE %(loc)s::text IS NULL OR localidad_codigo = %(loc)s
        GROUP BY 1 ORDER BY 2 DESC
        """,
        {"loc": loc[0] if loc else None},
    )
    # Todos los estados, también los que tienen 0: si falta uno, el modelo tiende a tomar la cifra de otro
    conteo = {f["estado"]: f["n"] for f in filas}
    return {"ambito": loc[1] if loc else "Toda Bogotá", "total": sum(conteo.values()),
            "obras_por_estado": {e: conteo.get(e, 0) for e in ESTADOS}}


def contar_por_riesgo(localidad=None):
    loc = resolver_localidad(localidad)
    f = fuentes_riesgo()
    filas = fetch_all(
        f"""
        SELECT coalesce(r.nivel, 'Sin calcular') AS nivel, count(*) AS n
        FROM v_obras_seguimiento s
        LEFT JOIN {f["riesgo_obra"]} r ON r.objectid = s.objectid AND r.version = {f["version"]}
        WHERE %(loc)s::text IS NULL OR s.localidad_codigo = %(loc)s
        GROUP BY 1 ORDER BY 2 DESC
        """,
        {"loc": loc[0] if loc else None},
    )
    conteo = {f["nivel"]: f["n"] for f in filas}
    return {"ambito": loc[1] if loc else "Toda Bogotá", "umbrales": UMBRALES,
            "obras_por_nivel": {n: conteo.get(n, 0) for n in NIVELES_RIESGO}, "nota": NOTA_RIESGO}


def contratos_atipicos(limite=5):
    if not atipicos_disponible():
        return {"ejecutado": False, "nota": "El modelo de contratos atípicos aún no se ha ejecutado."}
    filas = fetch_all(
        """
        SELECT a.referencia, a.tipo_de_contrato AS tipo, a.modalidad_de_contratacion AS modalidad,
               a.valor_contrato, a.plazo_dias, a.dias_adicionados,
               (SELECT coalesce(jsonb_agg(m.e ->> 'texto' ORDER BY m.i), '[]'::jsonb)
                FROM jsonb_array_elements(a.motivos) WITH ORDINALITY m(e, i)) AS motivos,
               EXISTS (SELECT 1 FROM v_obras_seguimiento s WHERE s.secop_id_contrato = a.id_contrato) AS con_obra
        FROM ml_atipicos_contrato a
        WHERE a.es_atipico AND a.ejecucion_id = (SELECT id FROM v_atipicos_ejecucion_activa)
        ORDER BY a.puntaje DESC
        LIMIT %(limite)s
        """,
        {"limite": _limite(limite)},
    )
    total = fetch_one(
        "SELECT n_atipicos, n_contratos FROM v_atipicos_ejecucion_activa"
    )
    return {
        "total_atipicos": total["n_atipicos"] if total else None,
        "contratos_analizados": total["n_contratos"] if total else None,
        "nota": "Atípico = se sale de lo habitual frente a contratos de su tipo y modalidad. "
                "No significa que haya una irregularidad.",
        "contratos": _json(filas),
    }


# ---------------------------------------------------------------------------
# Registro: función + esquema JSON (formato "tools" de la API de OpenAI)
# ---------------------------------------------------------------------------
_LOCALIDAD = {"type": ["string", "null"], "description": "Nombre o código, p. ej. 'Kennedy'."}
_ORDEN = {"type": ["string", "null"], "enum": ["desc", "asc", None], "description": "desc por defecto."}
_LIMITE = {"type": ["integer", "null"], "minimum": 1, "maximum": LIMITE_MAX, "description": "Máx. 10; 5 por defecto."}


def _opcion(valores):
    return {"type": ["string", "null"], "enum": [*valores, None]}


def _tool(nombre, descripcion, propiedades=None, requeridos=None):
    return {"type": "function", "function": {
        "name": nombre, "description": descripcion,
        "parameters": {"type": "object", "properties": propiedades or {}, "required": requeridos or []},
    }}


HERRAMIENTAS = {
    "resumen_general": resumen_general,
    "ranking_obras": ranking_obras,
    "ranking_localidades": ranking_localidades,
    "buscar_obras": buscar_obras,
    "detalle_obra": detalle_obra,
    "contar_por_estado": contar_por_estado,
    "contar_por_riesgo": contar_por_riesgo,
    "contratos_atipicos": contratos_atipicos,
}

# Descripciones cortas: viajan en cada llamada al modelo
ESQUEMAS = [
    _tool("resumen_general", "Totales: obras, avance promedio y cuántas al día, retrasadas, suspendidas, "
          "finalizadas o caducadas. Bogotá o una localidad.", {"localidad": _LOCALIDAD}),
    _tool("ranking_obras", "Obras ordenadas por criterio, con filtros. atraso = programado - ejecutado (pp); "
          "riesgo = probabilidad estimada de prórroga. Sirve también para listar obras de una localidad, "
          "estado o nivel de riesgo.",
          {"criterio": {"type": "string", "enum": list(CRITERIOS_OBRAS)}, "orden": _ORDEN,
           "localidad": _LOCALIDAD, "estado_seguimiento": _opcion(ESTADOS),
           "nivel_riesgo": _opcion(NIVELES_RIESGO), "limite": _LIMITE},
          ["criterio"]),
    _tool("ranking_localidades", "Localidades ordenadas por obras, contratos, valor, avance promedio u obras "
          "suspendidas, terminadas o en ejecución.",
          {"criterio": {"type": "string", "enum": CRITERIOS_LOCALIDADES}, "orden": _ORDEN, "limite": _LIMITE},
          ["criterio"]),
    _tool("buscar_obras", "Busca obras por nombre, número de contrato o contratista.",
          {"texto": {"type": "string"}, "limite": _LIMITE}, ["texto"]),
    _tool("detalle_obra", "Ficha completa de una obra (contrato, contratista, avance, pagos, fechas, riesgo con "
          "factores, atípico). Requiere objectid.", {"objectid": {"type": "integer"}}, ["objectid"]),
    _tool("contar_por_estado", "Obras por estado de seguimiento, en Bogotá o una localidad.",
          {"localidad": _LOCALIDAD}),
    _tool("contar_por_riesgo", "Obras por nivel de riesgo de atraso (estimación), en Bogotá o una localidad.",
          {"localidad": _LOCALIDAD}),
    _tool("contratos_atipicos", "Contratos que el modelo marca como atípicos, con sus motivos.",
          {"limite": _LIMITE}),
]


def ejecutar(nombre: str, argumentos: dict):
    """Ejecuta una herramienta por nombre. Lanza ErrorHerramienta si el nombre o los parámetros no sirven."""
    funcion = HERRAMIENTAS.get(nombre)
    if funcion is None:
        raise ErrorHerramienta(f"No existe la herramienta '{nombre}'.")
    try:
        return funcion(**argumentos)
    except TypeError as e:
        raise ErrorHerramienta(f"Parámetros no válidos para {nombre}: {e}") from None
