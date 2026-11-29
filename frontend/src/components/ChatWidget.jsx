import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import Icon from "./Icon.jsx";
import { api } from "../services/api.js";

// Chat flotante: una burbuja que se puede arrastrar a cualquier parte de la pantalla y que abre un
// panel para preguntar por las obras en lenguaje natural (POST /api/chat).
//
// Arrastre con Pointer Events (mouse y dedo por igual, sin librerías). Si el puntero se movió menos
// de UMBRAL_ARRASTRE px es un clic (abre/cierra); si se movió más, solo cambia la posición.

const TAM = 56; // diámetro de la burbuja
const MARGEN = 20; // distancia al borde en la posición inicial
const UMBRAL_ARRASTRE = 5;
const PANEL_ANCHO = 360;
const PANEL_ALTO = 520;
const SEPARACION = 10; // entre la burbuja y el panel
const MOVIL = 600; // por debajo de este ancho el panel ocupa toda la pantalla
const MENSAJES_ENVIADOS = 8; // últimas vueltas que viajan al backend (para preguntas de seguimiento)
const MAX_CARACTERES = 500;
const CLAVE_POSICION = "bogota-vial:chat-posicion";

const SUGERENCIAS = [
  "¿Cuál es la obra más atrasada?",
  "¿Qué localidad tiene más obras?",
  "¿Cuántas obras están suspendidas?",
];
const SALUDO =
  "Hola. Puedo responder preguntas sobre las obras viales de Bogotá Vial: avance, atrasos, localidades, riesgo de atraso y contratos atípicos.";

const esquina = () => ({
  x: window.innerWidth - TAM - MARGEN,
  y: window.innerHeight - TAM - MARGEN,
});
const limitar = ({ x, y }) => ({
  x: Math.min(Math.max(0, x), Math.max(0, window.innerWidth - TAM)),
  y: Math.min(Math.max(0, y), Math.max(0, window.innerHeight - TAM)),
});

function leerPosicion() {
  try {
    const p = JSON.parse(localStorage.getItem(CLAVE_POSICION));
    if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) return limitar(p);
  } catch {
    /* sin almacenamiento: posición por defecto */
  }
  return esquina();
}
function guardarPosicion(p) {
  try {
    if (p) localStorage.setItem(CLAVE_POSICION, JSON.stringify(p));
    else localStorage.removeItem(CLAVE_POSICION);
  } catch {
    /* sin almacenamiento: la posición se pierde al recargar */
  }
}

/** Dónde abrir el panel: hacia el lado con espacio y siempre dentro de la ventana. */
function ubicarPanel(pos) {
  const ancho = window.innerWidth;
  const alto = window.innerHeight;
  const w = Math.min(PANEL_ANCHO, ancho - 16);
  const derecha = pos.x + TAM / 2 > ancho / 2;
  const abajo = pos.y + TAM / 2 > alto / 2;
  let left = derecha ? pos.x + TAM - w : pos.x;
  left = Math.min(Math.max(8, left), ancho - w - 8);
  const disponible = abajo ? pos.y - SEPARACION - 8 : alto - (pos.y + TAM + SEPARACION) - 8;
  const h = Math.max(260, Math.min(PANEL_ALTO, disponible));
  let top = abajo ? pos.y - SEPARACION - h : pos.y + TAM + SEPARACION;
  top = Math.min(Math.max(8, top), alto - h - 8);
  return { left, top, width: w, height: h };
}

