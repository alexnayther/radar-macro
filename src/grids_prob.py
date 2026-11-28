"""Probabilidades para los grids, a partir de las opciones de Deribit (público, sin API key).

Verificado el 2026-11-24: hay opciones de BTC y de HYPE (USDC). ZEC y NEAR no tienen: ahí se usa la volatilidad
histórica de 7 días, que NO es una probabilidad de mercado (se rotula aparte).

Aproximación: precio lognormal sin tendencia, con la volatilidad implícita de cada strike. La probabilidad de TOCAR
un nivel sale del principio de reflexión (≈ el doble de terminar más allá de él).
"""
import math
import re
from datetime import datetime, timezone

import numpy as np
import requests

URL = "https://www.deribit.com/api/v2/public/get_book_summary_by_currency"
RAICES = {"BTC": ("BTC", "BTC"), "HYPE": ("USDC", "HYPE_USDC")}  # moneda → (currency, prefijo del instrumento)
HORIZONTES = (24, 48, 72)
SL_MAX = 35  # % de tocar el stop a partir del cual no se deja el veredicto en ABRIR
MIN_HORAS = 4


DVOL_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"


def dvol(coin):
    """Último DVOL (volatilidad implícita anual, %) de Deribit. Solo BTC; None si no hay. Verificado el 2026-11-26."""
    if coin != "BTC":
        return None
    fin = int(datetime.now(timezone.utc).timestamp() * 1000)
    r = requests.get(DVOL_URL, timeout=25, params={"currency": "BTC", "resolution": "1D",
                                                   "start_timestamp": fin - 5 * 86_400_000, "end_timestamp": fin})
    r.raise_for_status()
    datos = r.json()["result"]["data"]  # [t, apertura, máx., mín., cierre]
    return float(datos[-1][4]) if datos else None


def _vencimiento(txt):
    return datetime.strptime(txt.title(), "%d%b%y").replace(hour=8, tzinfo=timezone.utc)


def curvas(coin):
    """[{h, pts: [[strike, iv]]}] por vencimiento, con opciones fuera del dinero que tengan puntas. None si no hay."""
    if coin not in RAICES:
        return None
    moneda, raiz = RAICES[coin]
    r = requests.get(URL, params={"currency": moneda, "kind": "option"}, timeout=25)
    r.raise_for_status()
    ahora = datetime.now(timezone.utc)
    por_venc = {}
    for x in r.json()["result"]:
        p = x["instrument_name"].split("-")
        if p[0] != raiz or not x.get("mark_iv") or not (x.get("bid_price") or x.get("ask_price")):
            continue
        k, f = float(p[2].replace("d", ".")), x["underlying_price"]
        if (p[3] == "C") != (k >= f) or abs(k / f - 1) > .4:
            continue
        h = (_vencimiento(p[1]) - ahora).total_seconds() / 3600
        if MIN_HORAS <= h <= 24 * 45:
            por_venc.setdefault(round(h, 1), []).append([k, x["mark_iv"]])
    out = [{"h": h, "pts": sorted(v)} for h, v in sorted(por_venc.items()) if len(v) >= 4]
    return out or None


def sigma(m, k, horas):
    """Desvío (en log) del precio a `horas`, según la curva implícita en el strike k o la volatilidad histórica."""
    p = m["probabilidades"]
    if not p.get("curvas"):
        return p["vol_diaria_%"] / 100 * math.sqrt(horas / 24)
    hs, ws = [], []
    for c in p["curvas"]:
        iv = float(np.interp(k, [x[0] for x in c["pts"]], [x[1] for x in c["pts"]])) / 100
        hs.append(c["h"])
        ws.append(iv * iv * c["h"])  # varianza total, en años × 8760
    if horas <= hs[0]:
        w = ws[0] * horas / hs[0]
    elif horas >= hs[-1]:
        w = ws[-1] * horas / hs[-1]
    else:
        w = float(np.interp(horas, hs, ws))
    return math.sqrt(w / 8760)


def tocar(m, k, horas):
    """% de probabilidad de tocar k en las próximas `horas`."""
    d = abs(math.log(k / m["indicadores"]["precio"])) / sigma(m, k, horas)
    return round(min(100.0, 100 * math.erfc(d / math.sqrt(2))), 1)


def preparar(coin, i):
    try:
        cs = curvas(coin)
        motivo = None if cs else "Deribit no tiene opciones de esta moneda"
    except Exception:  # noqa: BLE001
        cs, motivo = None, "Deribit no respondió"
    p = {"fuente": "Deribit" if cs else "volatilidad histórica", "motivo": motivo, "curvas": cs,
         "vol_diaria_%": round(i["vol_7d_diaria_%"], 2)}
    m = {"indicadores": i, "probabilidades": p}
    precio = i["precio"]
    p["horizontes"] = {}
    for h in HORIZONTES:
        s = sigma(m, precio, h)
        p["horizontes"][str(h)] = {"sigma_%": round(s * 100, 2),
                                   "abajo_1s": precio * math.exp(-s), "arriba_1s": precio * math.exp(s),
                                   "abajo_2s": precio * math.exp(-2 * s), "arriba_2s": precio * math.exp(2 * s)}
    p["iv_anual_%"] = round(sigma(m, precio, 48) * math.sqrt(8760 / 48) * 100, 1)
    return p


def niveles(m):
    return [h[k] for h in (m.get("probabilidades") or {}).get("horizontes", {}).values()
            for k in ("abajo_1s", "arriba_1s", "abajo_2s", "arriba_2s")]


def horas(txt):
    """'48-72 h' → 72; '3 días' → 72; '1 semana' → 168. Entre 6 y 168."""
    nums = [float(x) for x in re.findall(r"\d+", str(txt))]
    if re.search(r"semana", str(txt), re.I):
        return 168
    h = max(nums) if nums else 24
    if re.search(r"d[ií]a", str(txt), re.I):
        h *= 24
    return max(6, min(168, h))


def del_grid(g, m):
    """Probabilidades de los niveles del grid durante la duración recomendada."""
    h = horas(g["duracion"])
    inf, sup = tocar(m, g["inferior"], h), tocar(m, g["superior"], h)
    return {"horas": int(h), "fuente": m["probabilidades"]["fuente"], "tocar_inferior": inf, "tocar_superior": sup,
            "tocar_sl": tocar(m, g["stop_loss"], h),
            "tocar_tp": tocar(m, g["take_profit"], h) if g.get("take_profit") else None,
            # piso: resta las dos puntas como si nunca coincidieran
            "quedarse_minimo": round(max(0.0, 100 - inf - sup), 1)}
