"""Endpoints del modelo de contratos atípicos (tablas ml_atipicos_* que llena ml/atipicos).

El backend solo lee la última ejecución exitosa (vista v_atipicos_ejecucion_activa); nunca
recalcula nada. Si el modelo aún no se ha ejecutado, o si las tablas ni siquiera existen,
se responde "ejecutado": false y las obras salen sin marca, sin error.

Estos endpoints nunca devuelven el nombre del contratista ni el puntaje del modelo.
"""

from collections import Counter, defaultdict

import plotly.graph_objects as go
from fastapi import APIRouter

from app.db import fetch_all, fetch_one
from app.routers.dashboard import FUENTE, GRILLA, TEXTO, TEXTO_2, _a_json, _layout, _num_es, _plural

router = APIRouter(prefix="/atipicos", tags=["atipicos"])

NOTA_ATIPICO = (
    "Este contrato se sale de lo habitual frente a {n} contratos del IDU en SECOP II. Que sea atípico no "
    "significa que haya una irregularidad; puede deberse al tamaño o la complejidad de la obra."
)

SQL_EJECUCION_ACTIVA = "(SELECT id FROM v_atipicos_ejecucion_activa)"

# Contratos que tienen obra en el mapa (mismo cruce que /api/obras/mapa)
SQL_CONTRATOS_CON_OBRA = """
    (SELECT DISTINCT s.secop_id_contrato AS id_contrato
     FROM v_obras_mapa m JOIN v_obras_seguimiento s USING (objectid)
     WHERE s.secop_id_contrato IS NOT NULL)
"""


def atipicos_disponible() -> bool:
    """True si la base ya tiene las tablas y la vista del modelo de atípicos (06_ml.sql)."""
    fila = fetch_one(
        "SELECT to_regclass('ml_atipicos_ejecucion') IS NOT NULL "
        "   AND to_regclass('ml_atipicos_contrato') IS NOT NULL "
        "   AND to_regclass('v_atipicos_ejecucion_activa') IS NOT NULL AS ok"
    )
    return bool(fila and fila["ok"])


# Sustituto vacío (mismas columnas, cero filas) para cuando las tablas no existen
_ATIPICOS_VACIA = "(SELECT NULL::text AS id_contrato, NULL::jsonb AS motivos WHERE false)"


def fuente_atipicos() -> str:
    """Subconsulta SQL con los contratos atípicos de la última ejecución exitosa:
    id_contrato y motivos (lista de textos, en orden). Vacía si el modelo no se ha ejecutado."""
    if not atipicos_disponible():
        return _ATIPICOS_VACIA
    return f"""
        (SELECT a.id_contrato,
                (SELECT coalesce(jsonb_agg(m.e ->> 'texto' ORDER BY m.i), '[]'::jsonb)
                 FROM jsonb_array_elements(a.motivos) WITH ORDINALITY m(e, i)) AS motivos
         FROM ml_atipicos_contrato a
         WHERE a.es_atipico AND a.ejecucion_id = {SQL_EJECUCION_ACTIVA})
    """


def _ejecucion_activa():
    if not atipicos_disponible():
        return None
    return fetch_one(
        "SELECT id, version, ejecutado_en, n_contratos, n_marcados_modelo, n_atipicos, estabilidad, parametros "
        "FROM v_atipicos_ejecucion_activa"
    )


@router.get("/ejecucion")
def ultima_ejecucion():
    """Datos de la última ejecución exitosa: fecha, contratos analizados, atípicos y estabilidad.

    Los conteos con obra se calculan con las obras actuales del mapa (varias obras pueden
    compartir un contrato)."""
    e = _ejecucion_activa()
    if e is None:
        return {"ejecutado": False}
    obra = fetch_one(
        f"""
        SELECT count(DISTINCT a.id_contrato) AS contratos, count(*) AS obras
        FROM v_obras_mapa m
        JOIN v_obras_seguimiento s USING (objectid)
        JOIN {fuente_atipicos()} a ON a.id_contrato = s.secop_id_contrato
        """
    )
    return {
        "ejecutado": True,
        "version": e["version"],
        "ejecutado_en": e["ejecutado_en"],
        "n_contratos": e["n_contratos"],
        "n_atipicos": e["n_atipicos"],
        "n_marcados_modelo": e["n_marcados_modelo"],
        # Lo justo para explicar el método en el dashboard (sin semillas ni detalles internos)
        "metodo": {
            "n_arboles": (e["parametros"] or {}).get("n_arboles"),
            "contaminacion": (e["parametros"] or {}).get("contaminacion"),
            "n_variables": len((e["parametros"] or {}).get("variables") or []),
        },
        "n_atipicos_con_obra": obra["contratos"],
        "n_obras_con_contrato_atipico": obra["obras"],
        "estabilidad": None if e["estabilidad"] is None else float(e["estabilidad"]),
        "nota": NOTA_ATIPICO.format(n=e["n_contratos"]),
    }


