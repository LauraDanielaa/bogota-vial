import { useEffect, useRef, useState } from "react";

// plotly.js se carga solo cuando se usa (vista Dashboard), así el mapa abre rápido.
let plotlyPromesa = null;
const cargarPlotly = () =>
  (plotlyPromesa ??= import("plotly.js-cartesian-dist-min").then((m) => m.default ?? m));

// doubleClick: false -> el doble clic no hace nada; la vista se restablece con tres clics
// (ver más abajo), para que no se pierda el zoom por accidente.
const CONFIG = { displayModeBar: false, responsive: true, locale: "es", doubleClick: false };
const AVISO_MS = 6000; // tiempo que se muestra el aviso después de hacer zoom

// Copia profunda: Plotly modifica el layout que recibe (p. ej. guarda ahí el rango del zoom),
// y la figura original se necesita intacta para volver a la vista normal.
const copia = (obj) => JSON.parse(JSON.stringify(obj));

/** True si el evento plotly_relayout viene de un zoom o un desplazamiento del usuario. */
const esZoom = (ev) =>
  Object.keys(ev ?? {}).some((k) => /^[xy]axis\d*\.range/.test(k) || /^[xy]axis\d*\.autorange$/.test(k));

/**
 * Dibuja una figura armada en Python (plotly.graph_objects -> fig.to_json()).
 * `figura` = { data, layout }, o null si no hay datos.
 * `llenar`: el gráfico crece para ocupar el alto libre de la tarjeta
 *           (usa el alto de la figura como mínimo).
 *
 * Zoom: se puede arrastrar sobre el gráfico para acercar. Al hacerlo aparece un aviso pequeño, y
 * con tres clics seguidos sobre el gráfico se vuelve a la vista original.
 */
export default function PlotlyChart({ figura, className = "", vacio = "Sin datos para estos filtros.", llenar = false }) {
  const ref = useRef(null);
  const [conZoom, setConZoom] = useState(false);
  const [aviso, setAviso] = useState(false);
  const temporizador = useRef(null);

  const layoutOriginal = () => {
    const layout = { ...copia(figura.layout), autosize: true };
    if (llenar) delete layout.height; // toma el alto del contenedor
    return layout;
  };

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let vivo = true;
    setConZoom(false);
    setAviso(false);
    // Solo redimensiona si el gráfico existe y está visible
    const ro = new ResizeObserver(() => {
      if (!el.isConnected || !el._fullLayout || el.offsetParent === null) return;
      cargarPlotly().then((Plotly) => {
        try {
          Plotly.Plots.resize(el);
        } catch {
          /* el gráfico se quitó mientras tanto */
        }
      });
    });
    cargarPlotly().then((Plotly) => {
      if (!vivo) return;
      if (!figura) {
        Plotly.purge(el);
        return;
      }
      Plotly.react(el, copia(figura.data), layoutOriginal(), CONFIG).then(() => {
        if (!vivo) return;
        el.removeAllListeners?.("plotly_relayout");
        el.on("plotly_relayout", (ev) => {
          if (!esZoom(ev)) return;
          setConZoom(true);
          setAviso(true);
          clearTimeout(temporizador.current);
          temporizador.current = setTimeout(() => setAviso(false), AVISO_MS);
        });
      });
      ro.observe(el);
    });
    return () => {
      vivo = false;
      ro.disconnect();
      clearTimeout(temporizador.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [figura, llenar]);

  // Liberar memoria al salir de la vista
  useEffect(() => {
    const el = ref.current;
    return () => {
      if (el && plotlyPromesa) plotlyPromesa.then((Plotly) => Plotly.purge(el));
    };
  }, []);

  // Tres clics seguidos (event.detail cuenta los clics consecutivos) -> vista original
  const alHacerClic = (e) => {
    if (e.detail !== 3 || !conZoom || !figura) return;
    const el = ref.current;
    cargarPlotly().then((Plotly) => {
      Plotly.react(el, copia(figura.data), layoutOriginal(), CONFIG);
      setConZoom(false);
      setAviso(false);
      clearTimeout(temporizador.current);
    });
  };

  const alto = figura?.layout?.height;
  return (
    <>
      {!figura && <p className="chart-vacio">{vacio}</p>}
      <div
        className={`plotly-envoltura ${llenar ? "plotly-llenar" : ""} ${className}`}
        style={figura ? (llenar ? { minHeight: alto } : { height: alto }) : { display: "none" }}
        onClickCapture={alHacerClic}
      >
        <div ref={ref} className="plotly-chart" />
        {aviso && (
          <div className="zoom-aviso" role="status">
            <span>Para volver a la vista normal del gráfico, haz clic tres veces sobre él.</span>
            <button type="button" aria-label="Cerrar aviso" onClick={() => setAviso(false)}>
              ×
            </button>
          </div>
        )}
      </div>
    </>
  );
}
