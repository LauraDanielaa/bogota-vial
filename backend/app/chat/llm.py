"""Conversación con el LLM: prompt de sistema, bucle de llamadas a herramientas y respuesta final.

El proveedor es cualquier API compatible con OpenAI (por defecto Groq, plan gratuito). Para
cambiar de proveedor basta con LLM_BASE_URL / LLM_MODEL / LLM_API_KEY en el .env.

El plan gratuito limita los tokens por minuto, así que el prompt, las herramientas y sus
resultados se mantienen cortos, y el razonamiento del modelo va en nivel "low".
"""

import json
import logging
import re
from datetime import date

from openai import APIError, APITimeoutError, OpenAI, RateLimitError

from app.chat.herramientas import ESQUEMAS, ErrorHerramienta, ejecutar
from app.config import settings
from app.routers.modelo import UMBRALES

log = logging.getLogger("uvicorn.error")

MAX_VUELTAS = 4          # rondas de herramientas antes de pedir la respuesta final
MAX_OBRAS_ENLACE = 6     # obras que se devuelven al frontend para enlazar al listado
NOTA_CORTA_RIESGO = "El riesgo de atraso es una estimación de un modelo estadístico, no un dato oficial del IDU."
_cliente = None


class ChatNoConfigurado(RuntimeError):
    pass


class ChatOcupado(RuntimeError):
    """El proveedor respondió 429 (cuota gratuita agotada por ahora)."""


class ChatFallo(RuntimeError):
    pass


def _prompt_sistema() -> str:
    # Corto a propósito: viaja en cada llamada y el plan gratuito limita los tokens por minuto
    alto, medio = int(UMBRALES["alto"] * 100), int(UMBRALES["medio"] * 100)
    return f"""Eres el asistente de Bogotá Vial (obras viales del IDU en Bogotá). Hoy es {date.today().isoformat()}.
- Usa solo datos de las herramientas; nunca inventes cifras ni nombres. Si no está el dato, di "No tengo ese dato".
- Si la pregunta no es sobre las obras, sus contratos, localidades, avance, riesgo o contratos atípicos, di que
  solo respondes sobre las obras viales de Bogotá Vial, sin usar herramientas.
- "Más atrasada" = mayor atraso_pp (programado - ejecutado). Avance físico = avance ejecutado.
- Riesgo Alto (>= {alto} %), Medio ({medio}-{alto} %) y Bajo (< {medio} %) es una ESTIMACIÓN de un modelo, no un dato
  oficial: dilo al mencionarlo. "Prorrogada" es un hecho de SECOP II, no una estimación.
- Atípico = se sale de lo habitual frente a contratos de su tipo y modalidad; no implica irregularidad.
- Pasa la localidad por su nombre (p. ej. "Kennedy"). Para "¿y en X?" repite la consulta anterior con la
  nueva localidad. Consulta las herramientas en CADA pregunta: no reutilices cifras de respuestas anteriores.
- Responde en español, breve (máx. 6 líneas), en TEXTO PLANO: sin asteriscos, sin negrillas, sin tablas, sin
  barras "|", sin "#". Para listas usa líneas que empiecen con "- ". Cifras: 1.234,5 y 45 %; pesos como
  "$ 12.345 millones" o "$ 1,2 billones"."""


def _cliente_llm() -> OpenAI:
    global _cliente
    if not settings.llm_api_key:
        raise ChatNoConfigurado("chat no configurado")
    if _cliente is None:
        _cliente = OpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key, timeout=40, max_retries=1)
    return _cliente


# Caracteres invisibles o espacios especiales que algunos modelos meten en las respuestas
_INVISIBLES = re.compile(r"[\u200b-\u200d\u2060\ufeff]")
_ESPACIOS = re.compile(r"[\u00a0\u2007\u202f]")


def _degenerada(t: str) -> bool:
    """Salida rota del modelo: muchos caracteres invisibles o casi nada de texto."""
    invisibles = len(_INVISIBLES.findall(t)) + len(_ESPACIOS.findall(t))
    return invisibles > 20 or len(re.sub(r"[\W_]", "", _INVISIBLES.sub("", t))) < 2


def _texto_plano(t: str) -> str:
    """Quita el Markdown que a veces se cuela aunque el prompt lo prohíba (negrillas, cursivas,
    tablas, títulos) y los caracteres invisibles, y deja texto plano con saltos de línea."""
    t = _ESPACIOS.sub(" ", _INVISIBLES.sub("", t))
    t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = re.sub(r"^\s*#+\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[*•]\s+", "- ", t, flags=re.M)
    t = re.sub(r"^\s*\|?\s*:?-{3,}.*$", "", t, flags=re.M)  # separadores de tablas
    t = re.sub(r"[ \t]*\|[ \t]*", " · ", t)
    t = re.sub(r"^ · | · $", "", t, flags=re.M)
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _obras_de(resultado) -> list[dict]:
    """Obras (objectid, nombre) que aparecen en el resultado de una herramienta."""
    if not isinstance(resultado, dict):
        return []
    if "objectid" in resultado and "nombre" in resultado:
        return [{"objectid": resultado["objectid"], "nombre": resultado["nombre"]}]
    return [{"objectid": o["objectid"], "nombre": o["nombre"]} for o in resultado.get("obras", [])
            if "objectid" in o]


