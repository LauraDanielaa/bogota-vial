"""Vista Dashboard: indicadores, gráficos (Plotly) y conclusiones con datos reales.

Fuente: v_obras_seguimiento (obras_integradas + estado de seguimiento calculado
en la base con clasificar_obra). Son ~120 obras, así que se leen todas y se
filtran y agregan aquí en Python.

Avance físico = avance_ejecutado. avance_programado se usa como referencia.
"""

import json
import math
from collections import Counter, defaultdict
from statistics import mean, median, quantiles, stdev

import plotly.graph_objects as go
from fastapi import APIRouter, Query

from app.db import fetch_all, fetch_one
from app.routers.modelo import NOMBRE_MODELO, UMBRALES, fuentes_riesgo

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# ---------------------------------------------------------------------------
# Estilo (mismos colores del frontend)
# ---------------------------------------------------------------------------
PRIMARIO = "#9a3b33"
DORADO = "#b9a26a"
DORADO_BARRA = "#bca46c"
ARENA = "#f2eadc"
TEXTO = "#3a2a22"
TEXTO_2 = "#5f534a"
GRILLA = "#efe7da"
FUENTE = "Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"

ESTADOS = ["En ejecución", "Retrasada", "Suspendida", "Finalizada", "Caducada", "Sin dato"]
PLURAL_ESTADO = {
    "En ejecución": "En ejecución (al día)",
    "Retrasada": "Retrasadas",
    "Suspendida": "Suspendidas",
    "Finalizada": "Finalizadas",
    "Caducada": "Caducadas",
    "Sin dato": "Sin dato",
}
COLOR_ESTADO = {
    "En ejecución": PRIMARIO,
    "Retrasada": "#c98b2e",
    "Suspendida": "#4f6d8f",  # tono frío: se distingue del ámbar de "Retrasada" (validado)
    "Finalizada": DORADO,
    "Caducada": "#7a4a40",
    "Sin dato": "#cfc6bb",
}

# La base trae los nombres en mayúsculas y sin tildes
NOMBRE_LOCALIDAD = {
    "01": "Usaquén", "02": "Chapinero", "03": "Santa Fe", "04": "San Cristóbal", "05": "Usme",
    "06": "Tunjuelito", "07": "Bosa", "08": "Kennedy", "09": "Fontibón", "10": "Engativá",
    "11": "Suba", "12": "Barrios Unidos", "13": "Teusaquillo", "14": "Los Mártires",
    "15": "Antonio Nariño", "16": "Puente Aranda", "17": "La Candelaria",
    "18": "Rafael Uribe Uribe", "19": "Ciudad Bolívar", "20": "Sumapaz",
}
SIN_DATO = "Sin dato"

# Riesgo de atraso (modelo de prórroga) en la pestaña Estimaciones del dashboard.
# Paleta de la sección de ML: Alto, Medio y Bajo se distinguen por luminosidad
# (vino oscuro -> rosado); Prorrogada, que es un hecho, usa el coral.
# Orden de apilado: Prorrogada va junto a Alto y no junto a Bajo, porque el coral y el
# rosado se confunden si quedan uno al lado del otro (validado: ΔE >= 15 en vecinos).
# Mismos colores que COLOR_ML en frontend/src/pages/DashboardPage.jsx.
NIVELES_RIESGO = ["Prorrogada", "Alto", "Medio", "Bajo"]
COLOR_RIESGO = {
    "Alto": "#5A1634",
    "Medio": "#A32A55",
    "Bajo": "#EDB0C2",
    "Prorrogada": "#FF7A59",
}
SIN_CALCULAR = "Sin calcular"


def _num(v):
    return None if v is None else float(v)


def _prom(valores):
    valores = [v for v in valores if v is not None]
    return mean(valores) if valores else None


def _num_es(v, dec=0):
    """1234.5 -> '1.234,5' (formato colombiano)."""
    return f"{v:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(v, dec=0):
    return f"{_num_es(v, dec)} %"


def _plural(n, uno, varios):
    return f"{n} {uno if n == 1 else varios}"


def _a_json(fig: go.Figure) -> dict:
    """Figura de Plotly -> dict JSON (lo dibuja plotly.js en el navegador)."""
    return json.loads(fig.to_json())


def _layout(fig: go.Figure, **extra):
    """Estilo común; cada gráfico puede sobrescribir cualquier valor (p. ej. margin)."""
    base = dict(
        font=dict(family=FUENTE, size=12, color=TEXTO_2),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=8, r=8, t=8, b=8),
        showlegend=False,
        hoverlabel=dict(bgcolor="#fffdf9", bordercolor="#e2d5c1", font=dict(family=FUENTE, color=TEXTO, size=12)),
    )
    fig.update_layout(**{**base, **extra})
    return fig


# ---------------------------------------------------------------------------
# Datos
# ---------------------------------------------------------------------------
def _cargar_obras():
    fuentes = fuentes_riesgo()
    filas = fetch_all(
        f"""
        SELECT s.objectid, s.nombre, s.etapa, s.contrato_tipo, s.estado_seguimiento,
               s.avance_ejecutado, s.avance_programado,
               s.localidad_codigo, s.localidad_nombre,
               extract(year FROM s.fecha_inicio)::int AS anio_inicio,
               s.fecha_actualizacion, s.secop_url,
               coalesce(r.nivel, 'Sin calcular') AS riesgo_nivel,
               r.probabilidad AS riesgo_probabilidad,
               s.contrato, s.valor_contrato, s.total_pagado, s.brecha_pp,
               co.predios_pendientes
        FROM v_obras_seguimiento s
        LEFT JOIN clean_obras co ON co.objectid = s.objectid   -- predios (no pasan a obras_integradas)
        LEFT JOIN {fuentes["riesgo_obra"]} r ON r.objectid = s.objectid AND r.version = {fuentes["version"]}
        """
    )
    obras = []
    for f in filas:
        cod = f["localidad_codigo"]
        obras.append(
            {
                "id": f["objectid"],
                "nombre": f["nombre"] or "Obra sin nombre",
                "etapa": f["etapa"] or SIN_DATO,
                "tipo": f["contrato_tipo"] or SIN_DATO,
                "estado": f["estado_seguimiento"] or SIN_DATO,
                "avance": _num(f["avance_ejecutado"]),
                "programado": _num(f["avance_programado"]),
                "localidad_codigo": cod,
                "localidad": NOMBRE_LOCALIDAD.get(cod) or (f["localidad_nombre"] or "").title() or None,
                "anio": f["anio_inicio"],
                "actualizacion": f["fecha_actualizacion"],
                "riesgo": f["riesgo_nivel"],
                "prob_riesgo": _num(f["riesgo_probabilidad"]),
                "secop_url": f["secop_url"],
                # Para los análisis bivariados y multivariados
                "contrato": f["contrato"],
                "valor": _num(f["valor_contrato"]),
                "pagado": _num(f["total_pagado"]),
                "atraso": _num(f["brecha_pp"]),  # programado - ejecutado, en pp (positivo = atraso)
                "predios_pendientes": f["predios_pendientes"],
            }
        )
    return obras


def _opciones(obras):
    localidades = sorted(
        {(o["localidad_codigo"], o["localidad"]) for o in obras if o["localidad_codigo"]}, key=lambda t: t[1]
    )
    tipos = sorted({o["tipo"] for o in obras}, key=lambda t: (t == SIN_DATO, t))
    anios = sorted({o["anio"] for o in obras if o["anio"]}, reverse=True)
    periodos = [{"value": "", "label": f"Todos los años ({min(anios)}–{max(anios)})" if anios else "Todos los años"}]
    periodos += [{"value": str(a), "label": f"Iniciadas en {a}"} for a in anios]
    return {
        "localidades": [{"value": c, "label": n} for c, n in localidades],
        "tipos": [{"value": t, "label": t} for t in tipos],
        "periodos": periodos,
    }


