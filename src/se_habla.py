"""Pestaña "Lo que se habla": Claude resume lo que publican tus fuentes (Telegram 24 h + blogs de analistas)."""
import calendar
import html
import re
import time
from datetime import datetime, timezone

import feedparser
import requests

from src import telegram
from src.llm import pedir_json

UA = {"User-Agent": "Mozilla/5.0 (RadarMacro)"}
MAX_A_CLAUDE = 80

SISTEMA = """Sos un analista de mercados cripto y macro. Te paso publicaciones recientes de fuentes que sigue un trader:
canales de noticias de Telegram (WatcherGuru, WuBlockchain, Cointelegraph, Whale Alert, ZachXBT, Lookonchain) y blogs de analistas (Vitalik, Lyn Alden, Checkmatey, Raoul Pal).
Tu trabajo: decir en español rioplatense, claro y corto, de qué se está hablando y qué importa para operar.
Reglas:
- Agrupá por TEMAS, no publicación por publicación. Máximo 5 temas, ordenados por relevancia para el mercado.
- Las noticias de Telegram son lo del momento; los blogs son tesis de fondo: no las presentes como noticia de última hora.
- Distinguí HECHOS (hackeo confirmado, movimiento on-chain, dato oficial, regulación) de OPINIONES.
- Si algo viene de una sola fuente y no está confirmado, decilo.
- Ignorá publicidad, sorteos y contenido sin valor para el mercado.
- No inventes nada que no esté en el texto.
Respondé SOLO con JSON válido, sin texto extra:
{
 "titular": "una frase con lo más importante del momento",
 "sentimiento": "alcista | bajista | neutral | mixto",
 "temas": [
   {"titulo": "...", "resumen": "2-3 frases", "tipo": "hecho | opinión | mixto",
    "relevancia": 1-5, "impacto": "qué activos podría mover y hacia dónde (BTC, ETH, alts, dólar, bolsa)",
    "fuentes": ["WatcherGuru", "Lyn Alden", "..."]}
 ],
 "alertas": ["hechos urgentes y verificables, si los hay"]
}"""


def _limpiar(h):
    return html.unescape(re.sub(r"<[^>]+>", " ", h or "")).strip()


def leer_blogs(blogs, dias=7):
    """Posts de los últimos `dias` días de cada blog (nombre → url). Los que fallan se ignoran."""
    desde = time.time() - dias * 86400
    out = []
    for nombre, url in blogs.items():
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            for e in feedparser.parse(r.content).entries:
                t = e.get("published_parsed") or e.get("updated_parsed")
                if not t or calendar.timegm(t) < desde:
                    continue
                texto = f"{e.get('title', '')}\n{_limpiar(e.get('summary', ''))}"
                out.append(f"[Blog: {nombre}] {texto[:1200]}")
        except Exception:  # noqa: BLE001
            continue
    return out


def generar(canales, blogs, modelo, horas_telegram=24, dias_blogs=7, mensajes_tg=None):
    """Devuelve {ventana_horas, generado, publicaciones_leidas, resumen}."""
    tg = mensajes_tg if mensajes_tg is not None else telegram.leer(canales, horas_telegram)
    posts = blogs and leer_blogs(blogs, dias_blogs) or []
    pubs = tg[:MAX_A_CLAUDE] + posts
    if pubs:
        resumen = pedir_json(SISTEMA, f"Ventana de noticias: últimas {horas_telegram} h.\n\n" + "\n\n---\n\n".join(pubs), modelo)
    else:
        resumen = {"titular": "Sin publicaciones nuevas en este período.", "sentimiento": "neutral",
                   "temas": [], "alertas": []}
    return {"ventana_horas": horas_telegram, "generado": datetime.now(timezone.utc).isoformat(),
            "publicaciones_leidas": len(tg) + len(posts), "telegram": len(tg), "blogs": len(posts),
            "resumen": resumen}
