"""Titulares RSS de las últimas N horas. Si un feed falla, se sigue con el resto."""
import calendar
import time

import feedparser
import requests

UA = {"User-Agent": "Mozilla/5.0 (RadarMacro)"}


def _fecha(entry):
    for k in ("published_parsed", "updated_parsed"):
        t = entry.get(k)
        if t:
            return calendar.timegm(t)
    return None


def obtener(fuentes, horas=18, max_por_fuente=15):
    """Devuelve (noticias, fallos). noticias: lista de dicts ordenada por fecha desc."""
    desde = time.time() - horas * 3600
    noticias, fallos = [], []
    for nombre, url in fuentes.items():
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            feed = feedparser.parse(r.content)
            n = 0
            for e in feed.entries:
                ts = _fecha(e)
                if ts is None or ts < desde:
                    continue
                noticias.append({
                    "fuente": nombre,
                    "titulo": (e.get("title") or "").strip(),
                    "link": e.get("link", ""),
                    "ts": ts,
                    "hora": time.strftime("%d/%m %H:%M", time.gmtime(ts)) + " UTC",
                })
                n += 1
                if n >= max_por_fuente:
                    break
        except Exception as ex:  # noqa: BLE001
            fallos.append(f"{nombre}: {ex}")
    noticias.sort(key=lambda x: x["ts"], reverse=True)
    return noticias, fallos


def titulares(noticias):
    """Lista de titulares como texto (para los análisis de Claude)."""
    return [f"[{n['fuente']}] {n['titulo']}" for n in noticias]