def _resumen(obras):
    c = Counter(o["estado"] for o in obras)
    total = len(obras)
    en_ejecucion = c["En ejecución"] + c["Retrasada"]
    return {
        "total": total,
        "avance": _prom(o["avance"] for o in obras),
        "programado": _prom(o["programado"] for o in obras),
        "localidades": len({o["localidad_codigo"] for o in obras if o["localidad_codigo"]}),
        "enEjecucion": en_ejecucion,
        "retrasadas": c["Retrasada"],
        "suspendidas": c["Suspendida"],
        "atencion": c["Retrasada"] + c["Suspendida"],
        "porEstado": {e: c[e] for e in ESTADOS},
        "riesgoAlto": sum(o["riesgo"] == "Alto" for o in obras),
    }


# ---------------------------------------------------------------------------
# Gráficos
# ---------------------------------------------------------------------------
def _grafico_por_anio(obras):
    """Avance programado vs. ejecutado promedio, por año de inicio del contrato."""
    grupos = defaultdict(list)
    for o in obras:
        if o["anio"] and o["avance"] is not None and o["programado"] is not None:
            grupos[o["anio"]].append(o)
    anios = sorted(grupos)
    if not anios:
        return None, None, "No hay obras con año de inicio y avance para estos filtros."

    x = [str(a) for a in anios]
    prog = [mean(o["programado"] for o in grupos[a]) for a in anios]
    ejec = [mean(o["avance"] for o in grupos[a]) for a in anios]
    n = [len(grupos[a]) for a in anios]
    brecha = [p - e for p, e in zip(prog, ejec)]
    datos = [[_plural(k, "obra", "obras"), p, e, b] for k, p, e, b in zip(n, prog, ejec, brecha)]
    hover = ("<b>Iniciadas en %{x}</b> · %{customdata[0]}<br>Programado: %{customdata[1]:.1f} %"
             "<br>Ejecutado: %{customdata[2]:.1f} %<br>Brecha: %{customdata[3]:.1f} pp<extra></extra>")

    # Gráfico de área: lo ejecutado es el área sólida (desde cero) y la franja ámbar entre
    # lo ejecutado y lo programado es la brecha. El número de obras de cada año va en el hover.
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=x, y=ejec, name="Ejecutado", mode="lines+markers", line=dict(color=PRIMARIO, width=2.5),
        marker=dict(size=7, color=PRIMARIO, line=dict(color="#fffdf9", width=1.5)),
        fill="tozeroy", fillcolor=_rgba(PRIMARIO, 0.16), customdata=datos, hovertemplate=hover,
    ))
    fig.add_trace(go.Scatter(
        x=x, y=prog, name="Programado", mode="lines", line=dict(color=DORADO, width=2, dash="dot"),
        fill="tonexty", fillcolor=_rgba("#c98b2e", 0.2), hoverinfo="skip",
    ))
    ultimo = len(x) - 1
    _layout(
        fig,
        height=300,
        margin=dict(l=8, r=12, t=28, b=8),
        hovermode="x",
        # Rango fijo por índice para que la primera y la última categoría no queden pegadas al borde
        xaxis=dict(type="category", range=[-0.25, ultimo + 0.25], showgrid=False, linecolor=GRILLA,
                   tickfont=dict(size=10),
                   title=dict(text="Año de inicio del contrato", font=dict(size=11)),
                   showspikes=True, spikemode="across", spikecolor=TEXTO_2, spikethickness=1, spikedash="dot"),
        yaxis=dict(range=[0, 108], ticksuffix=" %", gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10.5),
                   dtick=25),
    )

    # Conclusión: año con la brecha más grande (entre los que tienen al menos 3 obras)
    brechas = [(a, p - e, k) for a, p, e, k in zip(anios, prog, ejec, n) if k >= 3] or [
        (a, p - e, k) for a, p, e, k in zip(anios, prog, ejec, n)
    ]
    peor = max(brechas, key=lambda t: t[1])
    brecha_total = mean(o["programado"] for a in anios for o in grupos[a]) - mean(
        o["avance"] for a in anios for o in grupos[a]
    )
    if brecha_total <= 0.05:
        insight = "En conjunto, las obras van al ritmo de lo programado."
    elif len(anios) == 1:
        insight = (
            f"Las obras iniciadas en {anios[0]} van {_num_es(brecha_total, 1)} pp por debajo de lo programado."
        )
    else:
        insight = (
            f"En conjunto, el avance va {_num_es(brecha_total, 1)} pp por debajo de lo programado. "
            f"La mayor brecha está en las obras iniciadas en {peor[0]} ({_num_es(peor[1], 1)} pp, "
            f"{_plural(peor[2], 'obra', 'obras')})."
        )
    rango = x[0] if len(x) == 1 else f"{x[0]} – {x[-1]}"
    return _a_json(fig), rango, insight


def _grafico_por_localidad(obras, promedio):
    """Barras horizontales: avance físico promedio por localidad, con línea del promedio general."""
    grupos = defaultdict(list)
    for o in obras:
        if o["localidad_codigo"]:
            grupos[o["localidad"]].append(o["avance"])
    datos = [(loc, _prom(v), len(v)) for loc, v in grupos.items()]
    datos = [d for d in datos if d[1] is not None]
    if not datos:
        return None, "No hay obras con localidad y avance para estos filtros.", 0
    datos.sort(key=lambda d: d[1])  # Plotly dibuja de abajo hacia arriba: el mayor queda arriba
    nombres = [d[0] for d in datos]
    valores = [d[1] for d in datos]
    conteos = [d[2] for d in datos]

    fig = go.Figure()
    fig.add_trace(go.Bar(  # pista de fondo (100 %)
        y=nombres, x=[100] * len(nombres), orientation="h", marker=dict(color=ARENA),
        hoverinfo="skip", width=0.62,
    ))
    fig.add_trace(go.Bar(
        y=nombres, x=valores, orientation="h", marker=dict(color=PRIMARIO), width=0.62,
        text=[_pct(v) for v in valores], textposition="outside", cliponaxis=False,
        textfont=dict(color=TEXTO, size=11),
        customdata=conteos,
        hovertemplate="<b>%{y}</b><br>Avance físico: %{x:.1f} %<br>%{customdata} obras<extra></extra>",
    ))
    if promedio is not None:
        fig.add_shape(type="line", x0=promedio, x1=promedio, y0=-0.6, y1=len(nombres) - 0.4,
                      line=dict(color=TEXTO, width=1.5))
    _layout(
        fig,
        height=max(220, 26 * len(nombres) + 40),
        barmode="overlay",
        margin=dict(l=8, r=44, t=8, b=8),
        xaxis=dict(range=[0, 100], ticksuffix=" %", gridcolor="rgba(0,0,0,0)", zeroline=False,
                   tickvals=[0, 25, 50, 75, 100], tickfont=dict(size=10)),
        yaxis=dict(tickfont=dict(size=12, color=TEXTO), automargin=True),
    )

    mejor, peor = datos[-1], datos[0]
    if promedio is None or len(datos) < 2:
        insight = f"{mejor[0]}: {_pct(mejor[1])} de avance físico promedio."
    else:
        insight = (
            f"{mejor[0]} supera el promedio en {round(mejor[1] - promedio)} pp; "
            f"{peor[0]} está {round(promedio - peor[1])} pp por debajo."
        )
    return _a_json(fig), insight, len(datos)


