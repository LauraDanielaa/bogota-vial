"""Análisis del modelo de riesgo de prórroga para la pestaña Estimaciones del dashboard.

Todo se calcula con lo que ya guardó ml/riesgo_prorroga en ml_prorroga_contrato:
  * Predicciones fuera de pliegue (origen = 'fuera_de_pliegue'): contratos terminados con su
    etiqueta real; el modelo no los vio al entrenar, así que sirven para medir el acierto.
  * Contratos vigentes (origen = 'vigente'): reciben la estimación y sus 3 factores principales.

El backend no carga el modelo ni recalcula nada. Si el modelo no se ha entrenado (o las tablas
no existen), responde "entrenado": false.
"""

from collections import Counter

import plotly.graph_objects as go
from fastapi import APIRouter

from app.db import fetch_all
from app.routers.dashboard import COLOR_RIESGO, GRILLA, TEXTO, TEXTO_2, _a_json, _layout, _num_es, _pct, _plural
from app.routers.modelo import SQL_VERSION_ACTIVA, UMBRALES, riesgo_disponible

router = APIRouter(prefix="/modelo", tags=["modelo"])

# Umbral con el que se cuenta una "prórroga prevista" al medir el acierto: el mismo desde el que
# el dashboard muestra riesgo medio o alto.
UMBRAL_ACIERTO = UMBRALES["medio"]

# Nombre en español de cada variable de los factores (las del historial se agrupan)
NOMBRE_VARIABLE = {
    "anio_firma": "Año de firma",
    "mes_firma": "Mes de firma",
    "duracion": "Duración pactada",
    "log_valor": "Valor del contrato",
    "familia_categoria": "Categoría del bien o servicio",
    "tipo_de_contrato": "Tipo de contrato",
    "modalidad_de_contratacion": "Modalidad de contratación",
    "origen_de_los_recursos": "Origen de los recursos",
    "puede_prorrogarse": "Cláusula de prórroga",
    "historial": "Historial del contratista",
    "contratos_previos": "Historial del contratista",
    "tasa_prorroga_previa": "Historial del contratista",
}
COLOR_AUMENTA = COLOR_RIESGO["Medio"]   # carmesí de la sección de ML
COLOR_REDUCE = "#c4a27f"                # arena: tono distinto, para leer el sentido de un vistazo
COLOR_SI = COLOR_RIESGO["Alto"]         # se prorrogó (vino)
COLOR_NO = COLOR_RIESGO["Bajo"]         # no se prorrogó (rosado)


def _predicciones():
    return fetch_all(
        f"""
        SELECT probabilidad::float AS p, prorrogado, origen, factores
        FROM ml_prorroga_contrato
        WHERE version = {SQL_VERSION_ACTIVA}
        """
    )


# ---------------------------------------------------------------------------
# Desempeño: exactitud, error y F1 con las predicciones fuera de pliegue
# ---------------------------------------------------------------------------
def _desempeno(evaluadas):
    vp = sum(1 for f in evaluadas if f["p"] >= UMBRAL_ACIERTO and f["prorrogado"] == 1)
    fp = sum(1 for f in evaluadas if f["p"] >= UMBRAL_ACIERTO and f["prorrogado"] == 0)
    fn = sum(1 for f in evaluadas if f["p"] < UMBRAL_ACIERTO and f["prorrogado"] == 1)
    vn = sum(1 for f in evaluadas if f["p"] < UMBRAL_ACIERTO and f["prorrogado"] == 0)
    n = vp + fp + fn + vn
    precision = vp / (vp + fp) if vp + fp else None
    sensibilidad = vp / (vp + fn) if vp + fn else None
    f1 = (2 * precision * sensibilidad / (precision + sensibilidad)
          if precision and sensibilidad else None)
    exactitud = (vp + vn) / n if n else None
    # Referencia: una regla que siempre dijera "no se prorroga"
    exactitud_trivial = (vn + fp) / n if n else None
    return {
        "umbral": UMBRAL_ACIERTO,
        "n": n,
        "exactitud": exactitud,
        "error": None if exactitud is None else 1 - exactitud,
        "precision": precision,
        "sensibilidad": sensibilidad,
        "f1": f1,
        "exactitud_trivial": exactitud_trivial,
        "matriz": {"vp": vp, "fp": fp, "fn": fn, "vn": vn},
    }


