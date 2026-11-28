import { useEffect, useState } from "react";
import Icon from "../components/Icon.jsx";
import KpiRow from "../components/KpiRow.jsx";
import PlotlyChart from "../components/PlotlyChart.jsx";
import { Insight, Select } from "../components/ui.jsx";
import { fecha } from "../data/obras.js";
import { api } from "../services/api.js";
import { numero, pct } from "../utils/formato.js";

// Los gráficos se arman en Python (backend/app/routers/dashboard.py y atipicos.py, con Plotly)
// a partir de los datos reales; aquí solo se dibujan.
//
// La vista se divide en dos pestañas para no mezclar lo observado con lo estimado:
//   * Hechos: datos observados (visor del IDU y SECOP II), con filtros.
//   * Estimaciones: resultados de los modelos de machine learning (ml/), sin filtros.

const FILTROS_INICIALES = { localidad: "", tipo: "", periodo: "" };
// Paleta de la sección de ML (mismos valores que COLOR_RIESGO en backend/app/routers/dashboard.py).
// Alto, Medio y Bajo se distinguen por luminosidad (vino oscuro -> rosado); Prorrogada, que es
// un hecho, usa el coral.
const COLOR_ML = {
  Alto: "#5A1634",
  Medio: "#A32A55",
  Bajo: "#EDB0C2",
  Prorrogada: "#FF7A59",
};
// Mismo orden que el apilado del gráfico: Prorrogada junto a Alto (el coral y el rosado
// se confunden si quedan vecinos)
const NIVELES_RIESGO_GRAFICO = ["Prorrogada", "Alto", "Medio", "Bajo"];
const ETIQUETA_RIESGO = {
  Alto: "Riesgo alto",
  Medio: "Riesgo medio",
  Bajo: "Riesgo bajo",
  Prorrogada: "Ya prorrogada (hecho, no estimación)",
};
const CHIPS_RIESGO = [
  ["Alto", "Alto"],
  ["Medio", "Medio"],
  ["Bajo", "Bajo"],
  ["Prorrogada", "Prorrogadas"],
];

// La pestaña elegida se recuerda en el navegador (si hay almacenamiento disponible)
const CLAVE_VISTA = "bogota-vial:dashboard-vista";
function leerVista() {
  try {
    return localStorage.getItem(CLAVE_VISTA) === "estimaciones" ? "estimaciones" : "hechos";
  } catch {
    return "hechos";
  }
}

/** "2026-11-16T01:55:51..." -> "16 de noviembre de 2026" */
const fechaLarga = (iso) =>
  iso ? new Date(iso).toLocaleDateString("es-CO", { day: "numeric", month: "long", year: "numeric" }) : "sin dato";

/* =====================================================================
   Selector de vista: Hechos | Estimaciones
   ===================================================================== */
function SelectorVista({ vista, onCambiar }) {
  const opciones = [
    {
      valor: "hechos",
      eyebrow: "Hechos",
      titulo: "Datos observados",
      sub: "Lo que reportan SECOP II y el visor de obras del IDU",
    },
    {
      valor: "estimaciones",
      eyebrow: "Estimaciones",
      titulo: "Modelos de Machine Learning",
      sub: "Lo que el modelo calcula: riesgo de atraso y contratos atípicos",
    },
  ];
  return (
    <div className="dash-vistas" role="tablist" aria-label="Tipo de información">
      {opciones.map((o) => (
        <button
          key={o.valor}
          type="button"
          role="tab"
          aria-selected={vista === o.valor}
          className={`dash-vista dash-vista-${o.valor} ${vista === o.valor ? "is-active" : ""}`}
          onClick={() => onCambiar(o.valor)}
        >
          <span className="dash-vista-eyebrow">{o.eyebrow}</span>
          <strong>{o.titulo}</strong>
          <span className="dash-vista-sub">{o.sub}</span>
        </button>
      ))}
    </div>
  );
}

/* =====================================================================
   Vista "Hechos": datos observados, agrupados por tipo de análisis
   ===================================================================== */

