"""Datos y propuesta base para la pestaña Grids (monedas en config.yaml → grids). Todo se calcula acá, sin Claude.

Endpoints verificados el 2026-11-24 (Binance público, sin API key): BTC, HYPE, ZEC y NEAR existen en spot y en futuros.
El 2026-11-26 se verificó NEARUSDT en klines (1h/1w), depth, premiumIndex, openInterestHist y los 3 ratios long/short.
Si Binance no tiene un dato de una moneda, se usa Hyperliquid como respaldo y la tarjeta lo aclara.
Binance solo entrega una parte del libro (BTC: ±2-3 % del precio), así que cada tarjeta muestra qué cobertura tuvo.
"""
import math
import re
import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

from src import grids_prob

# En GitHub Actions (servidores de EE. UU.) api.binance.com da 451: se usa el espejo data-api.binance.vision
SPOT = os.getenv("BINANCE_SPOT_URL", "https://api.binance.com/api/v3")
FUT = "https://fapi.binance.com"
HL = "https://api.hyperliquid.xyz/info"
T = 20
FUT_BLOQUEADO = {"si": False}  # se marca en _ticks si Binance futuros no responde
# Monedas: config.yaml → grids.monedas (lista) y grids.info (nombre, sector, apalancamiento máximo por moneda).
# Una moneda sin datos en grids.info se trata como altcoin volátil: nombre = símbolo, máximo 2x.
MONEDAS_DEFECTO = ["BTC", "HYPE", "ZEC", "NEAR"]
LEV_DEFECTO = 2
INFO = {}  # se llena en configurar()
COMISION = {"SPOT": 0.001, "FUTURES": 0.0005}  # por lado
TIPOS = ("SPOT", "FUTURES_NEUTRAL", "FUTURES_LONG", "FUTURES_SHORT")
MIN_VELAS_4H = 220  # para la mediana de 30 días del ancho de Bollinger
GRIDS_MIN, GRIDS_MAX = 10, 150
SEMANA_MS = 7 * 86_400_000
SEMANAS_PROM = 8
MESES = "ene feb mar abr may jun jul ago sep oct nov dic".split()
PROB_1S = 68  # % aproximado de quedar dentro de ±1 desvío


def configurar(cfg):
    """Lista de monedas de Grids según config.yaml; deja en INFO nombre, sector y apalancamiento máximo."""
    g = (cfg or {}).get("grids") or {}
    monedas = [str(c).upper() for c in (g.get("monedas") or MONEDAS_DEFECTO)]
    INFO.clear()
    for c in monedas:
        x = (g.get("info") or {}).get(c) or {}
        INFO[c] = {"nombre": x.get("nombre") or c, "sector": x.get("sector"),
                   "lev_max": max(1, min(3, int(x.get("lev_max") or LEV_DEFECTO)))}
    return monedas


def lev_max(coin):
    return (INFO.get(coin) or {}).get("lev_max", LEV_DEFECTO)


def _get(url, **p):
    r = requests.get(url, params=p, timeout=T)
    r.raise_for_status()
    return r.json()


def _suave(fn, *a):
    """Corre fn; si falla devuelve None (dato opcional)."""
    try:
        return fn(*a)
    except Exception:  # noqa: BLE001
        return None


# ---------- Velas ----------
def _binance(url, sym, intervalo, limite=500):
    df = pd.DataFrame(_get(url, symbol=sym, interval=intervalo, limit=limite)).iloc[:, :6]
    df.columns = list("tohlcv")
    return df.astype(float)


def _hyperliquid(coin, intervalo, limite=500):
    ms = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000, "1w": SEMANA_MS}[intervalo]
    fin = int(time.time() * 1000)
    r = requests.post(HL, timeout=T, json={"type": "candleSnapshot", "req": {
        "coin": coin, "interval": intervalo, "startTime": fin - limite * ms, "endTime": fin}})
    r.raise_for_status()
    return pd.DataFrame(r.json())[list("tohlcv")].astype(float)


def velas(coin):
    """(velas por intervalo, nombre de la fuente). Spot → futuros → Hyperliquid, según haya historia suficiente."""
    sym = coin + "USDT"
    errores = []
    for nombre, fn in (("Binance spot", lambda i: _binance(f"{SPOT}/klines", sym, i)),
                       ("Binance futuros", lambda i: _binance(f"{FUT}/fapi/v1/klines", sym, i)),
                       ("Hyperliquid", lambda i: _hyperliquid(coin, i))):
        try:
            v = {i: fn(i) for i in ("1h", "4h", "1d")}
            if len(v["4h"]) < MIN_VELAS_4H or len(v["1d"]) < 30:
                raise ValueError("poca historia")
            return v, nombre
        except Exception as e:  # noqa: BLE001
            errores.append(f"{nombre}: {e}")
    raise RuntimeError(" | ".join(errores))