# ---------------------------------------------------------------------------
# Gráfico de dispersión: valor vs. plazo pactado de todos los contratos
# ---------------------------------------------------------------------------
# Paleta de la sección de ML: contratos comunes en rosado (fondo), los que tienen obra en
# el mapa en carmesí, atípicos en vino y atípicos con obra en coral con borde vino
COLOR_CONTRATO = "#EDB0C2"
COLOR_CON_OBRA = "#A32A55"
COLOR_ATIPICO = "#5A1634"
COLOR_ATIPICO_OBRA = "#FF7A59"

TICKS_PLAZO = [(15, "15 días"), (30, "1 mes"), (90, "3 meses"), (180, "6 meses"), (365, "1 año"),
               (730, "2 años"), (1460, "4 años"), (2920, "8 años")]
TICKS_VALOR = [(10 ** k, t) for k, t in [(6, "$1 M"), (7, "$10 M"), (8, "$100 M"), (9, "$1.000 M"),
                                          (10, "$10.000 M"), (11, "$100.000 M"), (12, "$1 billón"),
                                          (13, "$10 billones")]]


def _figura_dispersion(puntos):
    grupos = [
        # (atípico, con obra, nombre, estilo del marcador)
        (False, False, "Contratos", dict(color=COLOR_CONTRATO, size=6, opacity=0.85)),
        (False, True, "Con obra en el mapa", dict(color=COLOR_CON_OBRA, size=9, symbol="diamond",
                                                  line=dict(color="#fffdf9", width=1))),
        (True, False, "Atípicos", dict(color=COLOR_ATIPICO, size=8, line=dict(color="#fffdf9", width=1))),
        (True, True, "Atípicos con obra en el mapa", dict(color=COLOR_ATIPICO_OBRA, size=12, symbol="diamond",
                                                          line=dict(color=COLOR_ATIPICO, width=1.5))),
    ]
    fig = go.Figure()
    for atipico, con_obra, nombre, marcador in grupos:
        sel = [p for p in puntos if p["atipico"] == atipico and p["con_obra"] == con_obra]
        if not sel:
            continue
        fig.add_trace(go.Scatter(  # Scatter y no Scattergl: el frontend usa plotly.js-cartesian (sin WebGL)
            x=[p["plazo_dias"] for p in sel], y=[p["valor"] for p in sel], mode="markers", name=nombre,
            marker=marcador,
            customdata=[[p["referencia"] or "Sin referencia", p["tipo"] or "Sin dato", p["modalidad"] or "Sin dato"]
                        for p in sel],
            hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<br>%{customdata[2]}<extra></extra>",
        ))
    plazos = [p["plazo_dias"] for p in puntos]
    valores = [p["valor"] for p in puntos]
    tx = [t for t in TICKS_PLAZO if min(plazos) / 2 <= t[0] <= max(plazos) * 2]
    ty = [t for t in TICKS_VALOR if min(valores) / 10 <= t[0] <= max(valores) * 10]
    _layout(
        fig,
        height=380,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=11, color=TEXTO)),
        margin=dict(l=8, r=16, t=36, b=8),
        hovermode="closest",
        xaxis=dict(type="log", title=dict(text="Plazo pactado (escala logarítmica)", font=dict(size=11)),
                   tickvals=[t[0] for t in tx], ticktext=[t[1] for t in tx], gridcolor=GRILLA,
                   zeroline=False, tickfont=dict(size=10)),
        yaxis=dict(type="log", title=dict(text="Valor del contrato (escala logarítmica)", font=dict(size=11)),
                   tickvals=[t[0] for t in ty], ticktext=[t[1] for t in ty], gridcolor=GRILLA,
                   zeroline=False, tickfont=dict(size=10, family=FUENTE)),
    )
    return _a_json(fig)