def _grafico_estados(resumen):
    total = resumen["total"]
    filas = [(e, resumen["porEstado"][e]) for e in ESTADOS if resumen["porEstado"][e]]
    if not filas:
        return None, [], "No hay obras para estos filtros."
    fig = go.Figure(go.Pie(
        labels=[PLURAL_ESTADO[e] for e, _ in filas],
        values=[n for _, n in filas],
        marker=dict(colors=[COLOR_ESTADO[e] for e, _ in filas], line=dict(color="#fffdf9", width=2)),
        hole=0.66, sort=False, direction="clockwise", rotation=0, textinfo="none",
        hovertemplate="%{label}: %{value} obras (%{percent})<extra></extra>",
    ))
    _layout(
        fig,
        height=220,
        margin=dict(l=4, r=4, t=4, b=4),
        annotations=[
            dict(text=f"<b>{total}</b>", x=0.5, y=0.56, showarrow=False, font=dict(size=34, color=TEXTO, family=FUENTE)),
            dict(text="obras en total", x=0.5, y=0.38, showarrow=False, font=dict(size=11, color=TEXTO_2, family=FUENTE)),
        ],
    )
    leyenda = [
        {"estado": e, "etiqueta": PLURAL_ESTADO[e], "color": COLOR_ESTADO[e], "n": n, "pct": 100 * n / total}
        for e, n in filas
    ]
    atencion = resumen["atencion"]
    if atencion:
        insight = (
            f"{_plural(atencion, 'obra requiere', 'obras requieren')} atención "
            f"({_pct(100 * atencion / total)} del total): {_plural(resumen['retrasadas'], 'retrasada', 'retrasadas')} "
            f"y {_plural(resumen['suspendidas'], 'suspendida', 'suspendidas')}."
        )
    else:
        insight = "Ninguna obra está retrasada ni suspendida con estos filtros."
    return _a_json(fig), leyenda, insight


def _grafico_etapas(obras):
    """Número de obras por etapa de la intervención."""
    c = Counter(o["etapa"] for o in obras)
    if not c:
        return None, "No hay obras para estos filtros."
    datos = sorted(c.items(), key=lambda t: t[1])  # el mayor queda arriba
    etapas = [d[0] for d in datos]
    valores = [d[1] for d in datos]
    colores = [DORADO_BARRA] * (len(datos) - 1) + [PRIMARIO]
    fig = go.Figure(go.Bar(
        y=etapas, x=valores, orientation="h", marker=dict(color=colores), width=0.62,
        text=valores, textposition="outside", cliponaxis=False, textfont=dict(color=TEXTO, size=12),
        hovertemplate="<b>%{y}</b><br>%{x} obras<extra></extra>",
    ))
    _layout(
        fig,
        height=max(200, 32 * len(etapas) + 40),
        margin=dict(l=8, r=32, t=8, b=8),
        xaxis=dict(gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10),
                   title=dict(text="Obras", font=dict(size=11))),
        yaxis=dict(tickfont=dict(size=12, color=TEXTO), automargin=True),
    )
    top, n_top = datos[-1]
    total = sum(valores)
    insight = f"{top} concentra {_plural(n_top, 'obra', 'obras')}: el {_pct(100 * n_top / total, 1)} de la cartera."
    return _a_json(fig), insight


# ---------------------------------------------------------------------------
# Análisis bivariados y multivariados (pestaña "Hechos": datos observados)
#
# Atraso = avance programado - avance ejecutado, en puntos porcentuales (brecha_pp
# de v_obras_seguimiento). Positivo = la obra va por debajo de lo programado.
# Obras "con problemas" = retrasadas + suspendidas (clasificar_obra, 05_indicadores.sql).
# Varias obras pueden compartir un contrato: el valor y lo pagado se cuentan una sola
# vez por contrato.
# ---------------------------------------------------------------------------
UMBRAL_ATRASO = 10  # pp, el mismo umbral de clasificar_obra
PROBLEMAS = ("Retrasada", "Suspendida")
ETAPAS_PRINCIPALES = ["Estudios y Diseños", "Construcción", "Conservación"]
OTRAS_ETAPAS = "Otras etapas"
# Rampa secuencial de un solo tono (vino) para la escala de color de burbujas y mapa de calor
RAMPA_VINO = [[0, "#f7eee3"], [0.35, "#e5b9a0"], [0.7, "#b8564a"], [1, "#5e1d19"]]
# Colores de los tipos de contrato en las curvas de densidad (validados con todos los pares)
COLORES_TIPO = ["#9a3b33", "#e3a000", "#4d74b8", "#2e9c8a"]
MIN_OBRAS_DENSIDAD = 4  # con menos obras una curva de densidad no dice nada


def _corto(nombre, n=38):
    """Nombre corto para etiquetas: lo que va antes del primer ' - ', recortado."""
    base = (nombre or "Obra").split(" - ")[0].strip()
    return base if len(base) <= n else base[: n - 1].rstrip() + "…"


def _pesos_cortos(v):
    """1.234.567.890.123 -> '$ 1,2 billones'; 350.000.000.000 -> '$ 350 mil M'."""
    if v is None:
        return "sin dato"
    if v >= 1e12:
        return f"$ {_num_es(v / 1e12, 1)} billones"
    if v >= 1e9:
        return f"$ {_num_es(v / 1e9)} mil M"
    return f"$ {_num_es(v / 1e6)} M"


def _rgba(hex_color, alfa):
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alfa})"


def _cuartiles(vals):
    """(q1, mediana, q3) con el mismo método que usa Plotly en el diagrama de caja."""
    if len(vals) == 1:
        return vals[0], vals[0], vals[0]
    q1, q2, q3 = quantiles(vals, n=4, method="inclusive")
    return q1, q2, q3


# ----------------------------- Bivariado ----------------------------------
def _grafico_atraso_dispersion(obras):
    """Dispersión: avance programado (x) contra ejecutado (y) de cada obra, con la diagonal
    de 'al día' y la franja de atraso (10 pp o más por debajo)."""
    pts = [o for o in obras if o["avance"] is not None and o["programado"] is not None]
    if len(pts) < 2:
        return None, "No hay suficientes obras con avance programado y ejecutado para estos filtros."
    ids_atrasadas = {o["id"] for o in pts if o["programado"] - o["avance"] >= UMBRAL_ATRASO}
    grupos = [
        ("Al día o con atraso menor a 10 pp", [o for o in pts if o["id"] not in ids_atrasadas], DORADO, 8),
        ("Atrasadas (10 pp o más)", [o for o in pts if o["id"] in ids_atrasadas], PRIMARIO, 10),
    ]
    fig = go.Figure()
    # Franja de atraso: debajo de la línea y = x - 10
    fig.add_shape(type="path", path=f"M {UMBRAL_ATRASO},0 L 100,0 L 100,{100 - UMBRAL_ATRASO} Z",
                  fillcolor=_rgba(PRIMARIO, 0.07), line=dict(width=0), layer="below")
    fig.add_shape(type="line", x0=0, y0=0, x1=100, y1=100, line=dict(color=TEXTO_2, width=1.5, dash="dash"),
                  layer="below")
    for nombre, sel, color, tam in grupos:
        if not sel:
            continue
        fig.add_trace(go.Scatter(
            x=[o["programado"] for o in sel], y=[o["avance"] for o in sel], mode="markers", name=nombre,
            marker=dict(color=color, size=tam, opacity=0.85, line=dict(color="#fffdf9", width=1.2)),
            customdata=[[_corto(o["nombre"], 60), o["localidad"] or "Sin localidad", o["programado"] - o["avance"]]
                        for o in sel],
            hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<br>Programado: %{x:.1f} %"
                          "<br>Ejecutado: %{y:.1f} %<br>Atraso: %{customdata[2]:.1f} pp<extra></extra>",
        ))
    # Las tres obras más alejadas de la diagonal llevan su nombre
    peores = sorted(pts, key=lambda o: o["programado"] - o["avance"], reverse=True)[:3]
    anotaciones = [
        dict(x=o["programado"], y=o["avance"], text=_corto(o["nombre"], 26), showarrow=True, arrowhead=0,
             arrowcolor=TEXTO_2, ax=-46, ay=-26 - 18 * i, font=dict(size=10.5, color=TEXTO),
             bgcolor="rgba(255,253,249,0.85)")
        for i, o in enumerate(peores) if o["id"] in ids_atrasadas
    ]
    anotaciones += [
        dict(x=8, y=97, xanchor="left", showarrow=False, text="Diagonal: ejecutado = programado",
             font=dict(size=10.5, color=TEXTO_2)),
        dict(x=97, y=6, xanchor="right", showarrow=False, text=f"Zona de atraso (≥ {UMBRAL_ATRASO} pp)",
             font=dict(size=10.5, color=PRIMARIO)),
    ]
    _layout(
        fig,
        height=380,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=11, color=TEXTO)),
        margin=dict(l=8, r=16, t=36, b=8),
        annotations=anotaciones,
        xaxis=dict(range=[-2, 103], ticksuffix=" %", gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10),
                   title=dict(text="Avance programado", font=dict(size=11))),
        yaxis=dict(range=[-2, 103], ticksuffix=" %", gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10),
                   title=dict(text="Avance ejecutado", font=dict(size=11))),
    )
    peor = peores[0]
    n_at = len(ids_atrasadas)
    if n_at:
        insight = (f"{_plural(n_at, 'obra está', 'obras están')} {UMBRAL_ATRASO} pp o más por debajo de la "
                   f"diagonal, de {len(pts)} con avance. La más alejada es {_corto(peor['nombre'], 70)} "
                   f"({_num_es(peor['programado'] - peor['avance'], 1)} pp).")
    else:
        insight = f"Ninguna de las {len(pts)} obras se aleja {UMBRAL_ATRASO} pp o más de la diagonal."
    return _a_json(fig), insight


