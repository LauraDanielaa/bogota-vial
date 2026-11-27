import { useEffect, useState } from "react";
import Icon from "../components/Icon.jsx";
import KpiRow from "../components/KpiRow.jsx";
import PlotlyChart from "../components/PlotlyChart.jsx";
import { Insight, Select } from "../components/ui.jsx";
import { fecha } from "../data/obras.js";
import { api } from "../services/api.js";
import { numero, pct } from "../utils/formato.js";
import { colorRiesgo } from "../utils/stats.js";

// Los gráficos se arman en Python (backend/app/routers/dashboard.py y atipicos.py, con Plotly)
// a partir de los datos reales; aquí solo se dibujan.
//
// La vista se divide en dos pestañas para no mezclar lo observado con lo estimado:
//   * Hechos: datos observados (visor del IDU y SECOP II), con filtros.
//   * Estimaciones: resultados de los modelos de machine learning (ml/), sin filtros.

const FILTROS_INICIALES = { localidad: "", tipo: "", periodo: "" };
const NIVELES_RIESGO_GRAFICO = ["Alto", "Medio", "Bajo", "Prorrogada"];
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
   Vista "Hechos": datos observados
   ===================================================================== */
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
        <section className="card chart-card">
          <div className="chart-card-head">
            <div>
              <h2>¿En qué estado están las obras?</h2>
              <p className="chart-sub">
                Distribución de {r ? `las ${r.total} obras` : "las obras"} según su estado de seguimiento
              </p>
            </div>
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

        <section className="card chart-card">
          <div className="chart-card-head">
            <div>
              <h2>¿Qué intervenciones predominan?</h2>
              <p className="chart-sub">Número de obras por etapa de la intervención</p>
            </div>
            {r && <span className="pill">Total: {r.total}</span>}
          </div>
          {datos && <PlotlyChart figura={datos.etapas.figura} vacio={datos.etapas.insight} />}
          {datos?.etapas.figura && <Insight icon="trendUp">{datos.etapas.insight}</Insight>}
        </section>
      </div>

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

/** Aviso de que todo lo de esta vista es estimado, con los datos del modelo de riesgo. */
function AvisoEstimaciones({ metricas }) {
  const entrenado = metricas?.entrenado;
  const elegido = metricas?.modelos?.find((m) => m.seleccionado);
  const datos = [
    ["Modelo", entrenado ? metricas.modelo_nombre : "Sin calcular"],
    ["Entrenado con", entrenado ? `${numero(metricas.n_entrenamiento)} contratos del IDU` : "Sin calcular"],
    [
      "Calidad (AUC-ROC)",
      entrenado && elegido?.cv_roc_auc != null ? `${numero(elegido.cv_roc_auc, 2)} en validación` : "Sin calcular",
    ],
    ["Calculado el", entrenado ? fechaLarga(metricas.entrenado_en) : "Sin calcular"],
  ];
  return (
    <section className="estim-aviso">
      <div className="estim-aviso-head">
        <Icon name="info" size={20} />
        <div>
          <strong>Estas gráficas son estimaciones de un modelo, no datos oficiales</strong>
          <p>
            Se calculan con aprendizaje automático a partir de contratos históricos del IDU en SECOP II. Sirven para
            priorizar la revisión de obras, no para dar un veredicto sobre ninguna.
          </p>
        </div>
      </div>
      <dl className="estim-datos">
        {datos.map(([etiqueta, valor]) => (
          <div key={etiqueta} className="estim-dato">
            <dt>{etiqueta}</dt>
            <dd>{valor}</dd>
          </div>
        ))}
      </dl>
      {entrenado && metricas.supera_linea_base === false && (
        <p className="riesgo-aviso">El modelo no supera claramente a la línea base: tome el riesgo con cautela.</p>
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
              <span className="legend-square" style={{ background: colorRiesgo(n) }} />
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
            <span key={nivel} className={`riesgo-chip ${nivel === "Prorrogada" ? "riesgo-chip-hecho" : ""}`}>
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
                      style={{ width: `${o.probabilidad * 100}%`, background: colorRiesgo(o.nivel) }}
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
    <>
      <AvisoEstimaciones metricas={metricas} />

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
    </>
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
