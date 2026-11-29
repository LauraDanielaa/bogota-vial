# Modelos de machine learning

Este directorio contiene los modelos analíticos del proyecto. Cada modelo se encuentra en su propio
subdirectorio con su documentación; en la raíz de `ml/` solo se ubican los componentes compartidos.

| Modelo | Propósito | Tablas de resultados |
|---|---|---|
| [riesgo_prorroga](riesgo_prorroga/README.md) | Estima la probabilidad de que el contrato de una obra sea prorrogado y la traduce en un nivel de riesgo de atraso | `ml_prorroga_metricas`, `ml_prorroga_contrato`, `ml_riesgo_obra` |
| [atipicos](atipicos/README.md) | Identifica los contratos que se apartan del patrón habitual entre los 913 contratos del IDU y explica el motivo | `ml_atipicos_ejecucion`, `ml_atipicos_contrato` |

```
ml/
├── run_ml.py           punto de entrada: python run_ml.py <modelo>
├── comun/              conexión a PostGIS compartida
├── riesgo_prorroga/    modelo de riesgo de atraso
├── atipicos/           modelo de contratos atípicos
├── models/             artefactos entrenados del modelo de riesgo (excluidos del repositorio)
├── Dockerfile          imagen del servicio ml (Python 3.12)
└── requirements.txt    dependencias de todos los modelos
```

Los modelos leen las vistas generadas por el ETL y escriben en tablas con prefijo `ml_`, definidas en
`etl/sql/06_ml.sql`. El ETL no elimina estas tablas, de modo que los resultados se conservan entre recargas de
datos. El backend no carga ningún modelo: únicamente consulta dichas tablas.

## Ejecución

Los modelos dependen de las vistas del ETL, por lo que deben ejecutarse después de este.

```bash
# Con Docker
docker compose run --rm etl
docker compose run --rm ml riesgo_prorroga
docker compose run --rm -e COMMIT_GIT=$(git rev-parse HEAD) ml atipicos

# Sin Docker (Python 3.12)
pip install -r ml/requirements.txt
python ml/run_ml.py riesgo_prorroga
python ml/run_ml.py atipicos
```

Sin argumentos, `run_ml.py` ejecuta todos los modelos. El servicio `ml` pertenece al perfil `ml` de Docker
Compose y no se inicia con `docker compose up`.

La variable `COMMIT_GIT` solo la utiliza el modelo de contratos atípicos, para evitar ejecuciones repetidas
sobre el mismo commit. Fuera de Docker se obtiene automáticamente de git.

## Ejecución en producción

En producción los modelos se ejecutan de forma automática. En cada push a `main`, el workflow de despliegue
invoca `deploy/actualizar-modelos.sh`, que evalúa para cada modelo si debe ejecutarse:

| Modelo | Criterio de ejecución |
|---|---|
| `riesgo_prorroga` | Solo si la base no contiene un modelo entrenado. El resultado se conserva hasta que se solicite un reentrenamiento (*Run workflow* con la opción correspondiente, o `--recalcular` en el servidor) |
| `atipicos` | Una vez por commit. Si el commit ya cuenta con una ejecución exitosa, no se repite |

Si algún modelo debe ejecutarse, el ETL corre una sola vez y a continuación los modelos pendientes. Un fallo
en un modelo no impide la ejecución de los demás; la aplicación conserva los resultados anteriores y el
workflow registra una advertencia.

## Incorporación de un nuevo modelo

1. Crear `ml/<modelo>/` con un módulo que exponga una función `main()` y su README.
2. Registrarlo en el diccionario `MODELOS` de `run_ml.py`.
3. Si requiere vistas o tablas, agregar su sección al final de `etl/sql/06_ml.sql`. Las tablas deben crearse
   con `CREATE TABLE IF NOT EXISTS` y un prefijo propio (`ml_<modelo>_`) para que el ETL no las elimine.
4. Agregar las dependencias nuevas a `requirements.txt`.
5. Para su ejecución en producción, definir la función `toca_<modelo>` en `deploy/actualizar-modelos.sh` e
   incluirlo en la lista `MODELOS` de dicho script.