def _ticks(monedas):
    """Tick por símbolo, (spot, futuros). Vacío si falla."""
    out = {}
    syms = {c + "USDT" for c in monedas}
    # un solo pedido con todos los símbolos falla entero si alguno no existe en spot: se pide uno por uno
    spot = [x for c in monedas for x in ((_suave(lambda s=c: _get(f"{SPOT}/exchangeInfo", symbol=s + "USDT")) or {})
                                          .get("symbols", []))]
    fut = _suave(lambda: _get(f"{FUT}/fapi/v1/exchangeInfo"))
    for clave, simbolos in (("spot", spot), ("fut", (fut or {}).get("symbols", []))):
        for s in simbolos:
            if s["symbol"] in syms and s["status"] == "TRADING":
                for f in s["filters"]:
                    if f["filterType"] == "PRICE_FILTER":
                        out.setdefault(s["symbol"], {})[clave] = float(f["tickSize"])
    FUT_BLOQUEADO["si"] = fut is None
    if fut is None:  # Binance futuros bloqueado (ej.: GitHub Actions en EE. UU.): los futuros salen de Hyperliquid
        for coin, x in (_suave(_hl_universo) or {}).items():
            if coin in monedas:
                out.setdefault(coin + "USDT", {})["fut_hl"] = x["tick"]
    return out


def _hl_universo():
    """{coin: {tick, mark}} de los perpetuos de Hyperliquid (precio: 5 cifras significativas, 6 − szDecimals decimales)."""
    r = requests.post(HL, timeout=T, json={"type": "metaAndAssetCtxs"})
    r.raise_for_status()
    meta, ctx = r.json()
    out = {}
    for a, c in zip(meta["universe"], ctx):
        if a.get("isDelisted"):
            continue
        mark = float(c["markPx"] or 0)
        if mark <= 0:
            continue
        tick = max(10 ** -(6 - a["szDecimals"]), 10 ** (math.floor(math.log10(mark)) - 4))
        out[a["name"]] = {"tick": tick, "mark": mark}
    return out


# ---------- Indicadores ----------
def _wilder(s, n=14):
    return s.ewm(alpha=1 / n, adjust=False).mean()


def _tr(df):
    pc = df["c"].shift()
    return pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)


def atr(df, n=14):
    return float(_wilder(_tr(df), n).iloc[-1])


def adx(df, n=14):
    up, dn = df["h"].diff(), -df["l"].diff()
    mas = up.where((up > dn) & (up > 0), 0.0)
    menos = dn.where((dn > up) & (dn > 0), 0.0)
    a = _wilder(_tr(df), n)
    dip, dim = 100 * _wilder(mas, n) / a, 100 * _wilder(menos, n) / a
    dx = 100 * (dip - dim).abs() / (dip + dim).replace(0, np.nan)
    return float(_wilder(dx.fillna(0), n).iloc[-1])


def rsi(c, n=14):
    d = c.diff()
    g, p = _wilder(d.clip(lower=0), n), _wilder(-d.clip(upper=0), n)
    return float((100 - 100 / (1 + g / p)).iloc[-1])


def indicadores(v):
    # la última vela está en formación: se usa para el precio y los extremos, no para los indicadores
    h1, h4, d1 = (v[i].iloc[:-1].reset_index(drop=True) for i in ("1h", "4h", "1d"))
    todas_1h = v["1h"]
    precio = float(todas_1h["c"].iloc[-1])
    ret = np.log(h1["c"]).diff()
    media, desv = h4["c"].rolling(20).mean(), h4["c"].rolling(20).std(ddof=0)
    ancho = (4 * desv / media * 100).dropna()
    ema20, ema50 = (h4["c"].ewm(span=n, adjust=False).mean().iloc[-1] for n in (20, 50))
    ind = {
        "precio": precio, "var_24h_%": (precio / float(todas_1h["c"].iloc[-25]) - 1) * 100,
        "atr_1h": atr(h1), "atr_4h": atr(h4), "atr_1d": atr(d1),
        "vol_24h_%": float(ret.tail(24).std() * math.sqrt(24) * 100),
        "vol_7d_diaria_%": float(ret.tail(168).std() * math.sqrt(24) * 100),
        "adx_4h": adx(h4), "ema20_4h": float(ema20), "ema50_4h": float(ema50),
        "rsi_1h": rsi(h1["c"]), "rsi_4h": rsi(h4["c"]),
        "bb_sup_4h": float((media + 2 * desv).iloc[-1]), "bb_inf_4h": float((media - 2 * desv).iloc[-1]),
        "bb_ancho_%": float(ancho.iloc[-1]), "bb_ancho_mediana_30d_%": float(ancho.tail(180).median()),
        # diarios, para la proyección semanal
        "vol_30d_diaria_%": float(d1["c"].pct_change().tail(30).std() * 100),
        "ema20_1d": float(d1["c"].ewm(span=20, adjust=False).mean().iloc[-1]),
        "ema50_1d": float(d1["c"].ewm(span=50, adjust=False).mean().iloc[-1]),
        "adx_1d": adx(d1),
    }
    for n, et in ((24, "24h"), (72, "72h"), (168, "7d")):
        ind[f"min_{et}"] = float(todas_1h["l"].tail(n).min())
        ind[f"max_{et}"] = float(todas_1h["h"].tail(n).max())
    return ind


def regimen(i):
    if i["adx_4h"] < 20 and i["bb_ancho_%"] < i["bb_ancho_mediana_30d_%"]:
        return "lateral"
    if i["adx_4h"] > 25:
        return "tendencia_alcista" if i["ema20_4h"] > i["ema50_4h"] else "tendencia_bajista"
    return "transición"


