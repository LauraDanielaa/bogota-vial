# Bogotá Vial

Observatorio de obras viales de Bogotá. El sistema integra el visor de proyectos del Instituto de Desarrollo
Urbano (IDU), los contratos publicados en SECOP II y la división político-administrativa de la ciudad, y
presenta el resultado en una aplicación web orientada al seguimiento de la ejecución de las obras.

## Documentación

| Documento | Contenido |
|---|---|
| [Descripción del programa](docs/Descripción%20del%20Programa.pdf) | Objetivos, alcance, fuentes de datos y metodología |
| [Manual de usuario y técnico](docs/Manual%20de%20Usuario%20y%20Técnico.pdf) | Uso de la aplicación, arquitectura, instalación y despliegue |
| [Modelos de machine learning](ml/README.md) | Descripción, entrenamiento y validación de los modelos |

## Funcionalidades

- **Mapa.** Ubicación de cada obra, coloreada según su avance físico o su nivel de riesgo de atraso, con
  filtros por localidad, tipo de contrato, estado y rango de avance.
- **Dashboard.** Avance ejecutado frente al programado por año y por localidad, distribución de estados,
  concentración del riesgo de atraso y contratos atípicos.
- **Listado.** Obras agrupadas por localidad, con su ficha completa y el enlace al proceso en SECOP II.
- **Asistente de consulta.** Chat que responde preguntas en lenguaje natural sobre las obras a partir de
  consultas predefinidas sobre la base de datos.
- **Modelos analíticos.** Estimación del riesgo de prórroga de cada contrato e identificación de contratos
  atípicos.

## Arquitectura

| Componente | Tecnología | Responsabilidad |
|---|---|---|
| ETL | Python, SQL | Descarga, limpieza, cruce de fuentes y carga en la base de datos |
| Base de datos | PostgreSQL 16 + PostGIS | Almacenamiento de tablas, vistas e indicadores |
| Modelos | scikit-learn, SHAP | Cálculo del riesgo de prórroga y de contratos atípicos |
| Backend | FastAPI | API de solo lectura sobre las tablas y vistas de la base |
| Frontend | React, Vite, Leaflet, Plotly | Interfaz web |
| Proxy | Caddy | Terminación HTTPS en producción |

El flujo de datos es unidireccional: el ETL genera tablas limpias y vistas en PostGIS, los modelos leen esas
vistas y escriben sus resultados en tablas con prefijo `ml_`, y el backend únicamente consulta la base. Ningún
cálculo se realiza en el momento de atender una petición.

```
bogota-vial/
├── etl/                      extracción, transformación y carga (Python + SQL)
├── backend/                  API REST (FastAPI)
├── frontend/                 aplicación web (React + Vite)
├── ml/                       modelos de machine learning
├── deploy/                   configuración y scripts del servidor de producción
├── docs/                     documentación del proyecto
├── data/                     datos crudos e intermedios (excluidos del repositorio)
├── docker-compose.yml        entorno local
└── docker-compose.prod.yml   configuración adicional para producción
```

## Fuentes de datos

El directorio `data/` no forma parte del repositorio. El ETL requiere los siguientes archivos:

| Archivo | Descripción |
|---|---|
| `data/interim/obras_idu_final.csv` | Obras del visor del IDU con los datos de su ficha |
| `data/raw/secop_contratos_idu_completo.csv` | Contratos del IDU en SECOP II |
| `data/raw/secop_ejecucion_idu.csv` | Ejecución de los contratos en SECOP II |
| `data/raw/datos_abiertos_bogota.csv` | Datos abiertos de Bogotá |
| `data/geo/localidades.geojson` | Polígonos de las 20 localidades |

Los scripts de `etl/src/extraccion/` descargan la información del visor del IDU y de datos.gov.co, y
`etl/src/transformacion/separar_tablas_idu.py` convierte la ficha de cada obra en columnas. Deben ejecutarse
desde la raíz del repositorio para que los archivos queden en `data/raw/`.

## Instalación con Docker

Requisitos: Docker con Docker Compose y el directorio `data/`.

```bash
cp .env.example .env            # definir, como mínimo, la contraseña de la base de datos
docker compose up -d --build    # base de datos, backend y frontend
docker compose run --rm etl     # carga de datos
```

Servicios disponibles:

| Servicio | Dirección |
|---|---|
| Aplicación web | http://localhost:3000 |
| API y documentación interactiva | http://localhost:8000/docs |
| Base de datos | `localhost`, puerto `DB_PORT` del `.env` (5433 por defecto) |

Los modelos no se ejecutan con `docker compose up`; se ejecutan después del ETL:

