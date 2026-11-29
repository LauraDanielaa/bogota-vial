# Contratos atípicos

Este modelo identifica, entre los 913 contratos del IDU registrados en SECOP II, aquellos que se apartan del
patrón habitual, y explica en qué se diferencian de los contratos comparables. En la aplicación solo se
muestran los que tienen obra asociada en el mapa: mediante una etiqueta "Contrato atípico" en el listado, un
anillo punteado alrededor del punto en el mapa y una fila en el dashboard.

Que un contrato sea atípico no implica ninguna irregularidad; puede tratarse de una obra de mayor tamaño o
complejidad. Por esta razón la aplicación no muestra el puntaje del modelo, no presenta rankings, no expone
datos del contratista y acompaña siempre la marca con esta aclaración.

```bash
docker compose run --rm etl
docker compose run --rm -e COMMIT_GIT=$(git rev-parse HEAD) ml atipicos
```

| Archivo | Función |
|---|---|
| `ejecutar.py` | Script principal: verifica el commit, calcula, valida, imprime el resumen y guarda en la base |
| `datos.py` | Lectura de contratos y construcción de variables. Reutiliza `leer_contratos` del modelo de riesgo y la conexión de `comun/` |
| `modelo.py` | IsolationForest, sus parámetros y las semillas de validación |
| `motivos.py` | Comparación de cada contrato con su grupo y redacción de los motivos |

## Datos y variables

El modelo utiliza la misma vista que el modelo de riesgo, `v_ml_contratos`, y toma de `clean_secop` el enlace
de cada proceso en SECOP para su revisión manual. Se entrena y califica sobre los 913 contratos, ya que estos
constituyen la población de referencia.

| Variable | Cálculo |
|---|---|
| Valor | log(1 + valor del contrato) |
| Plazo pactado | En días, a partir del texto `duraci_n_del_contrato`. No se usa la fecha de fin porque incluye las prórrogas |
| Valor por día | log(1 + valor / plazo pactado) |
| Días adicionados | Días de prórroga registrados en SECOP |
| Tipo y modalidad | Codificación one-hot. Las categorías con menos de 10 contratos se agrupan para evitar que un contrato se marque solo por pertenecer a una modalidad poco frecuente |

A 194 contratos les falta el plazo pactado (`No definido` o texto sin valor numérico). Para calificarlos se
imputa la mediana de su tipo y modalidad; este valor imputado nunca se usa como motivo ni se representa en el
gráfico.

## Modelo

IsolationForest de scikit-learn con 500 árboles, contaminación del 5 % (aproximadamente 45 de los 913
contratos) y semilla fija en 42. El modelo entrenado no se persiste: se recalcula en cada push y en la base
quedan registrados los resultados, los parámetros y la validación.

## Motivos

IsolationForest indica qué contratos están aislados, pero no la causa. El motivo se calcula por separado
comparando cada variable del contrato con la mediana de los contratos del mismo tipo y modalidad. Si ese grupo
tiene menos de 8 contratos, la comparación se hace con los del mismo tipo y, si tampoco es suficiente, con el
total.

- En valor, plazo y valor por día, una diferencia es significativa si el contrato duplica o es inferior a la
  mitad de la mediana.
- En días adicionados la mediana suele ser 0, por lo que se aplica un margen de 90 días y solo se considera la
  diferencia hacia arriba. Tener menos prórroga que el grupo no constituye un motivo.
- El valor por día es el cociente de las dos variables anteriores; solo se usa si ni el valor ni el plazo son
  motivo por sí mismos.
- Se redactan entre una y tres de las diferencias de mayor magnitud.

Ejemplos de la ejecución actual:

- "Valor 14 veces mayor que la mediana de contratos de obra por licitación pública"
- "Plazo pactado de 43 meses, 3,3 veces lo habitual para contratos de otro tipo por contratación directa (13 meses)"
- "526 días adicionados; la mayoría de contratos de obra no tiene días adicionados"