# ---------------------------------------------------------------------------
# Gráfico: ¿acierta con los contratos que ya terminaron?
# ---------------------------------------------------------------------------
def _grafico_separacion(evaluadas):
    """Columnas apiladas: contratos terminados por tramo de probabilidad estimada (10 tramos de
    10 %), separados en prorrogados y no prorrogados. Sobre cada columna, el % que en realidad se
    prorrogó: si el modelo está bien calibrado, esa cifra sube junto con la probabilidad."""
    tramos = [{"si": 0, "no": 0} for _ in range(10)]
    for f in evaluadas:
        i = min(int(f["p"] * 10), 9)
        tramos[i]["si" if f["prorrogado"] == 1 else "no"] += 1
    xs = [10 * i + 5 for i in range(10)]
    etiquetas = [f"{10 * i}–{10 * i + 10} %" for i in range(10)]
    reales = [100 * t["si"] / (t["si"] + t["no"]) if t["si"] + t["no"] else None for t in tramos]

    fig = go.Figure()
    # Fondos de los niveles de riesgo (Bajo < 30 %, Medio 30-60 %, Alto >= 60 %)
    medio, alto = 100 * UMBRALES["medio"], 100 * UMBRALES["alto"]
    for x0, x1, nombre in ((0, medio, "Riesgo bajo"), (medio, alto, "Riesgo medio"), (alto, 100, "Riesgo alto")):
        fig.add_shape(type="rect", x0=x0, x1=x1, y0=0, y1=1, yref="paper", layer="below", line=dict(width=0),
                      fillcolor="rgba(90,22,52,0.035)" if nombre == "Riesgo medio" else "rgba(0,0,0,0)")
        fig.add_annotation(x=(x0 + x1) / 2, y=1, yref="paper", yanchor="bottom", showarrow=False, text=nombre,
                           font=dict(size=10.5, color=TEXTO_2))
    for x in (medio, alto):
        fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, yref="paper", line=dict(color=TEXTO_2, width=1, dash="dot"))

    for clave, nombre, color in (("si", "Se prorrogó", COLOR_SI), ("no", "No se prorrogó", COLOR_NO)):
        fig.add_trace(go.Bar(
            x=xs, y=[t[clave] for t in tramos], name=nombre, width=8.4,
            marker=dict(color=color, line=dict(color="#fffdf9", width=1)),
            customdata=[[e, r] for e, r in zip(etiquetas, reales)],
            hovertemplate=f"<b>Probabilidad %{{customdata[0]}}</b><br>{nombre}: %{{y}} contratos"
                          "<extra></extra>",
        ))
    totales = [t["si"] + t["no"] for t in tramos]
    fig.add_trace(go.Scatter(
        x=xs, y=totales, mode="text", textposition="top center", cliponaxis=False, hoverinfo="skip",
        text=[f"{_num_es(r)} %" if r is not None else "" for r in reales],
        textfont=dict(size=10.5, color=TEXTO), showlegend=False,
    ))
    _layout(
        fig,
        height=330,
        barmode="stack",  # la leyenda la dibuja el frontend
        margin=dict(l=8, r=8, t=26, b=8),
        xaxis=dict(range=[0, 100], tickvals=[0, 20, 40, 60, 80, 100], ticksuffix=" %", showgrid=False,
                   zeroline=False, tickfont=dict(size=10.5),
                   title=dict(text="Probabilidad de prórroga que estimó el modelo", font=dict(size=11))),
        yaxis=dict(gridcolor=GRILLA, zeroline=False, tickfont=dict(size=10.5), range=[0, max(totales) * 1.15],
                   title=dict(text="Contratos terminados", font=dict(size=11))),
    )

    def tasa(cond):
        sel = [f for f in evaluadas if cond(f["p"])]
        return (100 * sum(f["prorrogado"] == 1 for f in sel) / len(sel), len(sel)) if sel else (None, 0)

    t_alto, n_alto = tasa(lambda p: p >= UMBRALES["alto"])
    t_bajo, n_bajo = tasa(lambda p: p < UMBRALES["medio"])
    if t_alto is not None and t_bajo is not None:
        insight = (f"De los {n_alto} contratos a los que el modelo dio {_pct(alto)} o más, el {_pct(t_alto)} sí se "
                   f"prorrogó; de los {n_bajo} con menos de {_pct(medio)}, solo el {_pct(t_bajo)}.")
    else:
        insight = "El modelo aún no tiene contratos suficientes en todos los niveles para comparar."
    return _a_json(fig), insight