# ---------- Semana anterior y proyección ----------
def velas_semana(coin):
    """(velas semanales, fuente). Las de Binance abren el lunes 00:00 UTC (domingo 21:00 en Montevideo)."""
    sym, mejor = coin + "USDT", (None, None)
    for nombre, fn in (("Binance spot", lambda: _binance(f"{SPOT}/klines", sym, "1w", 12)),
                       ("Binance futuros", lambda: _binance(f"{FUT}/fapi/v1/klines", sym, "1w", 12)),
                       ("Hyperliquid", lambda: _hyperliquid(coin, "1w", 12))):
        df = _suave(fn)
        if df is not None and len(df) >= SEMANAS_PROM + 2:  # 8 cerradas + la anterior + la que está en curso
            return df, nombre
        if df is not None and len(df) > len(mejor[0] if mejor[0] is not None else []):
            mejor = (df, nombre)
    return mejor


def _fechas(t_ms):
    a = datetime.fromtimestamp(t_ms / 1000, timezone.utc)
    b = a + timedelta(days=6)
    if a.month == b.month:
        return f"Lun {a.day} – Dom {b.day} {MESES[b.month - 1]}"
    return f"Lun {a.day} {MESES[a.month - 1]} – Dom {b.day} {MESES[b.month - 1]}"


def _stats(r):
    o, h, l, c = (float(r[k]) for k in "ohlc")
    return {"rango_%": (h - l) / l * 100, "subida_%": (h - o) / o * 100,
            "caida_%": (l - o) / o * 100, "cambio_%": (c - o) / o * 100}


def semana_anterior(w, precio):
    """Última semana cerrada (lunes a domingo), dónde está hoy el precio y los promedios de las últimas 8."""
    cerradas = w[w["t"] + SEMANA_MS <= time.time() * 1000].reset_index(drop=True)
    if len(cerradas) < 4:
        raise ValueError("pocas semanas cerradas")
    s = cerradas.iloc[-1]
    st = _stats(s)
    hist = [_stats(r) for _, r in cerradas.tail(SEMANAS_PROM).iterrows()]
    prom = {k: float(np.mean([x[k] for x in hist])) for k in ("rango_%", "subida_%", "caida_%")}
    h, l = float(s["h"]), float(s["l"])
    if precio > h:
        pos = {"estado": "arriba", "pct": (precio / h - 1) * 100}
    elif precio < l:
        pos = {"estado": "abajo", "pct": (precio / l - 1) * 100}
    else:
        pos = {"estado": "dentro", "pct": (precio - l) / (h - l) * 100}
    ratio = st["rango_%"] / prom["rango_%"] if prom["rango_%"] else 1
    recorte = .1 * (h - l)  # 10 % hacia adentro en cada borde
    return {
        "fechas": _fechas(s["t"]), "inicio_ms": int(s["t"]),
        "apertura": float(s["o"]), "cierre": float(s["c"]), "minimo": l, "maximo": h,
        **{k: round(v, 2) for k, v in st.items()},
        "posicion": {**pos, "pct": round(pos["pct"], 1)},
        "lateral": bool(abs(st["cambio_%"]) < .4 * st["rango_%"]),
        "recorte": [l + recorte, h - recorte],
        "semanas_prom": len(hist),
        "prom": {k: round(v, 2) for k, v in prom.items()},
        "mediana_rango_%": round(float(np.median([x["rango_%"] for x in hist])), 2),
        "comparacion": "más movida" if ratio > 1.1 else "más tranquila" if ratio < .9 else "normal",
    }


def sesgo_semanal(i, der):
    """(alcista | bajista | lateral, motivo) con EMA 20/50 diaria, ADX diario, funding y cambio de OI."""
    adx_d, e20, e50, p = i["adx_1d"], i["ema20_1d"], i["ema50_1d"], i["precio"]
    sube = e20 > e50
    alineado = p > e20 if sube else p < e20
    fund, oi = der.get("funding_%"), der.get("oi_var_24h_%")
    motivo = f"ADX diario {adx_d:.0f}, EMA20 {'>' if sube else '<'} EMA50, precio {'sobre' if p > e20 else 'bajo'} la EMA20"
    if adx_d < 20 or not alineado:
        return "lateral", motivo
    if adx_d <= 25 and not (oi is not None and oi > 0):
        return "lateral", motivo + ", tendencia débil sin suba de OI"
    if fund is not None and fund * (1 if sube else -1) > .05:
        return "lateral", motivo + f", funding cargado ({fund:+.3f} %)"
    return ("alcista" if sube else "bajista"), motivo + (f", OI 24 h {oi:+.1f} %" if oi is not None else "")


def proyeccion(i, sem, der, liq, dvol):
    """Rango probable de los próximos 7 días: promedio de histórica, volatilidad realizada e implícita (DVOL)."""
    precio = i["precio"]
    est = {}
    if sem:
        sub, cai = max(sem["prom"]["subida_%"], 0), max(-sem["prom"]["caida_%"], 0)
        arriba = sub / (sub + cai) if sub + cai else .5
        ancho = precio * sem["mediana_rango_%"] / 100
        est["historica"] = {"inferior": precio - ancho * (1 - arriba), "superior": precio + ancho * arriba}
    medio = precio * i["vol_30d_diaria_%"] / 100 * math.sqrt(7)
    est["realizada"] = {"inferior": precio - medio, "superior": precio + medio}
    if dvol:
        medio = precio * dvol / 100 * math.sqrt(7 / 365)
        est["implicita"] = {"inferior": precio - medio, "superior": precio + medio, "dvol": dvol}
    for e in est.values():
        e["mas_menos_%"] = round((e["superior"] - e["inferior"]) / 2 / precio * 100, 2)
    inf = float(np.mean([e["inferior"] for e in est.values()]))
    sup = float(np.mean([e["superior"] for e in est.values()]))
    sesgo, motivo = sesgo_semanal(i, der)
    corrimiento = {"alcista": .25, "bajista": -.25}.get(sesgo, 0) * (sup - inf) / 2
    inf, sup = inf + corrimiento, sup + corrimiento
    return {"inferior": inf, "superior": sup, "mas_menos_%": round((sup - inf) / 2 / precio * 100, 2),
            "sesgo": sesgo, "motivo_sesgo": motivo, "prob_%": PROB_1S, "estimaciones": est,
            "coincidencias": coincidencias(inf, sup, i, sem, liq)}