# Zonas de la diferencia "% pagado - avance físico" (pp), de obra adelantada a pago adelantado.
# Los límites son pares para que coincidan con los bordes de las barras del histograma (2 pp).
# Paleta divergente: dorado (la obra va por delante de lo pagado) · gris neutro (al ritmo) ·
# vino (se pagó por delante de la obra). Vecinos validados con la skill dataviz (ΔE >= 15).
ANCHO_BARRA_PAGO = 2      # pp por barra
TOPE_PAGO = 30            # más allá de ±30 pp se agrupa en una barra de extremo
TRAMOS_PAGO = [
    ("obra_mucho", "Obra más de 10 pp por delante", lambda b: b < -UMBRAL_ATRASO, "#80621a"),
    ("obra_poco", "Obra 2 a 10 pp por delante", lambda b: -UMBRAL_ATRASO <= b < -2, "#d9a73a"),
    ("ritmo", "Al ritmo (±2 pp)", lambda b: -2 <= b < 2, "#d9d3cc"),
    ("pago_poco", "Pagado 2 a 10 pp por encima", lambda b: 2 <= b < UMBRAL_ATRASO, "#cf6a52"),
    ("pago_mucho", "Pagado 10 pp o más por encima", lambda b: b >= UMBRAL_ATRASO, "#7a2a24"),
]


def _tramo_pago(b):
    return next(t for t in TRAMOS_PAGO if t[2](b))


def _grafico_pagado_avance(obras):
    """Histograma de la diferencia entre el % del contrato pagado y el avance físico (promedio de
    sus obras), por contrato, en barras de 2 pp coloreadas por zona y con la línea en cero.
    Devuelve (figura, insight, n de contratos, zonas para la leyenda)."""
    contratos = {}
    for o in obras:
        if o["pagado"] is None or not o["valor"] or o["valor"] <= 0 or o["avance"] is None:
            continue
        k = o["contrato"] or f"obra-{o['id']}"
        c = contratos.setdefault(k, {"nombre": o["nombre"], "avances": [],
                                     "pct_pagado": 100 * o["pagado"] / o["valor"]})
        c["avances"].append(o["avance"])
    if not contratos:
        return None, "No hay contratos con valor, pagos y avance para estos filtros.", 0, []
    filas = []
    for c in contratos.values():
        av = mean(c["avances"])
        b = round(c["pct_pagado"] - av, 6)  # evita que -0,0000001 caiga en la barra de -2 a 0
        filas.append({"nombre": c["nombre"], "avance": av, "pagado": c["pct_pagado"], "brecha": b})
    total = len(filas)

    # Barras: borde inferior de cada una (múltiplo de 2); los extremos se agrupan
    def borde(b):
        if b < -TOPE_PAGO:
            return -TOPE_PAGO - ANCHO_BARRA_PAGO
        if b >= TOPE_PAGO:
            return TOPE_PAGO
        return math.floor(b / ANCHO_BARRA_PAGO) * ANCHO_BARRA_PAGO

    barras = defaultdict(list)
    for f in filas:
        barras[borde(f["brecha"])].append(f)
    lo, hi = min(barras), max(barras)
    bordes = list(range(lo, hi + ANCHO_BARRA_PAGO, ANCHO_BARRA_PAGO))

    def rango(x0):
        if x0 < -TOPE_PAGO:
            return f"Más de {TOPE_PAGO} pp por debajo"
        if x0 >= TOPE_PAGO:
            return f"{TOPE_PAGO} pp o más por encima"
        return f"De {x0:+d} a {x0 + ANCHO_BARRA_PAGO:+d} pp".replace("-", "−")

    hover = []
    for x0 in bordes:
        sel = sorted(barras.get(x0, []), key=lambda f: -abs(f["brecha"]))
        nombres = "<br>".join(f"· {_corto(f['nombre'], 40)}" for f in sel[:3])
        if len(sel) > 3:
            nombres += f"<br>· y {len(sel) - 3} más"
        hover.append(f"<b>{rango(x0)}</b><br>{_plural(len(sel), 'contrato', 'contratos')}"
                     + (f"<br>{nombres}" if nombres else ""))
    fig = go.Figure(go.Bar(
        x=[x0 + ANCHO_BARRA_PAGO / 2 for x0 in bordes], y=[len(barras.get(x0, [])) for x0 in bordes],
        width=ANCHO_BARRA_PAGO * 0.9,
        marker=dict(color=[_tramo_pago(x0)[3] for x0 in bordes], line=dict(width=0)),
        customdata=hover, hovertemplate="%{customdata}<extra></extra>",
    ))
    maximo = max(len(v) for v in barras.values())
    fig.add_shape(type="line", x0=0, x1=0, y0=0, y1=1, yref="paper", line=dict(color=TEXTO_2, width=1.5))
    # Marcas del eje en los bordes de las barras (cada 4 o 10 pp según el ancho), sin pisar las
    # barras de los extremos agrupados
    paso = 10 if hi - lo > 36 else 4
    ticks = [x for x in range(-TOPE_PAGO, TOPE_PAGO + 1, paso)
             if lo <= x <= hi + ANCHO_BARRA_PAGO and (lo >= -TOPE_PAGO or x > -TOPE_PAGO)
             and (hi < TOPE_PAGO or x < TOPE_PAGO)]
    textos = [f"{x:d}".replace("-", "−") for x in ticks]
    if lo < -TOPE_PAGO:
        ticks.insert(0, lo + ANCHO_BARRA_PAGO / 2)
        textos.insert(0, f"<−{TOPE_PAGO}")
    if hi >= TOPE_PAGO:
        ticks.append(hi + ANCHO_BARRA_PAGO / 2)
        textos.append(f"≥{TOPE_PAGO}")
    _layout(
        fig,
        height=300,
        margin=dict(l=8, r=8, t=30, b=8),
        bargap=0,
        annotations=[
            dict(x=0, y=1, xref="paper", yref="paper", yanchor="bottom", xanchor="left", yshift=6, showarrow=False,
                 text="← Obra por delante del pago", font=dict(size=10, color=TEXTO_2)),
            dict(x=1, y=1, xref="paper", yref="paper", yanchor="bottom", xanchor="right", yshift=6, showarrow=False,
                 text="Pagado de más →", font=dict(size=10, color=TEXTO_2)),
        ],
        xaxis=dict(range=[lo - 0.4, hi + ANCHO_BARRA_PAGO + 0.4], tickvals=ticks, ticktext=textos,
                   showgrid=False, zeroline=False, tickfont=dict(size=10), tickangle=0,
                   title=dict(text="% pagado − avance físico (pp)", font=dict(size=11))),
        yaxis=dict(gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10), dtick=2 if maximo <= 10 else None,
                   range=[0, maximo * 1.12], title=dict(text="Contratos", font=dict(size=11))),
    )
    zonas = []
    for clave, etiqueta, regla, color in TRAMOS_PAGO:
        n = sum(1 for f in filas if regla(f["brecha"]))
        zonas.append({"clave": clave, "etiqueta": etiqueta, "color": color, "n": n, "pct": 100 * n / total})

    n_mas = sum(f["brecha"] >= 2 for f in filas)
    n_alerta = sum(f["brecha"] >= UMBRAL_ATRASO for f in filas)
    n_obra = sum(f["brecha"] < -2 for f in filas)
    if n_alerta:
        top = max(filas, key=lambda f: f["brecha"])
        insight = (f"En {_plural(n_mas, 'contrato', 'contratos')} de {total} se ha pagado más de lo construido; "
                   f"en {n_alerta} la diferencia es de {UMBRAL_ATRASO} pp o más. La mayor: "
                   f"{_corto(top['nombre'], 70)} ({_pct(top['pagado'])} pagado con {_pct(top['avance'])} de avance).")
    elif n_mas:
        insight = (f"En {_plural(n_mas, 'contrato', 'contratos')} de {total} lo pagado supera lo construido, "
                   f"pero en ninguno por {UMBRAL_ATRASO} pp o más.")
    elif total == 1:
        insight = "En el único contrato con datos, lo pagado no supera el avance físico."
    else:
        insight = (f"En ninguno de los {total} contratos lo pagado supera lo construido"
                   + (f"; en {n_obra} la obra va por delante del pago." if n_obra else "."))
    return _a_json(fig), insight, total, zonas