@router.get("/dispersion")
def dispersion():
    """Valor contra plazo pactado de todos los contratos de la última ejecución (913), con los
    atípicos resaltados y los que tienen obra en el mapa marcados aparte.

    Cada punto trae solo referencia, tipo, modalidad, valor, plazo y las dos marcas; nada del
    contratista ni el puntaje. Los contratos sin plazo pactado o sin valor no se pueden dibujar
    en escala logarítmica y solo se cuentan."""
    e = _ejecucion_activa()
    if e is None:
        return {"ejecutado": False}
    filas = fetch_all(
        f"""
        SELECT a.referencia, a.tipo_de_contrato AS tipo, a.modalidad_de_contratacion AS modalidad,
               a.valor_contrato, a.plazo_dias, a.es_atipico, (o.id_contrato IS NOT NULL) AS con_obra
        FROM ml_atipicos_contrato a
        LEFT JOIN {SQL_CONTRATOS_CON_OBRA} o ON o.id_contrato = a.id_contrato
        WHERE a.ejecucion_id = %(id)s
        ORDER BY a.referencia
        """,
        {"id": e["id"]},
    )
    puntos = [
        {"referencia": f["referencia"], "tipo": f["tipo"], "modalidad": f["modalidad"],
         "valor": float(f["valor_contrato"]), "plazo_dias": f["plazo_dias"],
         "atipico": f["es_atipico"], "con_obra": f["con_obra"]}
        for f in filas
        if f["plazo_dias"] and f["valor_contrato"] and float(f["valor_contrato"]) > 0
    ]
    n_atipicos = sum(f["es_atipico"] for f in filas)
    n_atipicos_obra = sum(f["es_atipico"] and f["con_obra"] for f in filas)
    insight = (
        f"{_plural(n_atipicos, 'contrato se sale', 'contratos se salen')} de lo común frente a "
        f"{_num_es(len(filas))} contratos del IDU; "
        f"{_plural(n_atipicos_obra, 'tiene', 'tienen')} obra en el mapa."
    )
    return {
        "ejecutado": True,
        "ejecutado_en": e["ejecutado_en"],
        "n_contratos": len(filas),
        "n_en_grafico": len(puntos),
        "n_sin_dibujar": len(filas) - len(puntos),
        "n_atipicos": n_atipicos,
        "n_atipicos_con_obra": n_atipicos_obra,
        "puntos": puntos,
        "figura": _figura_dispersion(puntos) if puntos else None,
        "insight": insight,
    }


# ---------------------------------------------------------------------------
# Análisis de los atípicos: por qué se marcan y en qué tipos de contrato aparecen más
# ---------------------------------------------------------------------------
NOMBRE_MOTIVO = {
    "valor_contrato": "Valor",
    "plazo_dias": "Plazo pactado",
    "dias_adicionados": "Días adicionados",
    "valor_dia": "Valor por día",
    "log_valor_dia": "Valor por día",
}
MIN_CONTRATOS_TIPO = 10  # los tipos con menos contratos se agrupan en "Otros tipos"


# Diagrama de Venn de 3 círculos: un círculo por motivo; cada zona lleva cuántos atípicos
# tienen exactamente esa combinación de motivos. Paleta de la sección de ML.
MOTIVOS_VENN = [
    # (motivo, color, centro del círculo, posición del rótulo)
    ("Plazo pactado", COLOR_CON_OBRA, (-1.0, 0.6), (-1.75, 2.55)),
    ("Valor", COLOR_ATIPICO_OBRA, (1.0, 0.6), (1.75, 2.55)),
    ("Días adicionados", COLOR_ATIPICO, (0.0, -1.1), (0.0, -3.05)),
]
RADIO_VENN = 1.6
# Punto dentro de cada zona (se verificó que cae en los círculos correctos y fuera de los demás)
ZONAS_VENN = [
    (("Plazo pactado",), (-1.75, 1.0), "solo plazo"),
    (("Valor",), (1.75, 1.0), "solo valor"),
    (("Días adicionados",), (0.0, -2.1), "solo días"),
    (("Plazo pactado", "Valor"), (0.0, 1.35), "plazo + valor"),
    (("Días adicionados", "Plazo pactado"), (-1.0, -0.62), "plazo + días"),
    (("Días adicionados", "Valor"), (1.0, -0.62), "valor + días"),
    (("Días adicionados", "Plazo pactado", "Valor"), (0.0, 0.18), "los tres"),
]


