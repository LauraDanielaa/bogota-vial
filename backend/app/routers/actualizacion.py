"""GET /api/actualizacion: fechas de la última actualización de los datos (botón de la cabecera).

- Visor de obras del IDU: la fecha de actualización más reciente de las obras (corte de datos).
- SECOP II: la fecha de descarga más reciente de los contratos.
- Modelos de ML: cuándo se calculó por última vez cada modelo (si ya existen sus tablas).

"ultima" es la fecha más reciente de las dos fuentes de datos (no de los modelos, que solo
recalculan sobre esos mismos datos).
"""

from fastapi import APIRouter

from app.db import fetch_one
from app.routers.atipicos import atipicos_disponible
from app.routers.modelo import riesgo_disponible

router = APIRouter(prefix="/actualizacion", tags=["actualizacion"])


def _fecha(v):
    return v.isoformat()[:10] if v else None


@router.get("")
def actualizacion():
    idu = fetch_one("SELECT max(fecha_actualizacion) AS f FROM obras_integradas")
    secop = fetch_one(
        "SELECT max(NULLIF(left(fecha_descarga, 10), '')::date) AS f FROM stg_secop_contratos"
    )
    fuentes = [
        {"clave": "idu", "nombre": "Visor de obras del IDU", "detalle": "Avance, estado y ubicación de las obras",
         "fecha": _fecha(idu and idu["f"])},
        {"clave": "secop", "nombre": "SECOP II", "detalle": "Contratos, pagos y prórrogas",
         "fecha": _fecha(secop and secop["f"])},
    ]
    modelos = []
    if riesgo_disponible():
        f = fetch_one("SELECT entrenado_en AS f FROM ml_prorroga_metricas "
                      "WHERE version = (SELECT version FROM v_prorroga_version_activa) AND seleccionado")
        modelos.append({"clave": "riesgo", "nombre": "Riesgo de atraso", "fecha": _fecha(f and f["f"])})
    if atipicos_disponible():
        f = fetch_one("SELECT ejecutado_en AS f FROM v_atipicos_ejecucion_activa")
        modelos.append({"clave": "atipicos", "nombre": "Contratos atípicos", "fecha": _fecha(f and f["f"])})
    fechas = [x["fecha"] for x in fuentes if x["fecha"]]
    return {
        "ultima": max(fechas) if fechas else None,
        "fuentes": fuentes,
        "modelos": [m for m in modelos if m["fecha"]],
    }