def _grafico_atraso_etapa(obras):
    """Diagrama de caja: distribución del atraso en cada etapa, con todas las obras como puntos."""
    grupos = defaultdict(list)
    for o in obras:
        if o["atraso"] is None:
            continue
        g = o["etapa"] if o["etapa"] in ETAPAS_PRINCIPALES else OTRAS_ETAPAS
        grupos[g].append(o)
    if not grupos:
        return None, "No hay obras con atraso calculado para estos filtros."
    stats = {g: _cuartiles(sorted(o["atraso"] for o in os)) for g, os in grupos.items()}
    orden = sorted(grupos, key=lambda g: stats[g][1], reverse=True)  # mayor mediana a la izquierda

    fig = go.Figure()
    atipicas = []
    for g in orden:
        os = grupos[g]
        q1, med, q3 = stats[g]
        limite = q3 + 1.5 * (q3 - q1)
        atipicas += [(g, o) for o in os if len(os) >= 4 and o["atraso"] > limite]
        fig.add_trace(go.Box(
            y=[o["atraso"] for o in os], name=f"{g}<br><span style='font-size:10px'>{len(os)} obras</span>",
            boxpoints="all", jitter=0.5, pointpos=0, boxmean=False,
            marker=dict(color=PRIMARIO, size=5, opacity=0.55),
            line=dict(color=PRIMARIO, width=1.6), fillcolor=_rgba(PRIMARIO, 0.10),
            text=[_corto(o["nombre"], 50) for o in os],
            hovertemplate="<b>%{text}</b><br>Atraso: %{y:.1f} pp<extra></extra>",
        ))
    fig.add_hline(y=UMBRAL_ATRASO, line=dict(color=DORADO, width=1.5, dash="dot"),
                  annotation_text=f"Umbral de retraso ({UMBRAL_ATRASO} pp)", annotation_position="top right",
                  annotation_font=dict(size=10.5, color="#8a7440"))
    _layout(
        fig,
        height=360,
        margin=dict(l=8, r=16, t=12, b=8),
        yaxis=dict(ticksuffix=" pp", gridcolor=GRILLA, zeroline=True, zerolinecolor="#d9cfc3",
                   tickfont=dict(size=10), title=dict(text="Atraso (programado − ejecutado)", font=dict(size=11))),
        xaxis=dict(tickfont=dict(size=11.5, color=TEXTO)),
    )
    peor = orden[0]
    insight = f"{peor} tiene la mediana de atraso más alta ({_num_es(stats[peor][1], 1)} pp)"
    if atipicas:
        g, o = max(atipicas, key=lambda t: t[1]["atraso"])
        insight += (f"; hay {_plural(len(atipicas), 'obra atípica', 'obras atípicas')} por encima de su caja, "
                    f"la mayor en {g}: {_corto(o['nombre'], 70)} ({_num_es(o['atraso'], 1)} pp).")
    else:
        insight += "; ninguna etapa tiene obras atípicas por encima de su caja."
    return _a_json(fig), insight


def _kde(vals, xs):
    """Densidad con núcleo gaussiano (regla de Silverman, ancho mínimo 2,5 pp)."""
    n = len(vals)
    sd = stdev(vals) if n > 1 else 1.0
    q1, _, q3 = _cuartiles(sorted(vals))
    escala = min(sd, (q3 - q1) / 1.34) if q3 > q1 else sd
    bw = max(0.9 * escala * n ** -0.2, 2.5)
    k = 1 / (n * bw * math.sqrt(2 * math.pi))
    return [k * sum(math.exp(-0.5 * ((x - v) / bw) ** 2) for v in vals) for x in xs]


def _grafico_atraso_tipo(obras):
    """Curvas de densidad del atraso por tipo de contrato (solo tipos con 4 obras o más)."""
    grupos = defaultdict(list)
    for o in obras:
        if o["atraso"] is not None and o["tipo"] != SIN_DATO:
            grupos[o["tipo"]].append(o["atraso"])
    tipos = [t for t, v in grupos.items() if len(v) >= MIN_OBRAS_DENSIDAD]
    fuera = sum(len(v) for t, v in grupos.items() if t not in tipos)
    if not tipos:
        return None, f"Ningún tipo de contrato tiene {MIN_OBRAS_DENSIDAD} obras o más con atraso para estos filtros.", 0
    medianas = {t: median(grupos[t]) for t in tipos}
    tipos.sort(key=lambda t: medianas[t])  # el de más atraso queda al final (y a la derecha)
    todos = sorted(v for t in tipos for v in grupos[t])
    x0, x1 = min(todos) - 6, max(todos) + 6
    # Unas pocas obras con atraso muy alto aplastan las curvas: el eje se corta en el
    # percentil 90 (más un margen) y se avisa cuántas quedan a la derecha
    p90 = quantiles(todos, n=10, method="inclusive")[-1] if len(todos) > 1 else todos[0]
    x_vista = max(30, p90 + 12)
    fuera_vista = sum(v > x_vista for v in todos)
    xs = [x0 + (x1 - x0) * i / 199 for i in range(200)]

    fig = go.Figure()
    curvas = {t: _kde(grupos[t], xs) for t in tipos}
    alto = max(max(c) for c in curvas.values())
    for i, t in enumerate(tipos):
        color = COLORES_TIPO[i % len(COLORES_TIPO)]
        fig.add_trace(go.Scatter(
            x=xs, y=curvas[t], mode="lines", name=f"{t} ({len(grupos[t])})",
            line=dict(color=color, width=2.2, shape="spline"), fill="tozeroy", fillcolor=_rgba(color, 0.13),
            hovertemplate=f"<b>{t}</b><br>Atraso: %{{x:.1f}} pp<extra></extra>",
        ))
        m = medianas[t]
        ym = _kde(grupos[t], [m])[0]
        fig.add_trace(go.Scatter(  # mediana: raya vertical bajo la curva
            x=[m, m], y=[0, ym], mode="lines", line=dict(color=color, width=1.5, dash="dot"),
            hoverinfo="skip", showlegend=False,
        ))
        fig.add_trace(go.Scatter(  # obras reales debajo del eje (alfombra)
            x=grupos[t], y=[-alto * (0.07 + 0.07 * i)] * len(grupos[t]), mode="markers", showlegend=False,
            marker=dict(symbol="line-ns-open", color=color, size=9, line=dict(width=1.6)),
            hovertemplate=f"{t}<br>Atraso: %{{x:.1f}} pp<extra></extra>",
        ))
    _layout(
        fig,
        height=360,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=10.5, color=TEXTO)),
        margin=dict(l=8, r=16, t=92, b=8),
        hovermode="closest",
        annotations=[dict(x=1, y=1, xref="paper", yref="paper", xanchor="right", yanchor="top", showarrow=False,
                          text=f"→ {_plural(fuera_vista, 'obra', 'obras')} con más de {_num_es(x_vista)} pp",
                          font=dict(size=10.5, color=TEXTO_2))] if fuera_vista else [],
        xaxis=dict(ticksuffix=" pp", gridcolor=GRILLA, zeroline=True, zerolinecolor="#d9cfc3",
                   range=[min(x0, -6), x_vista],
                   tickfont=dict(size=10), title=dict(text="Atraso (programado − ejecutado)", font=dict(size=11))),
        yaxis=dict(showticklabels=False, gridcolor=GRILLA, zeroline=False,
                   range=[-alto * (0.1 + 0.07 * len(tipos)), alto * 1.12],
                   title=dict(text="Concentración de obras", font=dict(size=11))),
    )
    mas, menos = tipos[-1], tipos[0]
    if len(tipos) == 1:
        insight = f"{mas}: la mitad de sus obras tiene un atraso de {_num_es(medianas[mas], 1)} pp o más."
    else:
        insight = (f"{mas} tiene la curva más a la derecha (mediana de {_num_es(medianas[mas], 1)} pp de atraso); "
                   f"{menos}, la más a la izquierda ({_num_es(medianas[menos], 1)} pp).")
    return _a_json(fig), insight, fuera


