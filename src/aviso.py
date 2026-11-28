"""Aviso por Telegram (opcional: solo si hay TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID)."""
import os

import requests


def enviar(analisis, url_publica=""):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    lineas = [f"📡 *Radar Macro*\n{analisis.get('titular', '')}"]
    for m in sorted(analisis.get("mueve_mercado", []), key=lambda x: -x.get("puntaje", 0))[:3]:
        lineas.append(f"{'🔥' * m.get('puntaje', 1)} {m.get('tema', '')}")
    if url_publica:
        lineas.append(f"\n👉 {url_publica}")
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat, "text": "\n".join(lineas), "parse_mode": "Markdown",
              "disable_web_page_preview": True},
        timeout=20,
    )
    return r.ok