# ---------------------------------------------------------------------------
# Gráfico: ¿qué factores pesan en el riesgo?
# ---------------------------------------------------------------------------
def _grafico_factores(vigentes):
    """Barras divergentes: en cuántos contratos vigentes cada variable aparece entre los 3 factores
    principales (SHAP), a la derecha si aumenta el riesgo y a la izquierda si lo reduce."""
    aumenta, reduce = Counter(), Counter()
    for f in vigentes:
        vistas = set()
        for factor in f["factores"] or []:
            nombre = NOMBRE_VARIABLE.get(factor.get("variable"), factor.get("variable") or "Otra")
            if (nombre, factor.get("efecto")) in vistas:  # el historial agrupa varias variables
                continue
            vistas.add((nombre, factor.get("efecto")))
            (aumenta if factor.get("efecto") == "aumenta" else reduce)[nombre] += 1
    nombres = sorted(set(aumenta) | set(reduce), key=lambda v: aumenta[v] + reduce[v])
    if not nombres:
        return None, "Los contratos vigentes no tienen factores calculados."
    n = len(vigentes)
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=nombres, x=[-reduce[v] for v in nombres], orientation="h", name="Reduce el riesgo", width=0.62,
        marker=dict(color=COLOR_REDUCE, line=dict(color="#fffdf9", width=1)),
        text=[str(reduce[v]) if reduce[v] else "" for v in nombres], textposition="outside", cliponaxis=False,
        textfont=dict(size=10.5, color=TEXTO_2), customdata=[reduce[v] for v in nombres],
        hovertemplate="<b>%{y}</b><br>Reduce el riesgo en %{customdata} contratos<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        y=nombres, x=[aumenta[v] for v in nombres], orientation="h", name="Aumenta el riesgo", width=0.62,
        marker=dict(color=COLOR_AUMENTA, line=dict(color="#fffdf9", width=1)),
        text=[str(aumenta[v]) if aumenta[v] else "" for v in nombres], textposition="outside", cliponaxis=False,
        textfont=dict(size=10.5, color=TEXTO),
        hovertemplate="<b>%{y}</b><br>Aumenta el riesgo en %{x} contratos<extra></extra>",
    ))
    tope = max(max(aumenta.values(), default=0), max(reduce.values(), default=0))
    paso = 50 if tope > 120 else 25 if tope > 50 else 10
    ticks = list(range(-((tope // paso) + 1) * paso, ((tope // paso) + 2) * paso, paso))
    _layout(
        fig,
        height=max(250, 32 * len(nombres) + 70),
        barmode="relative",  # la leyenda la dibuja el frontend
        margin=dict(l=8, r=24, t=8, b=8),
        xaxis=dict(range=[-(max(reduce.values(), default=0) * 1.3 + tope * 0.12), tope * 1.18], tickvals=ticks, ticktext=[str(abs(t)) for t in ticks],
                   gridcolor=GRILLA, zeroline=True, zerolinecolor=TEXTO_2, zerolinewidth=1,
                   tickfont=dict(size=10), title=dict(text="Contratos vigentes", font=dict(size=11))),
        yaxis=dict(tickfont=dict(size=11.5, color=TEXTO), automargin=True),
    )
    top = max(aumenta, key=aumenta.get) if aumenta else None
    if top:
        insight = (f"{top} es lo que más empuja el riesgo hacia arriba: aparece en "
                   f"{_plural(aumenta[top], 'contrato', 'contratos')} de los {n} vigentes.")
    else:
        insight = f"En los {n} contratos vigentes, los factores principales reducen el riesgo."
    return _a_json(fig), insight


@router.get("/analisis")
def analisis_modelo():
    """Gráficos y desempeño del modelo de riesgo para el dashboard (versión activa)."""
    if not riesgo_disponible():
        return {"entrenado": False}
    filas = _predicciones()
    evaluadas = [f for f in filas if f["origen"] == "fuera_de_pliegue" and f["prorrogado"] is not None]
    vigentes = [f for f in filas if f["origen"] == "vigente"]
    if not evaluadas:
        return {"entrenado": False}
    fig_sep, insight_sep = _grafico_separacion(evaluadas)
    fig_fac, insight_fac = _grafico_factores(vigentes)
    return {
        "entrenado": True,
        "desempeno": _desempeno(evaluadas),
        "separacion": {"figura": fig_sep, "insight": insight_sep, "n": len(evaluadas)},
        "factores": {"figura": fig_fac, "insight": insight_fac, "n": len(vigentes)},
    }
