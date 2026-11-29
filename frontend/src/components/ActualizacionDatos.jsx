import { useEffect, useId, useRef, useState } from "react";
import Icon from "./Icon.jsx";
import { api } from "../services/api.js";

/** "2026-11-03" -> "3 de noviembre de 2026" (sin desfase de zona horaria). */
function fechaLarga(iso) {
  if (!iso) return "sin dato";
  const [a, m, d] = iso.split("-").map(Number);
  return new Date(a, m - 1, d).toLocaleDateString("es-CO", { day: "numeric", month: "long", year: "numeric" });
}

/** "2026-11-03" -> "3 nov. 2026" */
function fechaCorta(iso) {
  if (!iso) return "sin dato";
  const [a, m, d] = iso.split("-").map(Number);
  return new Date(a, m - 1, d).toLocaleDateString("es-CO", { day: "numeric", month: "short", year: "numeric" });
}

/**
 * Botón de la cabecera "Actualización de datos": abre una ventana pequeña que explica que los
 * datos se actualizan periódicamente y muestra la fecha de la última actualización
 * (GET /api/actualizacion; se pide la primera vez que se abre).
 */
export default function ActualizacionDatos() {
  const [abierto, setAbierto] = useState(false);
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState(false);
  const raiz = useRef(null);
  const id = useId();

  // Se pide al abrir por primera vez (o de nuevo si falló)
  useEffect(() => {
    if (!abierto || datos) return;
    setError(false);
    api
      .actualizacion()
      .then(setDatos)
      .catch(() => setError(true));
  }, [abierto, datos]);

  // Cerrar con clic afuera o con Escape
  useEffect(() => {
    if (!abierto) return;
    const alClic = (e) => raiz.current && !raiz.current.contains(e.target) && setAbierto(false);
    const alTecla = (e) => e.key === "Escape" && setAbierto(false);
    document.addEventListener("pointerdown", alClic);
    document.addEventListener("keydown", alTecla);
    return () => {
      document.removeEventListener("pointerdown", alClic);
      document.removeEventListener("keydown", alTecla);
    };
  }, [abierto]);

  return (
    <div className="actualizacion" ref={raiz}>
      <button
        type="button"
        className={`actualizacion-btn ${abierto ? "is-abierto" : ""}`}
        aria-expanded={abierto}
        aria-controls={id}
        aria-label="Actualización de datos"
        onClick={() => setAbierto((v) => !v)}
      >
        <Icon name="clock" size={16} strokeWidth={2} />
        <span className="actualizacion-btn-texto">Actualización de datos</span>
      </button>

      {abierto && (
        <div className="actualizacion-pop" id={id} role="dialog" aria-label="Actualización de datos">
          <div className="actualizacion-pop-head">
            <span className="actualizacion-pop-icono">
              <Icon name="database" size={17} />
            </span>
            <strong>Actualización de datos</strong>
            <button type="button" className="actualizacion-cerrar" aria-label="Cerrar" onClick={() => setAbierto(false)}>
              <Icon name="x" size={15} />
            </button>
          </div>
          <p className="actualizacion-texto">
            Los datos que alimentan el mapa, las gráficas y el listado se actualizan periódicamente con la información
            pública del visor de obras del IDU y de SECOP II.
          </p>

          <div className="actualizacion-ultima">
            <span>Última actualización</span>
            <strong>{datos ? fechaLarga(datos.ultima) : error ? "No disponible" : "Cargando…"}</strong>
          </div>

          {datos && (
            <ul className="actualizacion-fuentes">
              {datos.fuentes.map((f) => (
                <li key={f.clave}>
                  <div>
                    <strong>{f.nombre}</strong>
                    <span>{f.detalle}</span>
                  </div>
                  <time dateTime={f.fecha ?? undefined}>{fechaCorta(f.fecha)}</time>
                </li>
              ))}
              {datos.modelos.length > 0 && (
                <li className="actualizacion-modelos">
                  <div>
                    <strong>Modelos de machine learning</strong>
                    <span>
                      {datos.modelos.map((m) => `${m.nombre}: ${fechaCorta(m.fecha)}`).join(" · ")}
                    </span>
                  </div>
                </li>
              )}
            </ul>
          )}
          {error && (
            <p className="actualizacion-error">No se pudo consultar la fecha. Intenta de nuevo en un momento.</p>
          )}
        </div>
      )}
    </div>
  );
}