def conversar(mensajes: list[dict]) -> dict:
    """mensajes: [{"role": "user"|"assistant", "content": str}] -> {"respuesta", "obras"}."""
    cliente = _cliente_llm()
    historial = [{"role": "system", "content": _prompt_sistema()}, *mensajes]
    obras: dict[int, dict] = {}
    reintentado = False
    consulto = False   # si en este turno ya se usó alguna herramienta
    obligar = False    # forzar una herramienta en la próxima vuelta

    for vuelta in range(MAX_VUELTAS + 1):
        # En la última vuelta ya no se ofrecen herramientas: el modelo tiene que responder
        extra = {"tools": ESQUEMAS, "tool_choice": "required" if obligar else "auto"} if vuelta < MAX_VUELTAS else {}
        obligar = False
        if settings.llm_reasoning_effort:  # solo modelos que razonan y lo admiten (p. ej. gpt-oss: "low")
            extra["reasoning_effort"] = settings.llm_reasoning_effort
        try:
            r = cliente.chat.completions.create(
                model=settings.llm_model,
                messages=historial,
                temperature=0.2,
                max_tokens=700,
                **extra,
            )
        except RateLimitError as e:
            log.warning("Chat: cuota del proveedor agotada: %s", e)
            raise ChatOcupado("intenta en un momento") from e
        except (APITimeoutError, APIError) as e:
            log.warning("Chat: fallo del proveedor: %s", e)
            raise ChatFallo(str(e)) from e

        if r.usage:
            log.info("Chat: vuelta %s · tokens %s (entrada %s, salida %s)", vuelta, r.usage.total_tokens,
                     r.usage.prompt_tokens, r.usage.completion_tokens)
        msg = r.choices[0].message
        llamadas = msg.tool_calls or []
        if not llamadas:
            # Salida rota (pasa con algunos modelos): se repite la vuelta una sola vez
            if _degenerada(msg.content or "") and not reintentado:
                reintentado = True
                log.warning("Chat: respuesta degenerada del modelo, se repite la llamada")
                continue
            # Cifras sin haber consultado nada en este turno = probablemente las sacó de respuestas
            # anteriores o las inventó (p. ej. "¿y en Chapinero?"): se le obliga a consultar
            if not consulto and vuelta < MAX_VUELTAS - 1 and re.search(r"\d", msg.content or ""):
                log.warning("Chat: respuesta con cifras sin consultar herramientas, se obliga a consultar")
                obligar = True
                continue
            respuesta = _texto_plano(msg.content or "")
            if _degenerada(msg.content or ""):
                respuesta = "No pude formular bien la respuesta. Intenta preguntarlo de otra forma."
            respuesta = respuesta or "No tengo ese dato."
            # Si habla del riesgo y el modelo olvidó aclarar que es una estimación, se agrega la nota
            if re.search(r"riesgo (alto|medio|bajo)", respuesta, re.I) and not re.search(r"estimaci|estimad",
                                                                                      respuesta, re.I):
                respuesta += f"\n\n{NOTA_CORTA_RIESGO}"
            return {"respuesta": respuesta, "obras": list(obras.values())[:MAX_OBRAS_ENLACE]}

        consulto = True
        historial.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [{"id": c.id, "type": "function",
                            "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                           for c in llamadas],
        })
        for c in llamadas:
            try:
                args = json.loads(c.function.arguments or "{}") or {}
                if not isinstance(args, dict):
                    raise ErrorHerramienta("Los argumentos deben ser un objeto JSON.")
                # null en un parámetro opcional = no se pidió
                resultado = ejecutar(c.function.name, {k: v for k, v in args.items() if v is not None})
                for o in _obras_de(resultado):
                    obras.setdefault(o["objectid"], o)
                contenido = json.dumps(resultado, ensure_ascii=False, default=str, separators=(",", ":"))
            except (ErrorHerramienta, json.JSONDecodeError) as e:
                contenido = json.dumps({"error": str(e)}, ensure_ascii=False)
            except Exception as e:  # noqa: BLE001 - un error de base no debe tumbar la conversación
                log.exception("Chat: error en la herramienta %s", c.function.name)
                contenido = json.dumps({"error": f"La consulta falló ({type(e).__name__})."}, ensure_ascii=False)
            log.info("Chat: %s(%s)", c.function.name, c.function.arguments)
            historial.append({"role": "tool", "tool_call_id": c.id, "content": contenido})

    return {"respuesta": "No pude completar la consulta. Intenta preguntarlo de otra forma.",
            "obras": list(obras.values())[:MAX_OBRAS_ENLACE]}