```bash
docker compose run --rm ml riesgo_prorroga
docker compose run --rm -e COMMIT_GIT=$(git rev-parse HEAD) ml atipicos
```

Mientras los modelos no se hayan ejecutado, la aplicación muestra el riesgo como "Sin calcular" y omite la
información de contratos atípicos. Una nueva ejecución del ETL no elimina los resultados de los modelos.

Para repetir una sola etapa del ETL: `docker compose run --rm etl --etapa calidad` (también admite `cargar` y
`transformar`).

## Entorno de desarrollo

En este modo solo la base de datos se ejecuta en Docker. Requisitos: Python 3.12 y Node.js 20.

```bash
docker compose up -d db

pip install -r etl/requirements.txt
python etl/run_etl.py

pip install -r ml/requirements.txt
python ml/run_ml.py riesgo_prorroga
python ml/run_ml.py atipicos

pip install -r backend/requirements.txt
cd backend && uvicorn app.main:app --reload

cd frontend && npm install && npm run dev     # http://localhost:5173
```

Todos los componentes leen la configuración de conexión del archivo `.env` de la raíz. En desarrollo, Vite
redirige las peticiones a `/api` hacia el backend.

## Proceso ETL

`etl/run_etl.py` ejecuta tres etapas: carga los CSV y el GeoJSON en tablas `stg_*` (como texto), ejecuta los
scripts SQL en orden y genera un reporte de calidad.

| Script | Función |
|---|---|
| `01_limpieza.sql` | Convierte las tablas `stg_*` en tablas `clean_*` con tipos definidos. Resultado: 124 obras y 913 contratos (se excluyen los de prestación de servicios) |
| `02_cruce.sql` | Asocia cada obra con su contrato de SECOP por número de contrato y completa los campos faltantes del visor |
| `03_localidad.sql` | Asigna la localidad de cada obra a partir de sus coordenadas |
| `04_vistas.sql` | Vistas para el mapa y para los indicadores por localidad |
| `05_indicadores.sql` | Estado de seguimiento de cada obra e indicadores generales. Una obra en ejecución se considera retrasada si su avance está 10 puntos o más por debajo de lo programado |
| `06_ml.sql` | Vistas de entrada y tablas de resultados de los modelos |
| `99_calidad.sql` | Reporte de calidad: conteos, cruces no resueltos y datos faltantes |

El proceso es idempotente: elimina y recrea sus propias tablas, pero no modifica las tablas `ml_*`.

## Despliegue

En producción todos los servicios se ejecutan con Docker en un servidor Ubuntu 24.04 (por ejemplo, una
instancia `t3.small` de AWS). Caddy actúa como único punto de entrada y gestiona el certificado HTTPS; la base
de datos y el backend no están expuestos a internet.

```
Internet ─HTTPS→ Caddy (80/443) → frontend (nginx, /api) → backend (FastAPI) → db (PostGIS)
```

| Archivo | Función |
|---|---|
| `docker-compose.prod.yml` | Cierra los puertos de los servicios internos y agrega Caddy |
| `deploy/Caddyfile` | HTTPS para el dominio definido en `DOMINIO`; redirige `www.` al dominio principal |
| `deploy/setup-servidor.sh` | Preparación del servidor: Docker, swap, llaves SSH, clonación del repositorio y copias de seguridad |
| `deploy/backup.sh` | Copia de seguridad diaria con `pg_dump`; conserva las últimas 7 |
| `deploy/actualizar-modelos.sh` | Ejecuta el ETL y los modelos que requieran actualización |
| `.github/workflows/deploy.yml` | Integración continua en cada push o pull request y despliegue de los push a `main` |

### Instalación inicial

```bash
bash setup-servidor.sh                   # una sola vez; al finalizar muestra las llaves para GitHub
cd /opt/bogota-vial && nano .env         # ver .env.example: contraseña, DOMINIO y MAPBOX_API_KEY
# desde el equipo local: scp -r data ubuntu@IP:/opt/bogota-vial/
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
bash deploy/actualizar-modelos.sh        # ETL y modelos
```

Para habilitar el despliegue automático se deben crear, en GitHub (Settings, Secrets and variables, Actions),
los secrets `VPS_HOST`, `VPS_USER` y `VPS_SSH_KEY` y la variable `DESPLIEGUE_ACTIVO=true`.

### Integración y despliegue continuo

El workflow *Verificar y desplegar* consta de dos trabajos.

**Verificación** (push y pull requests): compila el frontend, revisa la sintaxis del código Python y de los
scripts de `deploy/`, y valida el archivo de Compose de producción.