def coincidencias(inf, sup, i, sem, liq):
    """Niveles fuertes (muros, liquidaciones, mín./máx. de la semana anterior) cerca de cada borde proyectado."""
    tol = .3 * i["atr_1d"]
    nv = [("muro del libro", x["precio"]) for lado in ("arriba", "abajo") for x in (liq["muros"] or {}).get(lado, [])]
    nv += [("liquidaciones", x["precio"]) for lado in ("arriba", "abajo") for x in liq["liquidaciones"].get(lado, [])]
    if sem:
        nv += [("mínimo semana anterior", sem["minimo"]), ("máximo semana anterior", sem["maximo"])]
    return {nombre: [{"tipo": t, "precio": x} for t, x in nv if abs(x - borde) <= tol]
            for nombre, borde in (("inferior", inf), ("superior", sup))}


# ---------- Derivados ----------
def derivados(sym):
    """(resumen, lista de (t_ms, variación % de OI en esa hora)). Cada dato es opcional."""
    out = {}
    p = _suave(lambda: _get(f"{FUT}/fapi/v1/premiumIndex", symbol=sym))
    if p:
        out["mark"] = float(p["markPrice"])
        out["funding_%"] = float(p["lastFundingRate"]) * 100
    oi = _suave(lambda: _get(f"{FUT}/futures/data/openInterestHist", symbol=sym, period="1h", limit=73)) or []
    vals = [(int(x["timestamp"]), float(x["sumOpenInterest"])) for x in oi]
    cambios = {t: (b / a - 1) * 100 for (_, a), (t, b) in zip(vals, vals[1:]) if a}
    if len(vals) > 24:
        out["oi_var_24h_%"] = (vals[-1][1] / vals[-25][1] - 1) * 100
        out["oi_usd"] = float(oi[-1]["sumOpenInterestValue"])
    for clave, ruta, campo in (("ls_cuentas", "globalLongShortAccountRatio", "longShortRatio"),
                               ("ls_top", "topLongShortPositionRatio", "longShortRatio"),
                               ("taker_ratio", "takerlongshortRatio", "buySellRatio")):
        r = _suave(lambda ru=ruta: _get(f"{FUT}/futures/data/{ru}", symbol=sym, period="1h", limit=24))
        if r:
            out[clave] = float(r[-1][campo])
    out["fuente"] = "Binance futuros"
    if "funding_%" not in out:  # la moneda no está en futuros de Binance: respaldo en Hyperliquid
        hl = _suave(_hl_contexto, sym.removesuffix("USDT"))
        if hl:
            out.update(hl)
            out["fuente"] = "Hyperliquid"
    return out, cambios


def _hl_contexto(coin):
    """Funding (pasado a 8 h, como Binance), mark, OI, prima y volumen de Hyperliquid. Sin historia de OI ni ratios long/short."""
    r = requests.post(HL, timeout=T, json={"type": "metaAndAssetCtxs"})
    r.raise_for_status()
    meta, ctx = r.json()
    x = ctx[[a["name"] for a in meta["universe"]].index(coin)]
    out = {"mark": float(x["markPx"]), "funding_%": float(x["funding"]) * 8 * 100,
           "oi_usd": float(x["openInterest"]) * float(x["markPx"])}
    if x.get("premium") is not None:
        out["prima_%"] = float(x["premium"]) * 100
    if x.get("dayNtlVlm") is not None:
        out["volumen_24h_usd"] = float(x["dayNtlVlm"])
    hist = _suave(lambda: requests.post(HL, timeout=T, json={
        "type": "fundingHistory", "coin": coin, "startTime": int(time.time() * 1000) - 86_400_000}).json())
    if hist:
        out["funding_24h_prom_%"] = sum(float(h["fundingRate"]) for h in hist) / len(hist) * 8 * 100
    return out


def _hl_libro(coin, cifras=None):
    """Libro de Hyperliquid con el formato de Binance (20 niveles por lado; `cifras` agrupa el precio en menos cifras)."""
    body = {"type": "l2Book", "coin": coin}
    if cifras:
        body["nSigFigs"] = cifras
    r = requests.post(HL, timeout=T, json=body)
    r.raise_for_status()
    b, a = r.json()["levels"]
    return {"bids": [[x["px"], x["sz"]] for x in b], "asks": [[x["px"], x["sz"]] for x in a]}


def _hl_libros(coin):
    """Libro fino cerca del precio + libro agrupado (3 y 2 cifras) solo por fuera de lo que cubre el fino, sin contar dos veces."""
    libros, hasta = [], {"bids": None, "asks": None}
    for cifras in (None, 3, 2):
        lb = _suave(_hl_libro, coin, cifras)
        if not lb:
            continue
        for lado in ("bids", "asks"):
            if hasta[lado] is not None:
                lb[lado] = [x for x in lb[lado] if (float(x[0]) < hasta[lado] if lado == "bids" else float(x[0]) > hasta[lado])]
            if lb[lado]:
                hasta[lado] = float(lb[lado][-1][0])
        libros.append(lb)
    return libros