def _grafico_problemas_localidad(obras):
    """Barras horizontales apiladas: obras retrasadas y suspendidas por localidad."""
    tot = Counter(o["localidad"] for o in obras if o["localidad_codigo"])
    grupos = defaultdict(Counter)
    for o in obras:
        if o["localidad_codigo"] and o["estado"] in PROBLEMAS:
            grupos[o["localidad"]][o["estado"]] += 1
    if not grupos:
        return None, "Ninguna obra está retrasada ni suspendida con estos filtros."
    locs = sorted(grupos, key=lambda l: (-sum(grupos[l].values()), -grupos[l]["Retrasada"], l))[::-1]
    totales = [sum(grupos[l].values()) for l in locs]
    fig = go.Figure()
    for estado in PROBLEMAS:
        fig.add_trace(go.Bar(
            y=locs, x=[grupos[l][estado] for l in locs], name=PLURAL_ESTADO[estado], orientation="h", width=0.62,
            marker=dict(color=COLOR_ESTADO[estado], line=dict(color="#fffdf9", width=2)),
            customdata=[tot[l] for l in locs],
            hovertemplate=f"<b>%{{y}}</b><br>{PLURAL_ESTADO[estado]}: %{{x}} de %{{customdata}} obras<extra></extra>",
        ))
    fig.add_trace(go.Scatter(
        y=locs, x=totales, mode="text", text=[str(t) for t in totales], textposition="middle right",
        textfont=dict(color=TEXTO, size=11), hoverinfo="skip", cliponaxis=False, showlegend=False,
    ))
    _layout(
        fig,
        height=max(220, 28 * len(locs) + 70),
        barmode="stack",
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=11, color=TEXTO),
                    traceorder="normal"),
        margin=dict(l=8, r=30, t=32, b=8),
        xaxis=dict(gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10), dtick=1 if max(totales) <= 10 else None,
                   title=dict(text="Obras", font=dict(size=11))),
        yaxis=dict(tickfont=dict(size=12, color=TEXTO), automargin=True),
    )
    top = locs[-1]
    g = grupos[top]
    partes = [_plural(g[e], uno, varios) for e, uno, varios in
              (("Retrasada", "retrasada", "retrasadas"), ("Suspendida", "suspendida", "suspendidas")) if g[e]]
    insight = (f"{top} concentra {_plural(sum(g.values()), 'obra con problemas', 'obras con problemas')} "
               f"({' y '.join(partes)}): el {_pct(100 * sum(g.values()) / tot[top])} de sus obras.")
    return _a_json(fig), insight


# ----------------------------- Multivariado --------------------------------
def _indicadores_localidad(obras):
    """Seis indicadores por localidad para las vistas multivariadas."""
    grupos = defaultdict(list)
    for o in obras:
        if o["localidad_codigo"]:
            grupos[o["localidad"]].append(o)
    filas = []
    for loc, os in grupos.items():
        valor, pagos = {}, {}
        for o in os:
            k = o["contrato"] or f"obra-{o['id']}"
            if o["valor"] and o["valor"] > 0:
                valor[k] = max(valor.get(k, 0), o["valor"])
                if o["pagado"] is not None:
                    pagos[k] = (o["pagado"], o["valor"])
        n_prob = sum(o["estado"] in PROBLEMAS for o in os)
        filas.append({
            "localidad": loc,
            "n": len(os),
            "avance": _prom(o["avance"] for o in os),
            "atraso": _prom(o["atraso"] for o in os),
            "valor": sum(valor.values()),
            "pct_pagado": 100 * sum(p for p, _ in pagos.values()) / sum(v for _, v in pagos.values()) if pagos else None,
            "predios": sum(o["predios_pendientes"] or 0 for o in os),
            "problemas": n_prob,
            "pct_problemas": 100 * n_prob / len(os),
        })
    return filas


def _grafico_burbujas_localidad(ind):
    """Burbujas: avance (x), atraso (y), valor contratado (tamaño) y % de obras con problemas (color)."""
    datos = [d for d in ind if d["avance"] is not None and d["atraso"] is not None]
    if len(datos) < 2:
        return None, "Se necesitan al menos dos localidades con avance para comparar."
    max_valor = max(d["valor"] for d in datos) or 1
    x_med = mean(d["avance"] for d in datos)
    y_med = mean(d["atraso"] for d in datos)
    criticas = [d for d in datos if d["avance"] < x_med and d["atraso"] > y_med]
    # Nombre visible solo en las que más pesan; el resto se ve al pasar el cursor
    destacadas = {d["localidad"] for d in criticas} | {
        d["localidad"] for d in sorted(datos, key=lambda d: d["valor"], reverse=True)[:4]}

    fig = go.Figure()
    fig.add_shape(type="line", x0=x_med, x1=x_med, y0=0, y1=1, yref="paper",
                  line=dict(color="#cdbfae", width=1.2, dash="dash"), layer="below")
    fig.add_shape(type="line", y0=y_med, y1=y_med, x0=0, x1=1, xref="paper",
                  line=dict(color="#cdbfae", width=1.2, dash="dash"), layer="below")
    fig.add_trace(go.Scatter(
        x=[d["avance"] for d in datos], y=[d["atraso"] for d in datos], mode="markers+text",
        text=[d["localidad"] if d["localidad"] in destacadas else "" for d in datos],
        textposition="top center", textfont=dict(size=10.5, color=TEXTO),
        marker=dict(
            size=[max(d["valor"], 0) for d in datos], sizemode="area", sizeref=2 * max_valor / 62 ** 2, sizemin=6,
            color=[d["pct_problemas"] for d in datos], colorscale=RAMPA_VINO, cmin=0, cmax=100,
            line=dict(color=_rgba("#5e1d19", 0.45), width=1.2), opacity=0.92,
            colorbar=dict(title=dict(text="% obras con<br>problemas", font=dict(size=10.5)), ticksuffix=" %",
                          thickness=10, len=0.75, tickfont=dict(size=10), outlinewidth=0),
        ),
        customdata=[[d["localidad"], _pesos_cortos(d["valor"]), d["pct_problemas"], d["n"]] for d in datos],
        hovertemplate="<b>%{customdata[0]}</b><br>Avance: %{x:.1f} %<br>Atraso: %{y:.1f} pp"
                      "<br>Valor contratado: %{customdata[1]}<br>Obras con problemas: %{customdata[2]:.0f} %"
                      " de %{customdata[3]}<extra></extra>",
        showlegend=False,
    ))
    _layout(
        fig,
        height=440,
        margin=dict(l=8, r=8, t=16, b=8),
        hovermode="closest",
        annotations=[
            dict(x=0.01, y=0.99, xref="paper", yref="paper", xanchor="left", yanchor="top", showarrow=False,
                 text="<b>Poco avance y mucho atraso</b>", font=dict(size=11, color=PRIMARIO)),
            dict(x=0.99, y=0.01, xref="paper", yref="paper", xanchor="right", yanchor="bottom", showarrow=False,
                 text="Mucho avance y poco atraso", font=dict(size=11, color=TEXTO_2)),
        ],
        xaxis=dict(ticksuffix=" %", gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10),
                   title=dict(text="Avance físico promedio", font=dict(size=11))),
        yaxis=dict(ticksuffix=" pp", gridcolor=GRILLA, zeroline=True, zerolinecolor="#d9cfc3", tickfont=dict(size=10),
                   title=dict(text="Atraso promedio", font=dict(size=11))),
    )
    if criticas:
        d = max(criticas, key=lambda d: d["valor"])
        cual = f"Es {d['localidad']}" if len(criticas) == 1 else f"Entre ellas, {d['localidad']} pesa más"
        insight = (f"{_plural(len(criticas), 'localidad combina', 'localidades combinan')} poco avance y mucho "
                   f"atraso (por debajo y por encima del promedio). {cual}: "
                   f"{_pesos_cortos(d['valor'])} contratados, {_pct(d['avance'])} de avance, "
                   f"{_num_es(d['atraso'], 1)} pp de atraso y el {_pct(d['pct_problemas'])} de sus obras con problemas.")
    else:
        insight = "Ninguna localidad está a la vez por debajo del avance promedio y por encima del atraso promedio."
    return _a_json(fig), insight