def _grafico_motivos(atipicos):
    """Diagrama de Venn: cuántos contratos atípicos se salen de lo común por plazo pactado, por
    valor, por días adicionados o por una combinación de ellos."""
    nombres_venn = {m[0] for m in MOTIVOS_VENN}
    combos = Counter()
    por_motivo = Counter()
    otros = 0  # atípicos cuyo único motivo no está en el diagrama (p. ej. valor por día)
    for f in atipicos:
        motivos = {NOMBRE_MOTIVO.get(m.get("variable"), m.get("variable") or "Otro") for m in (f["motivos"] or [])}
        en_venn = tuple(sorted(motivos & nombres_venn))
        if not en_venn:
            otros += 1 if motivos else 0
            continue
        combos[en_venn] += 1
        por_motivo.update(en_venn)
    if not combos:
        return None, "No hay contratos atípicos con motivos para mostrar.", 0

    fig = go.Figure()
    for nombre, color, (cx, cy), (lx, ly) in MOTIVOS_VENN:
        fig.add_shape(type="circle", x0=cx - RADIO_VENN, x1=cx + RADIO_VENN, y0=cy - RADIO_VENN, y1=cy + RADIO_VENN,
                      fillcolor=color, opacity=0.16, line=dict(width=0), layer="below")
        fig.add_shape(type="circle", x0=cx - RADIO_VENN, x1=cx + RADIO_VENN, y0=cy - RADIO_VENN, y1=cy + RADIO_VENN,
                      line=dict(color=color, width=2.2), fillcolor="rgba(0,0,0,0)")
        n = por_motivo[nombre]
        fig.add_annotation(x=lx, y=ly, showarrow=False, align="center",
                           text=f"<b>{nombre}</b><br><span style='font-size:11px'>{_plural(n, 'contrato', 'contratos')}</span>",
                           font=dict(size=13, color=TEXTO))
    xs, ys, textos, hover = [], [], [], []
    for combo, (x, y), etiqueta in ZONAS_VENN:
        n = combos[combo]
        xs.append(x)
        ys.append(y)
        color_num = TEXTO if n else "#b5aaa0"
        textos.append(f"<b><span style='font-size:20px;color:{color_num}'>{n}</span></b><br>"
                      f"<span style='font-size:10.5px;color:{TEXTO_2}'>{etiqueta}</span>")
        hover.append(f"<b>{' + '.join(combo)}</b><br>{_plural(n, 'contrato atípico', 'contratos atípicos')}")
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="markers+text", text=textos, textposition="middle center",
        marker=dict(size=46, color="rgba(0,0,0,0)"), customdata=hover, hovertemplate="%{customdata}<extra></extra>",
    ))
    _layout(
        fig,
        height=400,
        margin=dict(l=4, r=4, t=4, b=4),
        xaxis=dict(range=[-3.3, 3.3], visible=False, fixedrange=True),
        yaxis=dict(range=[-3.45, 3.0], visible=False, scaleanchor="x", scaleratio=1, fixedrange=True),
    )
    n = sum(combos.values())
    n_varios = sum(v for c, v in combos.items() if len(c) > 1)
    n_tres = combos[tuple(sorted(nombres_venn))]
    top = max(por_motivo, key=por_motivo.get)
    insight = (f"{top} es el motivo más frecuente ({_plural(por_motivo[top], 'contrato', 'contratos')} de {n}). "
               f"{_plural(n_varios, 'atípico se sale', 'atípicos se salen')} de lo común en más de una variable")
    insight += f", y {n_tres} en las tres a la vez." if n_tres else "."
    return _a_json(fig), insight, otros


