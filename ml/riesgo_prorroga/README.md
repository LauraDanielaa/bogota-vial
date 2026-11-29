# Riesgo de atraso (modelo de prórroga)

Este modelo estima la probabilidad de que un contrato del IDU sea prorrogado, es decir, que registre días
adicionados en SECOP II. La probabilidad se asigna a cada obra del mapa como nivel de riesgo de atraso: alto,
medio o bajo. Se trata de una estimación estadística basada en contratos anteriores, no de un dato oficial del
IDU, y así se presenta en la aplicación.

```bash
docker compose run --rm etl                    # ETL
docker compose run --rm ml riesgo_prorroga     # entrenamiento (aproximadamente un minuto)
```

| Archivo | Función |
|---|---|
| `entrenar.py` | Script principal: compara los modelos, calibra el seleccionado, explica cada predicción y guarda los resultados |
| `datos.py` | Lectura de contratos y construcción de variables; define además las columnas excluidas |
| `modelos.py` | Definición de los cuatro modelos candidatos |
| `factores.py` | Cálculo con SHAP de los tres factores principales de cada contrato y su redacción |

## Datos de entrenamiento

La fuente es la vista `v_ml_contratos` de `etl/sql/06_ml.sql`: los 913 contratos de `clean_secop` (todos los
del IDU salvo los de prestación de servicios), complementados con columnas de SECOP que `clean_secop` no
incluye, como la duración pactada o la posibilidad de prórroga.

Un contrato se considera prorrogado si tiene días adicionados. Los contratos vigentes sin prórroga no se usan
para entrenar, ya que su resultado final aún se desconoce; solo reciben una predicción. Con los datos actuales,
el conjunto de entrenamiento tiene 760 contratos (275 prorrogados, 36 %) y hay 153 contratos vigentes.

## Variables

Solo se utiliza información disponible en la fecha de firma del contrato:

| Variable | Origen |
|---|---|
| Tipo de contrato, modalidad y origen de los recursos | `clean_secop` |
| Posibilidad de prórroga | `el_contrato_puede_ser_prorrogado` |
| Familia de la categoría | Primeros cuatro dígitos del código UNSPSC |
| Valor | Escala logarítmica |
| Duración pactada | Texto de SECOP (`24 Mes(es)` equivale a 720 días), con un indicador para valores faltantes |
| Año y mes de firma | Fecha de firma |
| Historial del contratista | Número de contratos previos con el IDU y proporción de los terminados que fueron prorrogados. Solo se consideran los firmados antes del contrato evaluado |

Se excluyen las columnas que revelan el resultado: el estado del contrato ("Modificado" aparece en casi todos
los prorrogados), la fecha de fin y cualquier duración derivada de ella (incluye la prórroga), la fecha de
notificación de la prórroga y la fecha de última actualización. La vista no expone estas columnas y
`entrenar.py` verifica mediante `assert` que ninguna se haya incorporado al modelo.

## Entrenamiento

Se comparan cuatro modelos, todos con clases balanceadas: una línea base que predice siempre la tasa general de
prórroga, regresión logística, random forest y gradient boosting. Cada uno se evalúa mediante:

- Validación cruzada estratificada de 5 pliegues.
- Validación temporal: entrenamiento con contratos firmados hasta 2023 y prueba con los de 2024 en adelante,
  el escenario más cercano al uso real.

Se selecciona el modelo con mayor PR-AUC en validación cruzada y se calibra con una función sigmoide para que
sus probabilidades sean interpretables. Las probabilidades de los contratos de entrenamiento se obtienen fuera
de pliegue; las de los contratos vigentes, del modelo entrenado con todos los datos.

Se exige que el modelo supere a la línea base en al menos 0,10 de PR-AUC en validación cruzada y 0,05 en la
validación temporal. En caso contrario se genera una advertencia en la consola, en la tabla de métricas y en la
aplicación.

| Modelo | PR-AUC (validación cruzada) | PR-AUC (2024 en adelante) |
|---|---|---|
| Línea base | 0,36 | 0,53 |
| Regresión logística | 0,71 | 0,82 |
| Random forest | 0,77 | 0,86 |
| Gradient boosting (seleccionado) | 0,78 | 0,85 |

Para explicar cada predicción se aplica SHAP sobre el modelo sin calibrar (la calibración no altera la
dirección del efecto de las variables) y se redactan los tres factores de mayor peso, por ejemplo: "El
contratista prorrogó el 67 % de sus 3 contratos anteriores".

## Asignación del riesgo a las obras

Cada obra se asocia a su contrato mediante `secop_id_contrato` y recibe un nivel a través de la función
`clasificar_riesgo`, que aplica las siguientes reglas en orden:

1. **No aplica**: la obra está finalizada o caducada.
2. **Sin dato**: la obra no tiene contrato en SECOP.
3. **Prorrogada**: el contrato ya registra días adicionados. Se trata de un hecho, no de una estimación.
4. **Alto** a partir de 60 % de probabilidad, **medio** a partir de 30 % y **bajo** por debajo de ese valor.

Distribución actual de las 124 obras: 53 prorrogadas, 39 no aplica, 19 en riesgo alto, 6 en riesgo medio,
6 sin dato y 1 en riesgo bajo.

## Almacenamiento de resultados

| Ubicación | Contenido |
|---|---|
| `ml_prorroga_metricas` | Métricas de cada candidato por versión y modelo seleccionado |
| `ml_prorroga_contrato` | Probabilidad y factores de cada contrato |
| `ml_riesgo_obra` | Nivel, probabilidad, días adicionados y factores de cada obra |
| `ml/models/riesgo_prorroga/` | Modelo entrenado (`.joblib`) y métricas (`.json`) por versión |

Cada entrenamiento genera una versión nueva (`AAAAMMDD-HHMMSS`) y el backend utiliza la más reciente
(`v_prorroga_version_activa`). El riesgo de cada obra se mantiene hasta el siguiente entrenamiento, aunque se
vuelva a ejecutar el ETL. En producción el entrenamiento solo ocurre en el primer despliegue o cuando se
solicita explícitamente (ver [ml/README.md](../README.md#ejecución-en-producción)).

## Limitaciones

- El modelo predice prórrogas contractuales, no atrasos físicos. Ambos fenómenos están relacionados pero no
  son equivalentes: un contrato puede prorrogarse por razones administrativas y una obra puede presentar
  atraso sin prórroga.
- Los umbrales de 30 % y 60 % son un punto de partida y no se derivan de un análisis de costos.
- Las obras que comparten contrato reciben el mismo nivel de riesgo.
- Los contratistas sin contratos previos con el IDU carecen de historial, por lo que el modelo dispone de
  menos información sobre ellos.