/** Texto plano con saltos de línea (sin Markdown); se limpian asteriscos sueltos por si acaso. */
const limpiar = (t) => t.replace(/\*\*(.+?)\*\*/g, "$1").replace(/^#+\s*/gm, "");

export default function ChatWidget() {
  const [pos, setPos] = useState(leerPosicion);
  const [abierto, setAbierto] = useState(false);
  const [arrastrando, setArrastrando] = useState(false);
  const [mensajes, setMensajes] = useState([]); // {role, content, obras?, error?}
  const [texto, setTexto] = useState("");
  const [pensando, setPensando] = useState(false);
  const [configurado, setConfigurado] = useState(null); // null = aún no se sabe
  const [movil, setMovil] = useState(() => window.innerWidth < MOVIL);
  const arrastre = useRef(null);
  const listaRef = useRef(null);
  const inputRef = useRef(null);

  // ¿Está el chat configurado en el backend? (no gasta preguntas)
  useEffect(() => {
    api
      .chatEstado()
      .then((d) => setConfigurado(!!d?.configurado))
      .catch(() => setConfigurado(false));
  }, []);

  // Mantener la burbuja dentro de la ventana al cambiar su tamaño
  useEffect(() => {
    const alCambiar = () => {
      setPos((p) => limitar(p));
      setMovil(window.innerWidth < MOVIL);
    };
    window.addEventListener("resize", alCambiar);
    return () => window.removeEventListener("resize", alCambiar);
  }, []);

  // Escape cierra el panel
  useEffect(() => {
    if (!abierto) return;
    const alTeclear = (e) => e.key === "Escape" && setAbierto(false);
    window.addEventListener("keydown", alTeclear);
    return () => window.removeEventListener("keydown", alTeclear);
  }, [abierto]);

  // Bajar al último mensaje y enfocar el campo al abrir
  useLayoutEffect(() => {
    const el = listaRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [mensajes, pensando, abierto]);
  useEffect(() => {
    if (abierto && !movil) inputRef.current?.focus();
  }, [abierto, movil]);

  /* ---------------- arrastre ---------------- */
  const alPresionar = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    arrastre.current = { id: e.pointerId, x0: e.clientX, y0: e.clientY, inicio: pos, movido: false };
  };
  const alMover = (e) => {
    const a = arrastre.current;
    if (!a || a.id !== e.pointerId) return;
    const dx = e.clientX - a.x0;
    const dy = e.clientY - a.y0;
    if (!a.movido && Math.hypot(dx, dy) < UMBRAL_ARRASTRE) return;
    if (!a.movido) {
      a.movido = true;
      setArrastrando(true);
    }
    setPos(limitar({ x: a.inicio.x + dx, y: a.inicio.y + dy }));
  };
  const alSoltar = (e) => {
    const a = arrastre.current;
    if (!a || a.id !== e.pointerId) return;
    arrastre.current = null;
    setArrastrando(false);
    if (a.movido) {
      setPos((p) => {
        guardarPosicion(p);
        return p;
      });
    } else {
      setAbierto((v) => !v);
    }
  };
  const alCancelar = () => {
    arrastre.current = null;
    setArrastrando(false);
  };
  const volverAEsquina = useCallback(() => {
    const p = esquina();
    setPos(p);
    guardarPosicion(null);
  }, []);

  /* ---------------- conversación ---------------- */
  const enviar = async (pregunta) => {
    const q = (pregunta ?? texto).trim().slice(0, MAX_CARACTERES);
    if (!q || pensando || configurado === false) return;
    const nuevo = { role: "user", content: q };
    const conversacion = [...mensajes.filter((m) => !m.error), nuevo];
    setMensajes((m) => [...m, nuevo]);
    setTexto("");
    setPensando(true);
    try {
      const historial = conversacion
        .slice(-MENSAJES_ENVIADOS)
        .map(({ role, content }) => ({ role, content: content.slice(0, MAX_CARACTERES) }));
      // El primer mensaje enviado tiene que ser del usuario
      while (historial.length && historial[0].role !== "user") historial.shift();
      const r = await api.chat(historial);
      setMensajes((m) => [...m, { role: "assistant", content: limpiar(r.respuesta || ""), obras: r.obras ?? [] }]);
    } catch (e) {
      if (e.status === 503) setConfigurado(false);
      const content =
        e.status === 503
          ? "El asistente no está disponible en este momento."
          : e.status === 429 || e.status === 502
          ? e.message
          : "No pude conectarme con el asistente. Revisa tu conexión e intenta de nuevo.";
      setMensajes((m) => [...m, { role: "assistant", content, error: true }]);
    } finally {
      setPensando(false);
    }
  };

  const nuevaConversacion = () => {
    setMensajes([]);
    setTexto("");
  };

  const panel = abierto ? (movil ? null : ubicarPanel(pos)) : null;
  const sinPreguntas = !mensajes.some((m) => m.role === "user");

  return (
    <>
      {abierto && (
        <section
          className={`chat-panel ${movil ? "is-movil" : ""}`}
          style={panel ?? undefined}
          role="dialog"
          aria-label="Asistente de obras viales"
        >
          <header className="chat-head">
            <div className="chat-head-texto">
              <strong>Asistente de obras</strong>
              <span>Responde con los datos de Bogotá Vial</span>
            </div>
            <div className="chat-head-acciones">
              {mensajes.length > 0 && (
                <button type="button" className="chat-icono" title="Nueva conversación" onClick={nuevaConversacion}>
                  <Icon name="refresh" size={16} />
                </button>
              )}
              {!movil && (
                <button
                  type="button"
                  className="chat-icono"
                  title="Llevar la burbuja a la esquina"
                  onClick={volverAEsquina}
                >
                  <Icon name="locate" size={16} />
                </button>
              )}
              <button type="button" className="chat-icono" title="Cerrar" onClick={() => setAbierto(false)}>
                <Icon name="x" size={17} />
              </button>
            </div>
          </header>

          <div className="chat-mensajes" ref={listaRef} aria-live="polite">
            <div className="chat-msg chat-msg-bot">{SALUDO}</div>
            {configurado === false && (
              <div className="chat-msg chat-msg-bot chat-msg-error">
                El asistente no está disponible en este momento. El resto de la página funciona con normalidad.
              </div>
            )}
            {mensajes.map((m, i) => (
              <div
                key={i}
                className={`chat-msg ${m.role === "user" ? "chat-msg-usuario" : "chat-msg-bot"} ${
                  m.error ? "chat-msg-error" : ""
                }`}
              >
                {m.content}
                {m.obras?.length > 0 && (
                  <div className="chat-obras">
                    <span>Ver en el listado:</span>
                    {m.obras.map((o) => (
                      <a key={o.objectid} href={`#/listado?obra=${o.objectid}`} title={o.nombre}>
                        {o.nombre.split(" - ")[0]}
                      </a>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {pensando && (
              <div className="chat-msg chat-msg-bot chat-pensando" aria-label="Pensando">
                Pensando<span className="chat-puntos" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
              </div>
            )}
            {sinPreguntas && configurado !== false && (
              <div className="chat-sugerencias">
                {SUGERENCIAS.map((s) => (
                  <button key={s} type="button" className="chat-chip" onClick={() => enviar(s)} disabled={pensando}>
                    {s}
                  </button>
                ))}
              </div>
            )}
          </div>

          <form
            className="chat-form"
            onSubmit={(e) => {
              e.preventDefault();
              enviar();
            }}
          >
            <input
              ref={inputRef}
              type="text"
              value={texto}
              maxLength={MAX_CARACTERES}
              onChange={(e) => setTexto(e.target.value)}
              placeholder={configurado === false ? "Asistente no disponible" : "Escribe tu pregunta…"}
              disabled={configurado === false}
              aria-label="Tu pregunta"
            />
            <button
              type="submit"
              className="chat-enviar"
              disabled={!texto.trim() || pensando || configurado === false}
              aria-label="Enviar"
            >
              <Icon name="send" size={17} />
            </button>
          </form>
          <p className="chat-aviso">Respuestas generadas con IA a partir de los datos; pueden tener errores.</p>
        </section>
      )}

      {!(abierto && movil) && (
        <button
          type="button"
          className={`chat-burbuja ${arrastrando ? "is-arrastrando" : ""} ${abierto ? "is-abierto" : ""}`}
          style={{ left: pos.x, top: pos.y }}
          aria-label={abierto ? "Cerrar asistente" : "Abrir asistente de obras"}
          aria-expanded={abierto}
          title="Asistente de obras · arrástrame para moverme · doble clic: volver a la esquina"
          onPointerDown={alPresionar}
          onPointerMove={alMover}
          onPointerUp={alSoltar}
          onPointerCancel={alCancelar}
          onDoubleClick={volverAEsquina}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setAbierto((v) => !v);
            }
          }}
        >
          <Icon name={abierto ? "x" : "chat"} size={24} strokeWidth={2} />
        </button>
      )}
    </>
  );
}
