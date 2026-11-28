"""Calendario económico de ForexFactory (feed JSON público de la semana)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

NIVELES = {"Low": 1, "Medium": 2, "High": 3, "Holiday": 0}


def obtener(cfg, tz="America/Montevideo"):
    """Eventos de hoy y mañana (hora de Montevideo) con consenso y dato previo."""
    c = cfg.get("calendario", {})
    r = requests.get(c["url"], headers={"User-Agent": "Mozilla/5.0 (RadarMacro)"}, timeout=20)
    r.raise_for_status()
    zona = ZoneInfo(tz)
    hoy = datetime.now(zona).date()
    dias = {hoy: "Hoy", hoy + timedelta(days=1): "Mañana"}
    paises = set(c.get("paises", []))
    minimo = NIVELES.get(c.get("impacto_minimo", "Medium"), 2)

    eventos = []
    for e in r.json():
        try:
            f = datetime.fromisoformat(e["date"]).astimezone(zona)
        except (KeyError, ValueError):
            continue
        if f.date() not in dias:
            continue
        if paises and e.get("country") not in paises:
            continue
        if NIVELES.get(e.get("impact"), 0) < minimo:
            continue
        eventos.append({
            "dia": dias[f.date()],
            "hora": f.strftime("%H:%M"),
            "pais": e.get("country", ""),
            "evento": e.get("title", ""),
            "impacto": e.get("impact", ""),
            "consenso": e.get("forecast") or "—",
            "previo": e.get("previous") or "—",
            "_orden": f,
        })
    eventos.sort(key=lambda x: x["_orden"])
    for e in eventos:
        e.pop("_orden")
    return eventos
