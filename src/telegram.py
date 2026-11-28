"""Lee canales públicos de Telegram por su vista web https://t.me/s/<canal> (sin cuenta ni API)."""
import html
import re
from datetime import datetime, timedelta, timezone

import requests

UA = {"User-Agent": "Mozilla/5.0 (RadarMacro)"}
_FECHA = re.compile(r'<time[^>]*datetime="([^"]+)"')
_TEXTO = re.compile(r'class="tgme_widget_message_text[^"]*"[^>]*>([\s\S]*?)</div>')


def _limpiar(h):
    h = re.sub(r"<br\s*/?>", "\n", h, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", h)).strip()


def leer(canales, horas=24):
    """Devuelve lista de textos '[canal] mensaje' de las últimas `horas`. Canales caídos se ignoran."""
    desde = datetime.now(timezone.utc) - timedelta(hours=horas)
    out = []
    for canal in canales:
        try:
            r = requests.get(f"https://t.me/s/{canal}", headers=UA, timeout=20)
            r.raise_for_status()
        except Exception:  # noqa: BLE001
            continue
        for b in r.text.split('class="tgme_widget_message_wrap')[1:]:
            f, t = _FECHA.search(b), _TEXTO.search(b)
            if not f or not t:
                continue
            if datetime.fromisoformat(f.group(1)) < desde:
                continue
            out.append(f"[{canal}] {_limpiar(t.group(1))[:500]}")
    return out