**Despliegue** (solo push a `main`), mediante SSH:

1. Actualiza el código, reconstruye los contenedores y espera a que la API responda. Si no responde, el
   despliegue se marca como fallido.
2. Ejecuta `deploy/actualizar-modelos.sh` con el commit correspondiente. Cada modelo determina si debe
   ejecutarse: el de riesgo de atraso solo se entrena si no existe uno en la base, y el de contratos atípicos
   se ejecuta una vez por commit. Si alguno lo requiere, se ejecuta el ETL una vez y luego los modelos
   pendientes. Volver a lanzar el workflow sobre el mismo commit no repite trabajo.
3. Si este paso falla, el sitio continúa en línea con los resultados anteriores y el workflow finaliza con una
   advertencia.

Para reentrenar el modelo de riesgo de atraso (por ejemplo, tras cargar datos nuevos): Actions, *Verificar y
desplegar*, **Run workflow**, con la opción *Volver a entrenar los modelos que se conservan entre despliegues*
activada. En el servidor, el equivalente es `bash deploy/actualizar-modelos.sh --recalcular`.

## API

| Ruta | Respuesta |
|---|---|
| `GET /api/health` | Estado de la API y de la conexión a la base de datos |
| `GET /api/obras` | Obras, con filtros `localidad` y `estado` |
| `GET /api/obras/geojson` | Obras en formato GeoJSON |
| `GET /api/obras/mapa` | Obras con estado de seguimiento, riesgo de atraso e indicador de contrato atípico |
| `GET /api/obras/indicadores` | Indicadores generales (`?localidad=08`) |
| `GET /api/obras/estados` | Estados de contrato y número de obras en cada uno |
| `GET /api/obras/{objectid}` | Detalle de una obra |
| `GET /api/obras/{objectid}/riesgo` | Riesgo de atraso de una obra y sus tres factores principales |
| `GET /api/localidades` | Indicadores por localidad |
| `GET /api/localidades/geojson` | Polígonos de las localidades con sus indicadores |
| `GET /api/dashboard` | Indicadores y gráficos del dashboard (`localidad`, `tipo`, `periodo`) |
| `GET /api/modelo/metricas` | Métricas del modelo de riesgo activo |
| `GET /api/modelo/analisis` | Desempeño del modelo de riesgo y gráficos de factores |
| `GET /api/atipicos/ejecucion` | Última ejecución del modelo de contratos atípicos |
| `GET /api/atipicos/dispersion` | Valor frente a plazo pactado de los 913 contratos |
| `GET /api/atipicos/analisis` | Motivos de los contratos atípicos y proporción por tipo de contrato |
| `GET /api/calidad` | Reporte de calidad del ETL |
| `GET /api/actualizacion` | Fecha de la última actualización de cada fuente y de los modelos |
| `GET /api/chat/estado` | Disponibilidad del asistente |
| `POST /api/chat` | Consulta al asistente: `{"mensajes": [{"role": "user", "content": "..."}]}` |

La documentación interactiva completa se encuentra en `/docs`.

## Asistente de consulta

El asistente, disponible en todas las vistas, responde preguntas como "¿cuál es la obra más atrasada?" o
"¿qué obras de Kennedy tienen riesgo alto?". El control flotante puede desplazarse por la pantalla; su
posición se conserva y con doble clic vuelve a la esquina.

- **Funcionamiento.** Un modelo de lenguaje selecciona entre consultas predefinidas
  (`backend/app/chat/herramientas.py`): rankings de obras y localidades, búsqueda, detalle de una obra,
  conteos por estado y por riesgo, y contratos atípicos. El modelo no genera SQL y cada consulta devuelve como
  máximo 10 filas.
- **Proveedor.** Compatible con cualquier API con el formato de OpenAI. La configuración por defecto usa Groq
  con el modelo `qwen/qwen3.8-27b`. La clave se obtiene en [console.groq.com](https://console.groq.com) y se
  define como `LLM_API_KEY` en el `.env`. Para otro proveedor se modifican `LLM_BASE_URL` y `LLM_MODEL`.
- **Sin clave configurada**, el asistente aparece como no disponible y el resto de la aplicación funciona con
  normalidad.
- **Límites.** 10 preguntas por minuto por visitante. Si el proveedor agota su cuota, el asistente solicita
  intentarlo más tarde.

## Aviso sobre los datos

La información proviene de fuentes públicas del IDU y de SECOP II. Las estimaciones de riesgo y la
identificación de contratos atípicos son resultados estadísticos y no constituyen información oficial de las
entidades.