// Tipos de análisis: qué mira cada bloque (se explica en letra pequeña bajo el título)
const ANALISIS = {
  univariado: {
    etiqueta: "Univariado",
    titulo: "Una variable a la vez",
    nota: "Describe una sola variable: cómo se reparten las obras entre categorías o valores, sin compararla con otra.",
  },
  bivariado: {
    etiqueta: "Bivariado",
    titulo: "Dos variables cruzadas",
    nota: "Cruza dos variables para ver si se relacionan: lo programado frente a lo ejecutado, lo pagado frente a lo construido o el atraso según la etapa o el tipo de contrato.",
  },
  multivariado: {
    etiqueta: "Multivariado",
    titulo: "Varias variables a la vez",
    nota: "Combina tres o más variables en un mismo gráfico para encontrar patrones que no se ven al mirarlas por separado.",
  },
};

/** Encabezado de un bloque de análisis, con su aclaración en letra pequeña. */
function GrupoAnalisis({ tipo, children }) {
  const a = ANALISIS[tipo];
  return (
    <section className={`analisis analisis-${tipo}`} aria-labelledby={`analisis-${tipo}`}>
      <header className="analisis-head">
        <span className="analisis-tag">{a.etiqueta}</span>
        <h2 id={`analisis-${tipo}`}>{a.titulo}</h2>
        <p className="analisis-nota">{a.nota}</p>
      </header>
      {children}
    </section>
  );
}

/** Tarjeta de gráfico estándar: título, subtítulo, tipo de gráfico, leyenda opcional, gráfico e insight. */
function TarjetaGrafico({ titulo, sub, tipoGrafico, bloque, leyenda, nota, icono = "flag", className = "" }) {
  return (
    <section className={`card chart-card ${className}`}>
      <div className="chart-card-head">
        <div>
          <h2>{titulo}</h2>
          <p className="chart-sub">{sub}</p>
        </div>
        {tipoGrafico && <span className="pill">{tipoGrafico}</span>}
      </div>
      {leyenda && bloque?.figura && <div className="chart-legend chart-legend-wrap">{leyenda}</div>}
      {bloque && <PlotlyChart figura={bloque.figura} vacio={bloque.insight} />}
      {nota && bloque?.figura && <p className="muted xsmall chart-nota">{nota}</p>}
      {bloque?.figura && <Insight icon={icono}>{bloque.insight}</Insight>}
    </section>
  );
}

const Punto = ({ color, forma = "circulo" }) => (
  <span className={`legend-punto legend-punto-${forma}`} style={{ background: color }} />
);