INDICADORES_PERFIL = [
    ("avance", "Avance físico", lambda v: _pct(v)),
    ("atraso", "Atraso", lambda v: f"{_num_es(v, 1)} pp"),
    ("pct_pagado", "% pagado", lambda v: _pct(v)),
    ("valor", "Valor contratado", _pesos_cortos),
    ("predios", "Predios pendientes", lambda v: _num_es(v)),
    ("pct_problemas", "Obras con problemas", lambda v: _pct(v)),
]


def _grafico_perfil_localidad(ind):
    """Mapa de calor de perfil: localidad × indicador. El color es la posición relativa de la
    localidad dentro de cada columna (0 = la más baja, 1 = la más alta); el texto, el valor real."""
    if not ind:
        return None, "No hay localidades para estos filtros."
    filas = sorted(ind, key=lambda d: (d["pct_problemas"], d["atraso"] or 0), reverse=True)[::-1]
    n = len(filas)
    z, texto, hover = [], [], []
    for d in filas:
        fz, ft, fh = [], [], []
        for clave, nombre, fmt in INDICADORES_PERFIL:
            v = d[clave]
            col = [x[clave] for x in filas if x[clave] is not None]
            if v is None:
                fz.append(None)
                ft.append("")
                fh.append(f"{nombre}: sin dato")
                continue
            menores = sum(x < v for x in col)
            iguales = sum(x == v for x in col) - 1
            pos = 0.5 if len(col) == 1 else (menores + iguales / 2) / (len(col) - 1)
            fz.append(pos)
            ft.append(fmt(v))
            fh.append(f"{nombre}: {fmt(v)}<br>Mayor que {menores} de {len(col) - 1} localidades")
        z.append(fz)
        texto.append(ft)
        hover.append(fh)
    columnas = [nombre for _, nombre, _ in INDICADORES_PERFIL]
    fig = go.Figure()
    if any(v is None for fila in z for v in fila):
        fig.add_trace(go.Heatmap(  # capa gris solo donde no hay dato
            z=[[1 if v is None else None for v in fila] for fila in z], x=columnas,
            y=[d["localidad"] for d in filas], colorscale=[[0, "#e9e2d8"], [1, "#e9e2d8"]], showscale=False,
            xgap=3, ygap=3, text=[["sin dato" if v is None else "" for v in fila] for fila in z],
            texttemplate="%{text}", textfont=dict(size=10.5, color=TEXTO_2), hoverinfo="skip",
        ))
    fig.add_trace(go.Heatmap(
        z=z, x=columnas, y=[d["localidad"] for d in filas], text=texto, customdata=hover,
        colorscale=RAMPA_VINO, zmin=0, zmax=1, xgap=3, ygap=3,
        hovertemplate="<b>%{y}</b><br>%{customdata}<extra></extra>",
        colorbar=dict(tickvals=[0, 1], ticktext=["Más baja", "Más alta"], thickness=10, len=0.6,
                      tickfont=dict(size=10), outlinewidth=0),
    ))
    # El valor de cada celda va como anotación para elegir el color del texto según el fondo
    # (Plotly elige gris en los tonos medios y se lee mal): blanco sobre celdas oscuras.
    anotaciones = [
        dict(x=columnas[j], y=d["localidad"], text=texto[i][j], showarrow=False,
             font=dict(size=11, color="#fffdf9" if z[i][j] >= 0.55 else TEXTO))
        for i, d in enumerate(filas) for j in range(len(columnas)) if z[i][j] is not None
    ]
    _layout(
        fig,
        height=max(260, 30 * n + 70),
        margin=dict(l=8, r=8, t=8, b=8),
        annotations=anotaciones,
        xaxis=dict(side="top", tickfont=dict(size=11.5, color=TEXTO), showgrid=False),
        yaxis=dict(tickfont=dict(size=11.5, color=TEXTO), showgrid=False, automargin=True),
    )
    # Localidad más veces en el tercio alto de los indicadores "preocupantes"
    preocupantes = ["atraso", "predios", "pct_problemas"]
    tercio = max(1, round(n / 3))
    veces = Counter()
    for clave in preocupantes:
        for d in sorted([d for d in filas if d[clave] is not None], key=lambda d: d[clave], reverse=True)[:tercio]:
            veces[d["localidad"]] += 1
    if veces and n >= 3:
        loc, k = veces.most_common(1)[0]
        insight = (f"{loc} está en el tercio más alto en {k} de los 3 indicadores preocupantes "
                   f"(atraso, predios pendientes y obras con problemas).")
    else:
        insight = "Con tan pocas localidades, la posición relativa dice poco: compare los valores de cada celda."
    return _a_json(fig), insight


def _modelo_activo():
    """Modelo de riesgo seleccionado en la versión activa (None si no se ha entrenado
    o si la base aún no tiene las tablas del modelo)."""
    fuentes = fuentes_riesgo()
    return fetch_one(
        f"""
        SELECT version, modelo, supera_linea_base, entrenado_en
        FROM {fuentes["metricas"]} mm
        WHERE version = {fuentes["version"]} AND seleccionado
        """
    )


ETIQUETA_RIESGO = {
    "Alto": "Riesgo alto",
    "Medio": "Riesgo medio",
    "Bajo": "Riesgo bajo",
    "Prorrogada": "Ya prorrogada (hecho, no estimación)",
}
LOCALIDADES_VISIBLES = 10  # el resto se ve con "Ver todas" en el frontend