def _grafico_por_tipo(filas):
    """Barras horizontales: porcentaje de contratos atípicos en cada tipo de contrato, con la
    proporción general como referencia."""
    conteo = Counter(f["tipo"] or "Sin dato" for f in filas)
    grupos = defaultdict(lambda: [0, 0])  # tipo -> [atípicos, total]
    for f in filas:
        t = f["tipo"] or "Sin dato"
        t = t if conteo[t] >= MIN_CONTRATOS_TIPO else "Otros tipos"
        grupos[t][0] += 1 if f["es_atipico"] else 0
        grupos[t][1] += 1
    # "Otros tipos" va abajo; el resto, de menor a mayor proporción (la mayor queda arriba)
    datos = sorted(grupos.items(), key=lambda kv: (kv[0] != "Otros tipos", kv[1][0] / kv[1][1]))
    tipos = [d[0] for d in datos]
    tasas = [100 * a / t for _, (a, t) in datos]
    general = 100 * sum(f["es_atipico"] for f in filas) / len(filas)

    fig = go.Figure()
    fig.add_trace(go.Bar(y=tipos, x=[100] * len(tipos), orientation="h", width=0.6, hoverinfo="skip",
                         marker=dict(color="#f3e8d8")))
    fig.add_trace(go.Bar(
        y=tipos, x=tasas, orientation="h", width=0.6,
        marker=dict(color=[COLOR_ATIPICO if v >= 3 * general else COLOR_CON_OBRA for v in tasas]),
        text=[f"{_num_es(v)} %  ·  {a} de {t}" for v, (_, (a, t)) in zip(tasas, datos)],
        textposition="outside", cliponaxis=False, textfont=dict(size=10.5, color=TEXTO),
        customdata=[[a, t] for _, (a, t) in datos],
        hovertemplate="<b>%{y}</b><br>%{customdata[0]} atípicos de %{customdata[1]} contratos<extra></extra>",
    ))
    fig.add_shape(type="line", x0=general, x1=general, y0=-0.6, y1=len(tipos) - 0.4,
                  line=dict(color=TEXTO_2, width=1.2, dash="dot"))
    fig.add_annotation(x=general, y=len(tipos) - 0.4, yanchor="bottom", xanchor="left", showarrow=False,
                       text=f"General: {_num_es(general, 1)} %", font=dict(size=10.5, color=TEXTO_2))
    _layout(
        fig,
        height=max(240, 30 * len(tipos) + 50),
        barmode="overlay",
        margin=dict(l=8, r=8, t=22, b=8),
        xaxis=dict(range=[0, 100], ticksuffix=" %", tickvals=[0, 25, 50, 75, 100], gridcolor="rgba(0,0,0,0)",
                   zeroline=False, tickfont=dict(size=10)),
        yaxis=dict(tickfont=dict(size=11.5, color=TEXTO), automargin=True),
    )
    principal = [(t, v) for t, v in zip(tipos, tasas) if t != "Otros tipos"] or list(zip(tipos, tasas))
    t_max, v_max = max(principal, key=lambda d: d[1])
    insight = (f"En {t_max} el {_num_es(v_max)} % de los contratos es atípico, frente al {_num_es(general, 1)} % "
               "general. Los tipos con pocos contratos se salen de lo común con más facilidad.")
    return _a_json(fig), insight


@router.get("/analisis")
def analisis():
    """Motivos de los atípicos (combinaciones) y proporción de atípicos por tipo de contrato.
    Solo conteos: nada del contratista ni el puntaje."""
    e = _ejecucion_activa()
    if e is None:
        return {"ejecutado": False}
    filas = fetch_all(
        """
        SELECT tipo_de_contrato AS tipo, es_atipico, motivos
        FROM ml_atipicos_contrato WHERE ejecucion_id = %(id)s
        """,
        {"id": e["id"]},
    )
    if not filas:
        return {"ejecutado": False}
    atipicos = [f for f in filas if f["es_atipico"]]
    fig_mot, insight_mot, otros_mot = _grafico_motivos(atipicos)
    fig_tipo, insight_tipo = _grafico_por_tipo(filas)
    return {
        "ejecutado": True,
        "n_atipicos": len(atipicos),
        "n_contratos": len(filas),
        "min_contratos_tipo": MIN_CONTRATOS_TIPO,
        "motivos": {"figura": fig_mot, "insight": insight_mot, "n_fuera": otros_mot},
        "por_tipo": {"figura": fig_tipo, "insight": insight_tipo},
    }