# ---------- Liquidez estimada ----------
def muros(sym, precio):
    """3 bandas (0,25 %) con más volumen en USD arriba y abajo, dentro de ±8 %, y la cobertura real del libro."""
    bandas, cubre_abajo, cubre_arriba = {}, 0.0, 0.0
    libros = [x for x in (_suave(lambda u=url, n=lim: _get(u, symbol=sym, limit=n))
                          for url, lim in ((f"{SPOT}/depth", 5000), (f"{FUT}/fapi/v1/depth", 1000))) if x]
    fuente = "Binance"
    if len(libros) == 1 and FUT_BLOQUEADO["si"]:  # sin libro de futuros de Binance: se suma el de Hyperliquid
        libros += _hl_libros(sym.removesuffix("USDT"))
        fuente = "Binance spot + Hyperliquid"
    if not libros:  # ni spot ni futuros de Binance: respaldo en Hyperliquid
        libros = _hl_libros(sym.removesuffix("USDT"))
        fuente = "Hyperliquid"
    for libro in libros:
        for lado in ("bids", "asks"):
            for px, q in libro[lado]:
                px, q = float(px), float(q)
                dist = (px / precio - 1) * 100
                if abs(dist) > 8:
                    break
                if lado == "bids":
                    cubre_abajo = max(cubre_abajo, -dist)
                else:
                    cubre_arriba = max(cubre_arriba, dist)
                k = (lado, math.floor(dist / 0.25))
                bandas[k] = bandas.get(k, 0) + px * q
    if not bandas:
        return None

    def top(lado):
        # la banda pegada al precio siempre es la más gruesa y no sirve como muro
        xs = [(k[1], usd) for k, usd in bandas.items() if k[0] == lado and abs((k[1] + .5) * .25) >= .25]
        xs.sort(key=lambda x: -x[1])
        return [{"precio": precio * (1 + (b + .5) * .25 / 100), "usd": round(u)} for b, u in xs[:3]]

    return {"arriba": top("asks"), "abajo": top("bids"), "fuente": fuente,
            "cobertura_%": {"abajo": round(cubre_abajo, 1), "arriba": round(cubre_arriba, 1)}}


def liquidaciones(h1, cambios_oi, precio):
    """Zonas donde se liquidarían posiciones 10x/25x/50x abiertas en los swings de las últimas 72 h (estimado)."""
    d = h1.tail(72).reset_index(drop=True)
    acum = {}
    for i in range(2, len(d) - 2):
        ventana = d.iloc[i - 2:i + 3]
        es_min, es_max = d["l"][i] == ventana["l"].min(), d["h"][i] == ventana["h"].max()
        if not (es_min or es_max):
            continue
        # el OI con marca t es el del comienzo de la hora: el cambio de ESTA vela aparece en t + 1 h
        sube_oi = max(0.0, cambios_oi.get(int(d["t"][i]) + 3_600_000, 0.0))
        peso = d["c"][i] * d["v"][i] * (1 + sube_oi)
        despues = d.iloc[i + 1:]
        for p in ([d["l"][i]] if es_min else []) + ([d["h"][i]] if es_max else []):
            for lev in (10, 25, 50):
                largo, corto = p * (1 - 1 / lev), p * (1 + 1 / lev)
                # si el precio ya pasó por ahí, esas posiciones ya se liquidaron
                if largo < precio and despues["l"].min() > largo:
                    k = ("abajo", math.floor((largo / precio - 1) * 200))
                    acum[k] = acum.get(k, 0) + peso
                if corto > precio and despues["h"].max() < corto:
                    k = ("arriba", math.floor((corto / precio - 1) * 200))
                    acum[k] = acum.get(k, 0) + peso
    out = {}
    for lado in ("arriba", "abajo"):
        xs = sorted(((k[1], w) for k, w in acum.items() if k[0] == lado), key=lambda x: -x[1])[:3]
        total = sum(w for k, w in acum.items() if k[0] == lado) or 1
        out[lado] = [{"precio": precio * (1 + (b + .5) / 200), "peso_%": round(w / total * 100)} for b, w in xs]
    return out


# ---------- Propuesta base ----------
def redondear(x, tick):
    return None if x is None else round(round(x / tick) * tick, 8)


def n_grids(inf, sup, precio, paso, modo):
    n = math.log(sup / inf) / math.log(1 + paso) if modo == "geométrico" else (sup - inf) / (precio * paso)
    return max(GRIDS_MIN, min(GRIDS_MAX, round(n)))


def niveles(inf, sup, n, modo):
    if modo == "geométrico":
        return [inf * (sup / inf) ** (i / n) for i in range(n + 1)]
    return [inf + (sup - inf) * i / n for i in range(n + 1)]


def neta_por_grid(inf, sup, n, modo, tipo):
    """Ganancia neta % por grid (mínima, máxima), descontada la comisión de compra y venta."""
    com = 2 * COMISION["SPOT" if tipo == "SPOT" else "FUTURES"] * 100
    ls = niveles(inf, sup, n, modo)
    b = [(y / x - 1) * 100 for x, y in zip(ls, ls[1:])]
    return round(min(b) - com, 3), round(max(b) - com, 3)


