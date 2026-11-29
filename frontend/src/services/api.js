// Cliente del backend. Las rutas son relativas: en desarrollo las atiende el proxy
// de Vite y en Docker las atiende nginx (ambos las reenvían al backend).
const BASE = import.meta.env.VITE_API_URL || "/api";

async function get(path, params = {}) {
  const qs = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
  ).toString();
  const res = await fetch(`${BASE}${path}${qs ? `?${qs}` : ""}`);
  if (!res.ok) throw new Error(`Error ${res.status} en ${path}`);
  return res.json();
}

// POST con cuerpo JSON. Si el backend responde con error, el mensaje de "detail" viaja en el Error
// (y el código en error.status) para mostrarlo tal cual en la interfaz.
async function post(path, cuerpo) {
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo),
  });
  if (!res.ok) {
    let detalle = null;
    try {
      const d = await res.json();
      detalle = typeof d.detail === "string" ? d.detail : null;
    } catch {
      /* respuesta sin JSON */
    }
    const error = new Error(detalle || `Error ${res.status} en ${path}`);
    error.status = res.status;
    throw error;
  }
  return res.json();
}

export const api = {
  obrasGeojson: (filtros) => get("/obras/geojson", filtros),
  indicadores: (localidad) => get("/obras/indicadores", { localidad }),
  obrasMapa: () => get("/obras/mapa"),
  riesgoObra: (id) => get(`/obras/${id}/riesgo`),
  modeloMetricas: () => get("/modelo/metricas"),
  modeloAnalisis: () => get("/modelo/analisis"),
  atipicosEjecucion: () => get("/atipicos/ejecucion"),
  atipicosDispersion: () => get("/atipicos/dispersion"),
  atipicosAnalisis: () => get("/atipicos/analisis"),
  dashboard: (filtros) => get("/dashboard", filtros),
  estados: () => get("/obras/estados"),
  localidadesGeojson: () => get("/localidades/geojson"),
  localidades: () => get("/localidades"),
  actualizacion: () => get("/actualizacion"),
  chatEstado: () => get("/chat/estado"),
  chat: (mensajes) => post("/chat", { mensajes }),
};
