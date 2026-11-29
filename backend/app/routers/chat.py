"""POST /api/chat: preguntas en lenguaje natural sobre las obras (ver app/chat).

Si falta LLM_API_KEY responde 503 ("chat no configurado") y el resto de la app sigue igual.
Un límite simple por IP (en memoria) protege la cuota gratuita del proveedor.
"""

import threading
import time
from collections import defaultdict, deque
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.chat.llm import ChatFallo, ChatNoConfigurado, ChatOcupado, conversar
from app.config import settings

router = APIRouter(prefix="/chat", tags=["chat"])

PREGUNTAS_POR_MINUTO = 10
_historial_ip: dict[str, deque] = defaultdict(deque)
_candado = threading.Lock()


class Mensaje(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=500)


class Pregunta(BaseModel):
    mensajes: list[Mensaje] = Field(min_length=1, max_length=10)


def _ip(request: Request) -> str:
    # Detrás de Caddy -> nginx la IP real llega en X-Forwarded-For (la primera de la lista)
    reenviada = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return reenviada or request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def _dentro_del_limite(ip: str) -> bool:
    ahora = time.monotonic()
    with _candado:
        marcas = _historial_ip[ip]
        while marcas and ahora - marcas[0] > 60:
            marcas.popleft()
        if len(marcas) >= PREGUNTAS_POR_MINUTO:
            return False
        marcas.append(ahora)
        # Limpieza ocasional de IPs inactivas para que el diccionario no crezca sin fin
        if len(_historial_ip) > 5000:
            for k in [k for k, v in _historial_ip.items() if not v or ahora - v[-1] > 60]:
                del _historial_ip[k]
        return True


@router.get("/estado")
def estado():
    """Si el chat está disponible (para que el frontend avise sin gastar una pregunta)."""
    return {"configurado": bool(settings.llm_api_key)}


@router.post("")
def preguntar(pregunta: Pregunta, request: Request):
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="chat no configurado")
    if pregunta.mensajes[-1].role != "user":
        raise HTTPException(status_code=422, detail="El último mensaje debe ser una pregunta del usuario.")
    if not _dentro_del_limite(_ip(request)):
        raise HTTPException(status_code=429, detail="Hiciste muchas preguntas seguidas. Intenta en un minuto.")
    try:
        return conversar([m.model_dump() for m in pregunta.mensajes])
    except ChatNoConfigurado:
        raise HTTPException(status_code=503, detail="chat no configurado") from None
    except ChatOcupado:
        raise HTTPException(status_code=429, detail="El asistente está ocupado. Intenta en un momento.") from None
    except ChatFallo:
        raise HTTPException(status_code=502, detail="El asistente no respondió. Intenta de nuevo.") from None