def perdida_max(g, precio):
    """Pérdida estimada (% del capital) si el precio va directo al stop, sin contar ganancias de grids ni comisiones.

    Supone capital repartido en partes iguales entre los grids. Long/Spot arranca comprado en los grids de arriba;
    Short, vendido en los de abajo; Neutral arranca sin posición y puede perder para los dos lados.
    """
    ls = niveles(g["inferior"], g["superior"], g["grids"], g["modo"])
    lev = int(str(g["apalancamiento"]).rstrip("x"))
    n = g["grids"]

    def comprado(stop, arranca):
        return sum(1 - stop / (x if x < precio else precio) for x in ls[:-1] if x < precio or arranca)

    def vendido(stop, arranca):
        return sum(stop / (x if x > precio else precio) - 1 for x in ls[1:] if x > precio or arranca)

    if g["tipo"] == "FUTURES_SHORT":
        p = vendido(g["stop_loss"], True)
    elif g["tipo"] == "FUTURES_NEUTRAL":
        p = comprado(g["stop_loss"], False)
        if g.get("take_profit"):
            p = max(p, vendido(g["take_profit"], False))
    else:
        p = comprado(g["stop_loss"], True)
    return round(max(0, p) / n * lev * 100, 1)


def candidatos(i, liq):
    """Niveles reales de los datos: muros, soportes/resistencias y zonas de liquidación."""
    sr = [i[f"{a}_{b}"] for a in ("min", "max") for b in ("24h", "72h", "7d")]
    m = [x["precio"] for lado in ("arriba", "abajo") for x in (liq["muros"] or {}).get(lado, [])]
    z = [x["precio"] for lado in ("arriba", "abajo") for x in liq["liquidaciones"].get(lado, [])]
    # mín./máx. de la semana anterior: sirven de soporte/resistencia para el stop, no para ajustar los bordes
    z += liq.get("semana") or []
    return sr, m, z


def stops(inf, sup, i, liq, tipo):
    """(SL, TP) según el tipo. El SL va detrás de la zona fuerte más cercana fuera del rango, si está a ≤ 1 ATR diario."""
    sr, m, z = candidatos(i, liq)
    a4, ad = i["atr_4h"], i["atr_1d"]
    abajo, arriba = inf - .5 * a4, sup + .5 * a4
    zonas_b = [x for x in sr + m + z if inf - ad <= x < inf]
    zonas_a = [x for x in sr + m + z if sup < x <= sup + ad]
    sl_abajo = min(abajo, max(zonas_b) - .1 * a4) if zonas_b else abajo
    sl_arriba = max(arriba, min(zonas_a) + .1 * a4) if zonas_a else arriba
    if tipo == "FUTURES_SHORT":
        return sl_arriba, abajo
    return sl_abajo, (sl_arriba if tipo == "FUTURES_NEUTRAL" else arriba)


def paso_grid(i):
    return max(.004, min(.012, .35 * i["atr_1h"] / i["precio"]))


def ajustar_rango(inf, sup, i, liq, tipo, sem):
    """Lleva el rango a los muros cercanos, lo combina con la semana anterior y asegura la ganancia mínima por grid."""
    precio, ad = i["precio"], i["atr_1d"]
    sr, m, _ = candidatos(i, liq)
    margen = .1 * i["atr_1h"]  # apenas adentro del muro, no encima
    cerca = [x for x in sr + m if abs(x - inf) <= .5 * ad and x < precio]
    if cerca:
        inf = min(cerca, key=lambda x: abs(x - inf)) + margen
    cerca = [x for x in sr + m if abs(x - sup) <= .5 * ad and x > precio]
    if cerca:
        sup = min(cerca, key=lambda x: abs(x - sup)) - margen
    inf = max(inf, precio * .05)
    com = COMISION["SPOT" if tipo == "SPOT" else "FUTURES"]
    minimo = 2 * com * 10
    # semana anterior lateral y el precio adentro: el rango no se sale de ella (recortada 10 % por borde),
    # siempre que entren 10 grids con el paso de siempre. Si el precio la rompió, no se usa como borde.
    if sem and sem["posicion"]["estado"] == "dentro" and sem["lateral"]:
        ni, ns = max(inf, sem["recorte"][0]), min(sup, sem["recorte"][1])
        # y el precio no queda pegado a un borde (fuera del 10-90 % del rango nuevo)
        if ns / ni - 1 >= max(minimo, GRIDS_MIN * paso_grid(i)) and .1 <= (precio - ni) / (ns - ni) <= .9:
            inf, sup = ni, ns
    if sup / inf - 1 < minimo:
        inf, sup = precio * (1 - minimo / 2), precio * (1 + minimo / 2)
    return inf, sup