Si el modelo aísla un contrato pero no se identifica un motivo claro, el contrato no se marca como atípico. En
la ejecución actual esto ocurre con 9 de los 45: todos tienen valor 0 en SECOP (comodatos y similares). El
modelo los aísla por ese valor, pero frente a su grupo no existe una diferencia explicable.

## Validación

Al no existir etiquetas de contrato atípico, no es posible medir la exactitud. Se aplican dos controles:

1. **Estabilidad.** El modelo se repite con cinco semillas adicionales (7, 21, 123, 2024 y 31415) y se mide
   el porcentaje de contratos marcados que se mantiene. Si el promedio es inferior al 70 %, el script emite
   una advertencia.
2. **Revisión manual.** Se imprimen los diez contratos más atípicos con sus motivos y su enlace a SECOP.

Ambos resultados se almacenan en la columna `validacion` de `ml_atipicos_ejecucion`.

| Indicador | Resultado |
|---|---|
| Contratos analizados | 913 |
| Aislados por IsolationForest | 45 |
| Atípicos (aislados y con al menos un motivo) | 36 |
| Atípicos con obra en el mapa | 4 contratos, asociados a 11 obras |
| Estabilidad con otras semillas | 94 % en promedio (entre 89 % y 97 %); el 78 % aparece en las cinco |

## Almacenamiento de resultados

| Objeto | Contenido |
|---|---|
| `ml_atipicos_ejecucion` | Una fila por ejecución: versión, fecha, commit, estado, conteos, estabilidad, parámetros y validación. Las ejecuciones fallidas quedan registradas con el error y sin resultados |
| `ml_atipicos_contrato` | Una fila por contrato y ejecución: referencia, tipo, modalidad, valor, plazo, días adicionados, aislamiento, marca de atípico, puntaje y motivos |
| `v_atipicos_ejecucion_activa` | Última ejecución exitosa. Es el único objeto que consulta el backend |

## Ejecución

En producción se ejecuta en cada push a `main` desde `deploy/actualizar-modelos.sh` (ver
[ml/README.md](../README.md#ejecución-en-producción)), con las siguientes garantías:

- **Una ejecución por commit.** El commit queda registrado en `ml_atipicos_ejecucion`; si ya existe una
  ejecución exitosa para él, no se repite. Un índice único y un bloqueo en la base evitan duplicados ante
  ejecuciones concurrentes.
- **Transacción única.** La ejecución y los 913 resultados se guardan de forma atómica. Ante un fallo, la
  aplicación conserva la ejecución anterior.
- **Aislamiento del despliegue.** Un fallo del modelo se reporta como advertencia y no afecta la
  disponibilidad del sitio.

En local se ejecuta manualmente. Sin `COMMIT_GIT` ni git disponible no es posible detectar ejecuciones previas,
por lo que el modelo siempre se ejecuta.

## Limitaciones

- El modelo considera seis variables y no incorpora información sobre el objeto del contrato ni su ejecución;
  los motivos deben interpretarse en ese contexto.
- Los días adicionados tienen un peso considerable: aparecen como motivo en 8 de los 10 contratos más
  atípicos. Esto se relaciona con el modelo de riesgo, que estima precisamente las prórrogas, y favorece a los
  contratos más antiguos, que han tenido más tiempo para prorrogarse.
- Algunos registros de SECOP presentan posibles errores de captura, como consultorías con plazos de 305 o 345
  meses. El modelo los marca como atípicos sin corregirlos, lo que también permite detectarlos.
- Muchas combinaciones de tipo y modalidad tienen pocos contratos; en esos casos la comparación se realiza con
  una referencia más general.
- La contaminación del 5 % es un parámetro de diseño. El modelo siempre aísla alrededor de 45 contratos; el
  filtro de motivos reduce esa cifra, pero no la convierte en una medida absoluta.
- La estabilidad indica que el resultado no depende del azar, no que sea correcto.
- El gráfico del dashboard omite 240 contratos: los que no tienen plazo pactado o tienen valor 0 no pueden
  representarse en escala logarítmica.