function VistaHechos({ datos, filtros, setFiltros, error }) {
  const set = (k) => (v) => setFiltros((f) => ({ ...f, [k]: v }));
  const nFiltros = Object.values(filtros).filter(Boolean).length;
  const opciones = datos?.opciones ?? { localidades: [], tipos: [], periodos: [{ value: "", label: "Todos los años" }] };
  const r = datos?.resumen;
  const total = datos?.total_general;

  return (
    <>
      <div className="dash-filters">
        <Icon name="sliders" size={20} className="accent" />
        <Select
          inlineLabel="Localidad"
          value={filtros.localidad}
          onChange={set("localidad")}
          aria-label="Localidad"
          options={[{ value: "", label: "Todas las localidades" }, ...opciones.localidades]}
        />
        <Select
          inlineLabel="Tipo de contrato"
          value={filtros.tipo}
          onChange={set("tipo")}
          aria-label="Tipo de contrato"
          options={[{ value: "", label: "Todos los tipos" }, ...opciones.tipos]}
        />
        <Select
          inlineLabel="Período"
          value={filtros.periodo}
          onChange={set("periodo")}
          aria-label="Período (año de inicio del contrato)"
          options={opciones.periodos}
        />
        <span className="dash-filters-meta">
          {r ? `${r.total} de ${total} obras` : "Cargando…"} ·{" "}
          {nFiltros === 0 ? (
            "Sin filtros aplicados"
          ) : (
            <button type="button" className="link-btn" onClick={() => setFiltros(FILTROS_INICIALES)}>
              Quitar {nFiltros === 1 ? "filtro" : `${nFiltros} filtros`}
            </button>
          )}
        </span>
      </div>

      {error && (
        <span className="api-error">
          <Icon name="info" size={15} /> No se pudieron cargar los datos ({error})
        </span>
      )}

      <KpiRow stats={r ?? {}} layout="stacked" />

      {/* ------------------------------ Univariado ------------------------------ */}
      <GrupoAnalisis tipo="univariado">
        <div className="dash-row dash-row-2">
          <section className="card chart-card">
            <div className="chart-card-head">
              <div>
                <h2>¿En qué estado están las obras?</h2>
                <p className="chart-sub">
                  Distribución de {r ? `las ${r.total} obras` : "las obras"} según su estado de seguimiento
                </p>
              </div>
              <span className="pill">Dona</span>
            </div>
            {datos && !datos.estados.figura && <p className="chart-vacio">{datos.estados.insight}</p>}
            {datos?.estados.figura && (
              <div className="dona-wrap">
                <PlotlyChart figura={datos.estados.figura} className="dona-plotly" />
                <table className="dona-legend">
                  <tbody>
                    {datos.estados.leyenda.map((e) => (
                      <tr key={e.estado}>
                        <td>
                          <span className="legend-square" style={{ background: e.color }} />
                          {e.etiqueta}
                        </td>
                        <td className="num strong">{e.n}</td>
                        <td className="num muted">{pct(e.pct, 1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {datos?.estados.figura && <Insight>{datos.estados.insight}</Insight>}
          </section>

          <TarjetaGrafico
            titulo="¿Qué intervenciones predominan?"
            sub="Número de obras por etapa de la intervención"
            tipoGrafico="Barras"
            bloque={datos?.etapas}
            icono="trendUp"
          />
        </div>
      </GrupoAnalisis>

      {/* ------------------------------ Bivariado ------------------------------ */}
      <GrupoAnalisis tipo="bivariado">
        <div className="dash-row dash-row-1">
          <section className="card chart-card">
            <div className="chart-card-head">
              <div>
                <h2>¿El avance sigue lo previsto?</h2>
                <p className="chart-sub">Avance físico promedio programado vs. ejecutado, según el año de inicio del contrato</p>
              </div>
              {datos?.avance_anio.rango && <span className="pill">{datos.avance_anio.rango}</span>}
            </div>
            <div className="chart-legend">
              <span className="legend-line legend-line-prog" /> Programado
              <span className="legend-line legend-line-eje" /> Ejecutado
              <span className="chart-legend-right">El tamaño del punto indica cuántas obras empezaron ese año</span>
            </div>
            {datos && <PlotlyChart figura={datos.avance_anio.figura} vacio={datos.avance_anio.insight} llenar />}
            {datos?.avance_anio.figura && <Insight>{datos.avance_anio.insight}</Insight>}
          </section>

          <section className="card chart-card">
            <div className="chart-card-head">
              <div>
                <h2>El avance no es igual en toda la ciudad</h2>
                <p className="chart-sub">
                  Avance físico promedio por localidad · {datos?.avance_localidad.n_localidades ?? "—"} localidades
                </p>
              </div>
              <span className="pill">Promedio general: {r?.avance != null ? pct(r.avance) : "—"}</span>
            </div>
            {datos && <PlotlyChart figura={datos.avance_localidad.figura} vacio={datos.avance_localidad.insight} />}
            {datos?.avance_localidad.figura && <Insight icon="trendUp">{datos.avance_localidad.insight}</Insight>}
          </section>
        </div>

        <div className="dash-row dash-row-2">
          <TarjetaGrafico
            titulo="¿Qué obras están atrasadas?"
            sub="Avance programado contra ejecutado de cada obra. Las que caen en la franja roja van 10 pp o más por debajo de la diagonal."
            tipoGrafico="Dispersión"
            bloque={datos?.atraso_dispersion}
          />
          <TarjetaGrafico
            titulo="¿Qué localidades concentran más obras con problemas?"
            sub="Obras retrasadas y suspendidas en cada localidad"
            tipoGrafico="Barras apiladas"
            bloque={datos?.problemas_localidad}
          />
        </div>

        <div className="dash-row dash-row-2">
          <TarjetaGrafico
            titulo="¿Cuánto atraso hay por etapa?"
            sub="Distribución del atraso (programado − ejecutado) en cada etapa: la caja va del primer al tercer cuartil, la raya es la mediana y cada punto es una obra."
            tipoGrafico="Caja"
            bloque={datos?.atraso_etapa}
          />
          <TarjetaGrafico
            titulo="¿Qué tipo de contrato se atrasa más?"
            sub="Cómo se reparte el atraso en cada tipo de contrato. Cuanto más a la derecha está la curva, más atraso tiene ese tipo. Las rayas de abajo son las obras."
            tipoGrafico="Densidad"
            bloque={datos?.atraso_tipo}
            nota={
              datos?.atraso_tipo.n_fuera
                ? `Las líneas punteadas marcan la mediana de cada tipo. ${numero(datos.atraso_tipo.n_fuera)} ${
                    datos.atraso_tipo.n_fuera === 1 ? "obra queda fuera" : "obras quedan fuera"
                  } por pertenecer a tipos con menos de ${datos.atraso_tipo.min_obras} obras.`
                : "Las líneas punteadas marcan la mediana de cada tipo."
            }
          />
        </div>

        <TarjetaGrafico
          titulo="¿Se paga al ritmo de la obra?"
          sub={`Avance físico contra porcentaje del contrato pagado. Se muestran los contratos donde lo pagado más supera a lo construido${
            datos?.pagado_avance.n_contratos ? `, de ${numero(datos.pagado_avance.n_contratos)} con datos` : ""
          }.`}
          tipoGrafico="Mancuernas"
          bloque={datos?.pagado_avance}
          leyenda={
            <>
              <span className="legend-item">
                <Punto color="#b9a26a" /> Avance físico
              </span>
              <span className="legend-item">
                <Punto color="#9a3b33" /> % del contrato pagado
              </span>
              <span className="legend-item">
                <span className="legend-barra" /> Se ha pagado 10 pp o más por encima de lo construido
              </span>
            </>
          }
          nota="Varias obras pueden compartir un contrato: lo pagado y el valor se cuentan una sola vez por contrato."
        />
      </GrupoAnalisis>

      {/* ------------------------------ Multivariado ------------------------------ */}
      <GrupoAnalisis tipo="multivariado">
        <TarjetaGrafico
          titulo="¿Qué localidades combinan poco avance, mucho atraso y mucho dinero?"
          sub="Cuatro variables por localidad: avance (horizontal), atraso (vertical), valor contratado (tamaño de la burbuja) y porcentaje de obras con problemas (color)."
          tipoGrafico="Burbujas"
          bloque={datos?.burbujas_localidad}
          nota="Las líneas punteadas marcan el promedio de las localidades: arriba a la izquierda quedan las que van peor en avance y en atraso."
        />
        <TarjetaGrafico
          titulo="¿Cómo se comporta cada localidad en conjunto?"
          sub={`Perfil de ${
            datos?.perfil_localidad.n_localidades ?? "las"
          } localidades en 6 indicadores. El color indica la posición relativa de cada localidad dentro de su columna; el texto, el valor real.`}
          tipoGrafico="Mapa de calor"
          bloque={datos?.perfil_localidad}
          nota="Más oscuro = más alto dentro de la columna. En avance y % pagado, más alto es mejor; en atraso, predios pendientes y obras con problemas, más alto es más preocupante."
        />
      </GrupoAnalisis>

      <p className="dash-fuentes">
        Fuentes: visor de obras del IDU y SECOP II (datos abiertos).
        {datos?.actualizado && ` Corte de datos: ${fecha(datos.actualizado)}.`}
      </p>
    </>
  );
}

/* =====================================================================
   Vista "Estimaciones": modelos de machine learning
   ===================================================================== */

/** Aviso compacto: todo lo de esta vista es estimado. Una fila horizontal por modelo,
 *  para ver de un vistazo en qué se diferencian (tipo de aprendizaje, técnica, datos y calidad). */
function AvisoEstimaciones({ metricas, atipicos }) {
  const SIN = "Sin calcular";
  const r = metricas?.entrenado ? metricas : null;
  const elegido = r?.modelos?.find((m) => m.seleccionado);
  const nComparados = (r?.modelos ?? []).filter((m) => m.modelo !== "linea_base").length;
  const a = atipicos?.ejecucion;
  const fechaCorta = (iso) =>
    iso ? new Date(iso).toLocaleDateString("es-CO", { day: "numeric", month: "short", year: "numeric" }) : SIN;

  const modelos = [
    {
      nombre: "Riesgo de atraso",
      pregunta: "¿Se prorrogará el contrato?",
      aprendizaje: "Supervisado",
      ayudaAprendizaje: "Aprende de contratos que ya terminaron y de los que se sabe si tuvieron prórroga.",
      tecnica: r ? `${r.modelo_nombre} calibrado` : SIN,
      ayudaTecnica: r ? `Elegido entre ${nComparados} modelos comparados contra una línea base.` : null,
      datos: r ? `${numero(r.n_entrenamiento)} contratos terminados` : SIN,
      calidad: elegido ? `AUC-ROC ${numero(elegido.cv_roc_auc, 2)} · PR-AUC ${numero(elegido.cv_pr_auc, 2)}` : SIN,
      ayudaCalidad: elegido
        ? `En validación cruzada. La línea base obtiene PR-AUC ${numero(r.linea_base_pr_auc, 2)}.`
        : null,
      fecha: r ? fechaCorta(r.entrenado_en) : SIN,
    },
    {
      nombre: "Contratos atípicos",
      pregunta: "¿Qué contratos se salen de lo común?",
      aprendizaje: "No supervisado",
      ayudaAprendizaje: "No hay una respuesta correcta de la cual aprender: compara cada contrato con los demás.",
      tecnica: a ? "Isolation Forest" : SIN,
      ayudaTecnica: a ? "Más una comparación con los contratos de su tipo y modalidad para explicar el motivo." : null,
      datos: a ? `${numero(a.n_contratos)} contratos, sin etiquetas` : SIN,
      calidad: a?.estabilidad != null ? `Estabilidad ${pct(a.estabilidad * 100)}` : SIN,
      ayudaCalidad: a
        ? "Porcentaje de atípicos que se repite con otras semillas. Sin etiquetas no se puede medir un acierto."
        : null,
      fecha: a ? fechaCorta(a.ejecutado_en) : SIN,
    },
  ];
  const columnas = [
    ["aprendizaje", "Aprendizaje", "ayudaAprendizaje"],
    ["tecnica", "Técnica", "ayudaTecnica"],
    ["datos", "Datos", null],
    ["calidad", "Calidad", "ayudaCalidad"],
    ["fecha", "Calculado", null],
  ];

  return (
    <section className="estim-aviso">
      <p className="estim-aviso-head">
        <Icon name="info" size={16} />
        <span>
          <strong>Estimaciones de modelos, no datos oficiales.</strong> Se calculan con aprendizaje automático a partir
          de contratos del IDU en SECOP II y sirven para priorizar la revisión, no para dar un veredicto.
        </span>
      </p>
      <div className="estim-modelos" role="table" aria-label="Modelos de esta sección">
        {modelos.map((m) => (
          <div key={m.nombre} className="estim-modelo" role="row">
            <div className="estim-modelo-nombre" role="rowheader">
              <strong>{m.nombre}</strong>
              <span>{m.pregunta}</span>
            </div>
            {columnas.map(([k, etiqueta, ayuda]) => (
              <div key={k} className="estim-celda" role="cell" title={ayuda ? m[ayuda] ?? undefined : undefined}>
                <span className="estim-celda-etiqueta">{etiqueta}</span>
                <span className={`estim-celda-valor ${k === "aprendizaje" ? "estim-tipo" : ""}`}>{m[k]}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
      {r && r.supera_linea_base === false && (
        <p className="riesgo-aviso">El modelo de riesgo no supera claramente a la línea base: tómelo con cautela.</p>
      )}
    </section>
  );
}

/** Gráfico de riesgo por localidad, con las 10 primeras y "Ver todas". */
function RiesgoPorLocalidad({ riesgo }) {
  const [todas, setTodas] = useState(false);
  const figura = todas ? riesgo?.figura_todas : riesgo?.figura;
  return (
    <section className="card chart-card">
      <div className="chart-card-head">
        <div>
          <h2>¿Dónde está el riesgo de atraso?</h2>
          <p className="chart-sub">
            Obras por nivel de riesgo de prórroga en cada localidad (sin finalizadas, caducadas ni obras sin contrato en
            SECOP)
          </p>
        </div>
        <span className="pill pill-estimacion">Estimación</span>
      </div>
      {figura && (
        <div className="chart-legend chart-legend-wrap">
          {NIVELES_RIESGO_GRAFICO.map((n) => (
            <span key={n} className="legend-item">
              <span className="legend-square" style={{ background: COLOR_ML[n] }} />
              {ETIQUETA_RIESGO[n]}
            </span>
          ))}
        </div>
      )}
      {riesgo && <PlotlyChart figura={figura} vacio={riesgo.insight} />}
      {riesgo?.figura && riesgo.n_localidades > riesgo.n_visibles && (
        <p className="muted xsmall">
          {todas
            ? `Se muestran las ${riesgo.n_localidades} localidades. `
            : `Se muestran ${riesgo.n_visibles} de ${riesgo.n_localidades} localidades. `}
          <button type="button" className="link-btn link-estim xsmall" onClick={() => setTodas(!todas)}>
            {todas ? "Ver solo las primeras" : "Ver todas"}
          </button>
        </p>
      )}
      {riesgo?.figura && <Insight>{riesgo.insight}</Insight>}
    </section>
  );
}

/** Tarjeta oscura: obras con riesgo alto y conteo por nivel. */
function TarjetaRiesgoAlto({ riesgo }) {
  const entrenado = riesgo?.modelo.entrenado;
  return (
    <section className="card riesgo-kpi-oscuro">
      <div className="riesgo-kpi-oscuro-head">
        <span>Obras con riesgo alto</span>
        <span className="pill pill-estimacion-oscuro">Estimación</span>
      </div>
      <span className="riesgo-kpi-oscuro-valor">{!riesgo ? "—" : entrenado ? riesgo.n_alto : "Sin calcular"}</span>
      <span className="riesgo-kpi-oscuro-sub">
        {entrenado
          ? `de ${numero(riesgo.n_evaluadas)} obras evaluadas por el modelo`
          : "El modelo de riesgo aún no se ha entrenado"}
      </span>
      {entrenado && (
        <div className="riesgo-chips">
          {CHIPS_RIESGO.map(([nivel, etiqueta]) => (
            <span key={nivel} className={`riesgo-chip riesgo-chip-${nivel.toLowerCase()}`}>
              {etiqueta} {riesgo.por_nivel[nivel] ?? 0}
            </span>
          ))}
        </div>
      )}
    </section>
  );
}

/** Las 5 obras con mayor probabilidad estimada de prórroga. */
function ObrasMayorRiesgo({ riesgo }) {
  const obras = riesgo?.top_obras ?? [];
  return (
    <section className="card top-riesgo">
      <div className="chart-card-head">
        <div>
          <h3>Las 5 obras con mayor riesgo</h3>
          <p className="chart-sub">Probabilidad estimada de prórroga</p>
        </div>
        <span className="pill pill-estimacion">Estimación</span>
      </div>
      {obras.length === 0 ? (
        <p className="muted small">
          {riesgo?.modelo.entrenado ? "No hay obras con riesgo estimado." : "Sin calcular: el modelo aún no se ha entrenado."}
        </p>
      ) : (
        <ol className="top-obras">
          {obras.map((o, i) => (
            <li key={o.id} className="top-obra">
              <div className="top-obra-texto">
                <strong title={o.nombre}>
                  {i + 1}. {o.nombre}
                </strong>
                <span className="muted xsmall">
                  {o.localidad} · Riesgo {o.nivel.toLowerCase()}
                </span>
                <div className="top-obra-barra">
                  <div className="progress" style={{ height: 6 }}>
                    <div
                      className="progress-fill"
                      style={{ width: `${o.probabilidad * 100}%`, background: COLOR_ML[o.nivel] }}
                    />
                  </div>
                  <strong>{pct(o.probabilidad * 100)}</strong>
                </div>
              </div>
              {o.secop_url ? (
                <a className="btn-secop" href={o.secop_url} target="_blank" rel="noreferrer" title="Ver contrato en SECOP II">
                  SECOP <Icon name="arrowUpRight" size={13} strokeWidth={2.2} />
                </a>
              ) : (
                <span className="btn-secop is-disabled" title="Sin enlace a SECOP">
                  SECOP
                </span>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** Dispersión valor vs. plazo de los contratos, con los atípicos resaltados (modelo ml/atipicos). */
function ContratosAtipicos({ atipicos }) {
  const { ejecucion, dispersion } = atipicos ?? {};
  return (
    <section className="card chart-card">
      <div className="chart-card-head">
        <div>
          <h2>¿Qué contratos se salen de lo común?</h2>
          <p className="chart-sub">
            {ejecucion
              ? `Valor contra plazo pactado de los ${numero(ejecucion.n_contratos)} contratos del IDU en SECOP II, en escala logarítmica. Los rombos tienen obra en el mapa.`
              : "Valor contra plazo pactado de los contratos del IDU en SECOP II."}
          </p>
        </div>
        <span className="pill pill-estimacion">Estimación</span>
      </div>
      {!ejecucion && <p className="chart-vacio">Sin calcular: el modelo de contratos atípicos aún no se ha ejecutado.</p>}
      {ejecucion && !dispersion && <p className="chart-vacio">Cargando…</p>}
      {dispersion && (
        <PlotlyChart figura={dispersion.figura} vacio="No hay contratos con valor y plazo pactado para dibujar." />
      )}
      {ejecucion && (
        <p className="muted xsmall">
          {dispersion?.n_sin_dibujar > 0 &&
            `${numero(dispersion.n_sin_dibujar)} contratos sin plazo pactado o sin valor en SECOP no aparecen en el gráfico. `}
          Un atípico es un contrato cuyo valor, plazo, valor por día o días adicionados se sale de lo habitual frente a
          los demás contratos de su tipo y modalidad. No significa que haya una irregularidad.
        </p>
      )}
      {dispersion?.insight && <Insight icon="info">{dispersion.insight}</Insight>}
    </section>
  );
}

/** "¿Cómo se calcula el riesgo?" en tres pasos. */
function ComoSeCalcula({ metricas }) {
  const u = metricas?.umbrales ?? { medio: 0.3, alto: 0.6 };
  const pasos = [
    {
      titulo: "Aprende del historial",
      texto: `Estudia ${
        metricas?.n_entrenamiento ? numero(metricas.n_entrenamiento) : "los"
      } contratos del IDU que ya terminaron y cuáles tuvieron prórroga.`,
    },
    {
      titulo: "Mira las características de cada contrato",
      texto:
        "Solo lo que se sabe al firmar: valor, plazo pactado, tipo de contrato, modalidad, categoría, fecha de firma e historial del contratista.",
    },
    {
      titulo: "Entrega una probabilidad",
      texto: `Riesgo bajo: menos de ${pct(u.medio * 100)}. Medio: entre ${pct(u.medio * 100)} y ${pct(
        u.alto * 100
      )}. Alto: ${pct(u.alto * 100)} o más. Las obras ya prorrogadas se muestran aparte.`,
    },
  ];
  return (
    <section className="card como-calcula">
      <div className="chart-card-head">
        <div>
          <h3>¿Cómo se calcula el riesgo?</h3>
          <p className="chart-sub">En tres pasos</p>
        </div>
        <span className="pill">Método</span>
      </div>
      <ol className="pasos">
        {pasos.map((p, i) => (
          <li key={p.titulo}>
            <span className="paso-num">{i + 1}</span>
            <div>
              <strong>{p.titulo}</strong>
              <p>{p.texto}</p>
            </div>
          </li>
        ))}
      </ol>
      <p className="muted xsmall">
        Es una guía para priorizar, no un veredicto sobre ninguna obra o contratista. Prorrogada es un hecho registrado
        en SECOP; Alto, Medio y Bajo son estimaciones, no datos oficiales del IDU.
      </p>
    </section>
  );
}

function VistaEstimaciones({ riesgo, metricas, atipicos, error }) {
  return (
    <div className="vista-estim">
      <AvisoEstimaciones metricas={metricas} atipicos={atipicos} />

      {error && (
        <span className="api-error">
          <Icon name="info" size={15} /> No se pudieron cargar los datos ({error})
        </span>
      )}

      <div className="dash-row dash-row-riesgo">
        <RiesgoPorLocalidad riesgo={riesgo} />
        <div className="riesgo-side">
          <TarjetaRiesgoAlto riesgo={riesgo} />
          <ObrasMayorRiesgo riesgo={riesgo} />
        </div>
      </div>

      <div className="dash-row dash-row-riesgo">
        <ContratosAtipicos atipicos={atipicos} />
        <ComoSeCalcula metricas={metricas} />
      </div>
    </div>
  );
}

/* =====================================================================
   Página
   ===================================================================== */
export default function DashboardPage() {
  const [vista, setVista] = useState(leerVista);
  const [filtros, setFiltros] = useState(FILTROS_INICIALES);
  const [datos, setDatos] = useState(null); // vista Hechos (con filtros)
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState(null);
  const [riesgo, setRiesgo] = useState(null); // vista Estimaciones (todas las obras, sin filtros)
  const [errorRiesgo, setErrorRiesgo] = useState(null);
  const [metricas, setMetricas] = useState(null);
  const [atipicos, setAtipicos] = useState(null); // { ejecucion, dispersion } o null si no hay ejecución

  const cambiarVista = (v) => {
    setVista(v);
    try {
      localStorage.setItem(CLAVE_VISTA, v);
    } catch {
      /* sin almacenamiento: la pestaña solo se recuerda mientras la página está abierta */
    }
  };

  // Datos de los modelos: se cargan una sola vez y no dependen de los filtros
  useEffect(() => {
    api
      .dashboard({})
      .then((d) => setRiesgo(d.riesgo_localidad))
      .catch((e) => setErrorRiesgo(e.message));
    api
      .modeloMetricas()
      .then(setMetricas)
      .catch(() => setMetricas(null));
    api
      .atipicosEjecucion()
      .then((ejecucion) => {
        if (!ejecucion?.ejecutado) return;
        setAtipicos({ ejecucion, dispersion: null });
        return api.atipicosDispersion().then((d) => d?.ejecutado && setAtipicos({ ejecucion, dispersion: d }));
      })
      .catch(() => {
        /* sin datos de atípicos: la tarjeta muestra "Sin calcular" */
      });
  }, []);

  // Datos observados: dependen de los filtros
  useEffect(() => {
    let vigente = true;
    setCargando(true);
    api
      .dashboard(filtros)
      .then((d) => {
        if (!vigente) return;
        setDatos(d);
        setError(null);
      })
      .catch((e) => vigente && setError(e.message))
      .finally(() => vigente && setCargando(false));
    return () => {
      vigente = false;
    };
  }, [filtros]);

  const total = datos?.total_general;

  return (
    <div className={`page page-narrow ${cargando && datos && vista === "hechos" ? "is-cargando" : ""}`}>
      <div className="page-head">
        <div>
          <h1>Análisis de obras</h1>
          <p className="page-sub">
            Cómo avanzan las {total ?? ""} obras viales del IDU frente a lo programado, en qué estado están y qué
            intervenciones predominan.
          </p>
        </div>
      </div>

      <SelectorVista vista={vista} onCambiar={cambiarVista} />

      {vista === "hechos" ? (
        <VistaHechos datos={datos} filtros={filtros} setFiltros={setFiltros} error={error} />
      ) : (
        <VistaEstimaciones riesgo={riesgo} metricas={metricas} atipicos={atipicos} error={errorRiesgo} />
      )}
    </div>
  );
}