def propuesta(coin, i, liq, reg, tipo, tick, prob=None, sem=None):
    """Grid diario (24-72 h)."""
    precio, ad = i["precio"], i["atr_1d"]
    k = {"lateral": 1.5, "transición": 2.0}.get(reg, 2.5)
    inf, sup = precio - k * ad, precio + k * ad
    if prob:
        # factor probabilidad: promedia el ancho por ATR con 2 desvíos de la volatilidad esperada en la duración del grid
        h = prob["horizontes"]["72" if reg == "lateral" else "24"]
        inf, sup = (inf + h["abajo_2s"]) / 2, (sup + h["arriba_2s"]) / 2
    inf, sup = ajustar_rango(inf, sup, i, liq, tipo, sem)
    modo = "geométrico" if sup / inf - 1 > .08 else "aritmético"
    sl, tp = stops(inf, sup, i, liq, tipo)
    inf, sup, sl, tp = (redondear(x, tick) for x in (inf, sup, sl, tp))
    lev = 1 if tipo == "SPOT" else {"lateral": lev_max(coin), "transición": lev_max(coin) - 1}.get(reg, 1)
    dur = {"lateral": "48-72 h", "transición": "24 h"}.get(reg, "12-24 h")
    return {"tipo": tipo, "apalancamiento": f"{lev}x", "inferior": inf, "superior": sup,
            "grids": n_grids(inf, sup, precio, paso_grid(i), modo), "modo": modo,
            "stop_loss": sl, "take_profit": tp, "duracion": dur,
            "cerrar_si": "Cierra una vela de 4 h fuera del rango, o el funding supera ±0,05 %"}


def stops_semanal(inf, sup, i, sem, tipo):
    """SL = borde − 0,5 ATR diario, o detrás de la semana anterior si queda más lejos.

    Si el precio rompió la semana anterior, el borde roto es la referencia (soporte si rompió arriba,
    resistencia si rompió abajo); si no, el mínimo (o el máximo, en SHORT).
    """
    ad, a4 = i["atr_1d"], i["atr_4h"]
    abajo, arriba = inf - .5 * ad, sup + .5 * ad
    if sem:
        estado = sem["posicion"]["estado"]
        ref_b = sem["maximo"] if estado == "arriba" else sem["minimo"]
        ref_a = sem["minimo"] if estado == "abajo" else sem["maximo"]
        if ref_b < inf:
            abajo = min(abajo, ref_b - .1 * a4)
        if ref_a > sup:
            arriba = max(arriba, ref_a + .1 * a4)
    if tipo == "FUTURES_SHORT":
        return arriba, inf - .5 * ad
    return abajo, (arriba if tipo == "FUTURES_NEUTRAL" else sup + .5 * ad)


def propuesta_semanal(coin, i, liq, reg, tipo, tick, proy, sem):
    """Grid semanal (7 días): rango proyectado ajustado a liquidez."""
    if not proy:
        return None
    precio = i["precio"]
    inf, sup = ajustar_rango(proy["inferior"], proy["superior"], i, liq, tipo, sem)
    modo = "geométrico" if sup / inf - 1 > .08 else "aritmético"
    sl, tp = stops_semanal(inf, sup, i, sem, tipo)
    inf, sup, sl, tp = (redondear(x, tick) for x in (inf, sup, sl, tp))
    # 7 días es más exposición: un escalón menos de apalancamiento que el diario
    lev = 1 if tipo == "SPOT" or reg != "lateral" else max(1, lev_max(coin) - 1)
    return {"tipo": tipo, "apalancamiento": f"{lev}x", "inferior": inf, "superior": sup,
            "grids": n_grids(inf, sup, precio, paso_grid(i), modo), "modo": modo,
            "stop_loss": sl, "take_profit": tp, "duracion": "7 días",
            "cerrar_si": "Cierra una vela diaria fuera del rango, o el funding supera ±0,05 %"}


def tipo_base(reg, hay_spot):
    if reg == "tendencia_alcista":
        return "FUTURES_LONG"
    if reg == "tendencia_bajista":
        return "FUTURES_SHORT"
    return "SPOT" if reg == "transición" and hay_spot else "FUTURES_NEUTRAL"


def moneda(coin, ticks):
    sym = coin + "USDT"
    v, fuente = velas(coin)
    i = indicadores(v)
    der, cambios = derivados(sym)
    h1 = v["1h"]
    if fuente == "Binance spot":  # el volumen de futuros pesa mejor las liquidaciones (Binance; si no, Hyperliquid)
        h1 = next((x for x in [_suave(_binance, f"{FUT}/fapi/v1/klines", sym, "1h"),
                               _suave(_hyperliquid, coin, "1h")] if x is not None), h1)
    liq = {"muros": _suave(muros, sym, i["precio"]), "liquidaciones": liquidaciones(h1, cambios, i["precio"])}
    from src import grids_extra as gx  # import tardío: grids_extra importa este módulo
    perfil = _suave(gx.perfil_volumen, v["1h"])
    vwap = _suave(gx.vwap_semanal, v["1h"])
    tk = dict(ticks.get(sym, {}))
    futuros_en = "Binance" if "fut" in tk else ("Hyperliquid" if "fut_hl" in tk else None)
    if "fut_hl" in tk:
        tk["fut"] = tk.pop("fut_hl")
    mercados = {"spot": "spot" in tk, "futuros": "fut" in tk, "futuros_en": futuros_en}
    if not tk:  # no se pudo consultar: no se afirma nada y se asume el tick según el precio
        mercados = {"spot": None, "futuros": None, "futuros_en": None}
    tick = max(tk.values()) if tk else 10 ** (math.floor(math.log10(i["precio"])) - 4)
    reg = regimen(i)
    tipos = [t for t in TIPOS if mercados["spot" if t == "SPOT" else "futuros"] is not False]
    if not tipos:
        raise RuntimeError("el par no está activo en Binance")
    prob = grids_prob.preparar(coin, i)
    base = tipo_base(reg, mercados["spot"] is not False)

    w, fuente_w = velas_semana(coin)
    sem = _suave(semana_anterior, w, i["precio"]) if w is not None else None
    if sem:
        sem["fuente"] = fuente_w
        liq["semana"] = [sem["minimo"], sem["maximo"]]
    dvol = _suave(grids_prob.dvol, coin)
    proy = _suave(proyeccion, i, sem, der, liq, dvol)
    semanal = {t: propuesta_semanal(coin, i, liq, reg, t, tick, proy, sem) for t in tipos} if proy else {}
    info = INFO.get(coin) or {"nombre": coin, "sector": None, "lev_max": LEV_DEFECTO}
    # de dónde salió cada dato (se muestra en la tarjeta; "respaldo" = Binance no lo tenía)
    fuentes = {"velas": fuente, "semana": sem["fuente"] if sem else "sin dato",
               "derivados": der.get("fuente") if len(der) > 1 else "sin dato",
               "libro": (liq["muros"] or {}).get("fuente", "sin dato"),
               "volatilidad_implicita": "Deribit DVOL" if dvol else "sin volatilidad implícita"}
    return {"nombre": info["nombre"], "sector": info["sector"], "lev_max": info["lev_max"],
            "fuente": fuente, "fuentes": fuentes, "mercados": mercados, "tick": tick,
            "indicadores": {k: round(x, 6) for k, x in i.items()},
            "regimen": reg, "derivados": {k: round(x, 5) for k, x in der.items() if k != "fuente"},
            "liquidez": liq,
            "tipo_base": base if base in tipos else tipos[0],
            "propuestas": {t: propuesta(coin, i, liq, reg, t, tick, prob, sem) for t in tipos},
            "propuestas_semanal": semanal,
            "semana": sem, "proyeccion": proy, "probabilidades": prob,
            "perfil_volumen": perfil, "vwap": vwap}