def _figura_riesgo(grupos, locs):
    """Barras horizontales apiladas por nivel, con el total de obras al final de cada barra.
    La leyenda la dibuja el frontend (para poder aclarar que "Prorrogada" es un hecho)."""
    locs = list(reversed(locs))  # Plotly dibuja de abajo hacia arriba: la primera queda arriba
    totales = [sum(grupos[l][n] for n in NIVELES_RIESGO) for l in locs]
    fig = go.Figure()
    for nivel in NIVELES_RIESGO:
        valores = [grupos[l][nivel] for l in locs]
        if not any(valores):
            continue
        fig.add_trace(go.Bar(
            y=locs, x=valores, name=ETIQUETA_RIESGO[nivel], orientation="h", width=0.62,
            marker=dict(color=COLOR_RIESGO[nivel], line=dict(color="#fffdf9", width=2)),
            hovertemplate=f"<b>%{{y}}</b><br>{ETIQUETA_RIESGO[nivel]}: %{{x}} obras<extra></extra>",
        ))
    fig.add_trace(go.Scatter(  # total al final de la barra
        y=locs, x=totales, mode="text", text=[str(t) for t in totales], textposition="middle right",
        textfont=dict(color=TEXTO, size=11), hoverinfo="skip", cliponaxis=False,
    ))
    _layout(
        fig,
        height=max(200, 28 * len(locs) + 40),
        barmode="stack",
        margin=dict(l=8, r=30, t=8, b=8),
        xaxis=dict(gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10),
                   title=dict(text="Obras", font=dict(size=11))),
        yaxis=dict(tickfont=dict(size=12, color=TEXTO), automargin=True),
    )
    return _a_json(fig)


def _grafico_riesgo_localidad(obras, modelo):
    """Obras por nivel de riesgo de atraso en cada localidad.

    Devuelve (figura con las LOCALIDADES_VISIBLES primeras, figura con todas, n de localidades, insight).
    Orden: más obras en riesgo alto primero, luego medio, luego el total."""
    if modelo is None:
        return None, None, 0, "El modelo de riesgo aún no se ha entrenado: el riesgo de las obras está sin calcular."
    grupos = defaultdict(Counter)
    for o in obras:
        if o["localidad_codigo"] and o["riesgo"] in NIVELES_RIESGO:
            grupos[o["localidad"]][o["riesgo"]] += 1
    if not grupos:
        return None, None, 0, "No hay obras con riesgo calculado para estos filtros."
    locs = sorted(grupos, key=lambda l: (-grupos[l]["Alto"], -grupos[l]["Medio"], -sum(grupos[l].values()), l))

    fig_todas = _figura_riesgo(grupos, locs)
    fig_top = _figura_riesgo(grupos, locs[:LOCALIDADES_VISIBLES]) if len(locs) > LOCALIDADES_VISIBLES else fig_todas

    altos = {l: grupos[l]["Alto"] for l in locs if grupos[l]["Alto"]}
    n_alto = sum(altos.values())
    if not altos:
        insight = "Ninguna obra en ejecución tiene riesgo alto de prórroga con estos filtros."
    else:
        top = max(altos, key=altos.get)
        insight = f"{_plural(n_alto, 'obra tiene', 'obras tienen')} riesgo alto de prórroga"
        if len(altos) == 1:
            insight += f", {'en' if n_alto == 1 else 'todas en'} {top}."
        else:
            insight += f"; {top} concentra {altos[top]}."
    return fig_top, fig_todas, len(locs), insight


def _obras_mayor_riesgo(obras, n=5):
    """Las n obras con mayor probabilidad estimada de prórroga (solo Alto, Medio o Bajo:
    las prorrogadas ya son un hecho y no entran en la lista)."""
    con_prob = [o for o in obras if o["riesgo"] in ("Alto", "Medio", "Bajo") and o["prob_riesgo"] is not None]
    con_prob.sort(key=lambda o: o["prob_riesgo"], reverse=True)
    return [
        {"id": o["id"], "nombre": o["nombre"], "localidad": o["localidad"] or "Sin localidad",
         "nivel": o["riesgo"], "probabilidad": o["prob_riesgo"], "secop_url": o["secop_url"]}
        for o in con_prob[:n]
    ]


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------
@router.get("")
def dashboard(
    localidad: str | None = Query(None, description="Código de localidad, p. ej. '08'"),
    tipo: str | None = Query(None, description="Tipo de contrato (o 'Sin dato')"),
    periodo: str | None = Query(None, description="Año de inicio del contrato, p. ej. '2024'"),
):
    todas = _cargar_obras()
    obras = [
        o
        for o in todas
        if (not localidad or o["localidad_codigo"] == localidad)
        and (not tipo or o["tipo"] == tipo)
        and (not periodo or str(o["anio"]) == periodo)
    ]
    resumen = _resumen(obras)

    fig_anio, rango_anios, insight_anio = _grafico_por_anio(obras)
    fig_loc, insight_loc, n_loc = _grafico_por_localidad(obras, resumen["avance"])
    fig_estados, leyenda_estados, insight_estados = _grafico_estados(resumen)
    fig_etapas, insight_etapas = _grafico_etapas(obras)
    fig_disp, insight_disp = _grafico_atraso_dispersion(obras)
    fig_pagado, insight_pagado, n_contratos_pagado, zonas_pagado = _grafico_pagado_avance(obras)
    fig_caja, insight_caja = _grafico_atraso_etapa(obras)
    fig_dens, insight_dens, n_fuera_dens = _grafico_atraso_tipo(obras)
    fig_prob, insight_prob = _grafico_problemas_localidad(obras)
    indicadores_loc = _indicadores_localidad(obras)
    fig_burb, insight_burb = _grafico_burbujas_localidad(indicadores_loc)
    fig_perfil, insight_perfil = _grafico_perfil_localidad(indicadores_loc)
    modelo = _modelo_activo()
    fig_riesgo, fig_riesgo_todas, n_loc_riesgo, insight_riesgo = _grafico_riesgo_localidad(obras, modelo)
    por_nivel = Counter(o["riesgo"] for o in obras)

    actualizaciones = [o["actualizacion"] for o in todas if o["actualizacion"]]
    return {
        "total_general": len(todas),
        "actualizado": max(actualizaciones) if actualizaciones else None,
        "opciones": _opciones(todas),
        "resumen": resumen,
        "avance_anio": {"figura": fig_anio, "rango": rango_anios, "insight": insight_anio},
        "avance_localidad": {"figura": fig_loc, "n_localidades": n_loc, "insight": insight_loc},
        "estados": {"figura": fig_estados, "leyenda": leyenda_estados, "insight": insight_estados},
        "etapas": {"figura": fig_etapas, "total": resumen["total"], "insight": insight_etapas},
        # Bivariados
        "atraso_dispersion": {"figura": fig_disp, "insight": insight_disp},
        "pagado_avance": {"figura": fig_pagado, "insight": insight_pagado, "n_contratos": n_contratos_pagado,
                          "zonas": zonas_pagado},
        "atraso_etapa": {"figura": fig_caja, "insight": insight_caja},
        "atraso_tipo": {"figura": fig_dens, "insight": insight_dens, "n_fuera": n_fuera_dens,
                        "min_obras": MIN_OBRAS_DENSIDAD},
        "problemas_localidad": {"figura": fig_prob, "insight": insight_prob},
        # Multivariados
        "burbujas_localidad": {"figura": fig_burb, "insight": insight_burb},
        "perfil_localidad": {"figura": fig_perfil, "insight": insight_perfil, "n_localidades": len(indicadores_loc)},
        "riesgo_localidad": {
            "figura": fig_riesgo,                 # las LOCALIDADES_VISIBLES con más riesgo
            "figura_todas": fig_riesgo_todas,     # todas las localidades ("Ver todas")
            "n_localidades": n_loc_riesgo,
            "n_visibles": min(n_loc_riesgo, LOCALIDADES_VISIBLES),
            "insight": insight_riesgo,
            "n_alto": resumen["riesgoAlto"],
            "n_evaluadas": sum(por_nivel[n] for n in ("Alto", "Medio", "Bajo")),
            "por_nivel": dict(por_nivel),
            "top_obras": _obras_mayor_riesgo(obras),
            "colores": COLOR_RIESGO,
            "umbrales": UMBRALES,
            "modelo": {
                "entrenado": modelo is not None,
                "version": modelo["version"] if modelo else None,
                "nombre": NOMBRE_MODELO.get(modelo["modelo"]) if modelo else None,
                "supera_linea_base": modelo["supera_linea_base"] if modelo else None,
            },
        },
    }