# ---------- Contexto ----------
def macro(cfg, tz):
    """Eventos de alto impacto de hoy (con hora) y feriado bancario de EE. UU., del calendario de ForexFactory."""
    c = cfg.get("calendario", {})
    r = requests.get(c["url"], headers={"User-Agent": "Mozilla/5.0 (RadarMacro)"}, timeout=T)
    r.raise_for_status()
    zona = ZoneInfo(tz)
    ahora = datetime.now(zona)
    hoy_ny = datetime.now(ZoneInfo("America/New_York")).date()
    ev, feriado = [], False
    for e in r.json():
        f = datetime.fromisoformat(e["date"])
        if e.get("impact") == "Holiday" and e.get("country") == "USD" and f.date() == hoy_ny:
            feriado = True
        f = f.astimezone(zona)
        if e.get("impact") == "High" and f.date() == ahora.date() and e.get("country") in (c.get("paises") or [e.get("country")]):
            ev.append({"hora": f.strftime("%H:%M"), "pais": e["country"], "evento": e["title"],
                       "consenso": e.get("forecast") or "—", "previo": e.get("previous") or "—", "ya_paso": f < ahora})
    return {"eventos": sorted(ev, key=lambda x: x["hora"]), "feriado_eeuu": feriado}


def sectores(cfg, monedas, titulares=()):
    """Por cada sector de las monedas (config.yaml → sectores): ánimo 24 h en CoinGecko y titulares de hoy."""
    conf = (cfg or {}).get("sectores") or ((cfg or {}).get("grids") or {}).get("sectores") or {}
    usados = {INFO[c]["sector"] for c in monedas if INFO[c].get("sector") in conf}
    if not usados:
        return {}
    cats = {x["id"]: x for x in (_suave(lambda: _get("https://api.coingecko.com/api/v3/coins/categories")) or [])}
    out = {}
    for s in sorted(usados):
        c = conf[s]
        cat = cats.get(c.get("coingecko"))
        # palabra entera; las que están en mayúsculas (AI, IA, NEAR) se respetan tal cual, para no agarrar "near"
        pats = [re.compile(rf"\b{re.escape(p)}\b", 0 if p.isupper() else re.I) for p in c.get("palabras") or []]
        tit = [t for t in titulares if any(p.search(t) for p in pats)]
        out[s] = {"monedas": [m for m in monedas if INFO[m].get("sector") == s],
                  "categoria": cat["name"] if cat else None,
                  "cambio_24h_%": round(cat["market_cap_change_24h"], 2) if cat and cat.get("market_cap_change_24h") is not None else None,
                  "principales": (cat or {}).get("top_3_coins_id"),
                  "titulares_hoy": tit[:12]}
    return out


def apertura_ny(tz):
    ny = datetime.now(ZoneInfo("America/New_York"))
    if ny.weekday() >= 5:
        return None
    return ny.replace(hour=9, minute=30, second=0).astimezone(ZoneInfo(tz)).strftime("%H:%M")


def recolectar(cfg, tz, titulares=()):
    """`titulares`: los de hoy de la pestaña Noticias, para el contexto de sector."""
    from src import cripto_datos
    monedas = configurar(cfg)
    ticks = _suave(_ticks, monedas) or {}
    d = {"monedas": {}, "apertura_ny": apertura_ny(tz), "macro": _suave(macro, cfg, tz),
         "fear_greed": _suave(cripto_datos.fear_greed), "sectores": _suave(sectores, cfg, monedas, titulares) or {}}
    for coin in monedas:
        try:
            d["monedas"][coin] = moneda(coin, ticks)
        except Exception as e:  # noqa: BLE001
            d["monedas"][coin] = {"nombre": INFO[coin]["nombre"], "error": str(e)[:300]}
    return d
