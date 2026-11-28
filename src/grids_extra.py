"""Extras de la pestaña Grids: perfil de volumen, VWAP semanal, cono de probabilidad, liquidación y backtest.

Todo gratis: velas de Binance spot (o data-api.binance.vision en la nube) y, si no, Hyperliquid.
"""
import math
import time

import numpy as np
import pandas as pd
import requests

from src import grids_datos as gd

DIAS_BACKTEST = 30
MANT_MARGEN = 0.005          # margen de mantenimiento aproximado (Binance, posiciones chicas)
_CACHE_15M = {}              # velas de 15 min por moneda: se usan en el backtest y no se guardan en el JSON


# ---------- Perfil de volumen ----------
def perfil_volumen(h1, dias=20, bins=48):
    """Volumen repartido por precio (velas de 1 h de los últimos `dias`): POC, zona de valor (70 %) e histograma."""
    df = h1.tail(dias * 24)
    lo, hi = float(df["l"].min()), float(df["h"].max())
    if not hi > lo:
        return None
    bordes = np.linspace(lo, hi, bins + 1)
    vol = np.zeros(bins)
    for l, h, v in zip(df["l"], df["h"], df["v"] * (df["h"] + df["l"]) / 2):  # volumen en USD
        a = max(0, int(np.searchsorted(bordes, l, "right")) - 1)
        b = min(bins - 1, int(np.searchsorted(bordes, h, "right")) - 1)
        vol[a:b + 1] += v / (b - a + 1)
    centro = (bordes[:-1] + bordes[1:]) / 2
    poc = int(vol.argmax())
    # zona de valor: se expande desde el POC hacia el lado con más volumen hasta juntar el 70 %
    a = b = poc
    total, meta = vol[poc], vol.sum() * .70
    while total < meta and (a > 0 or b < bins - 1):
        abajo = vol[a - 1] if a > 0 else -1
        arriba = vol[b + 1] if b < bins - 1 else -1
        if arriba >= abajo:
            b += 1
            total += vol[b]
        else:
            a -= 1
            total += vol[a]
    return {"dias": dias, "poc": float(centro[poc]), "vah": float(bordes[b + 1]), "val": float(bordes[a]),
            "bins": [{"precio": float(c), "vol": round(float(x / vol.max()), 3)} for c, x in zip(centro, vol)]}


# ---------- VWAP semanal ----------
def vwap_semanal(h1):
    """VWAP anclado al lunes 00:00 UTC de esta semana, con bandas de ±1 y ±2 desvíos ponderados por volumen."""
    ahora = pd.Timestamp.now(tz="UTC")
    lunes = (ahora - pd.Timedelta(days=ahora.weekday())).normalize()
    df = h1[h1["t"] >= lunes.value // 1_000_000]
    if len(df) < 6:  # lunes temprano: se usa la semana anterior completa
        lunes -= pd.Timedelta(days=7)
        df = h1[h1["t"] >= lunes.value // 1_000_000]
    tp = (df["h"] + df["l"] + df["c"]) / 3
    v = df["v"]
    if v.sum() <= 0:
        return None
    vwap = float((tp * v).sum() / v.sum())
    sd = float(math.sqrt(((tp - vwap) ** 2 * v).sum() / v.sum()))
    return {"vwap": vwap, "desvio": sd, "desde": lunes.strftime("%d/%m"),
            "b1_inf": vwap - sd, "b1_sup": vwap + sd, "b2_inf": vwap - 2 * sd, "b2_sup": vwap + 2 * sd}


# ---------- Cono de probabilidad ----------
def cono(m):
    """Rangos de ±1σ (≈68 %) y ±2σ (≈95 %) a 24 h y 72 h, de la volatilidad implícita (Deribit) o histórica."""
    hs = (m.get("probabilidades") or {}).get("horizontes") or {}
    return {h: {k: hs[h][k] for k in ("abajo_1s", "arriba_1s", "abajo_2s", "arriba_2s", "sigma_%")}
            for h in ("24", "72") if h in hs}


# ---------- Liquidación ----------
def apalancamiento(g):
    try:
        return max(1.0, float(str(g.get("apalancamiento", "1x")).lower().replace("x", "")))
    except ValueError:
        return 1.0


def liquidacion(g, precio):
    """Precio de liquidación aproximado del grid de futuros si el precio recorre todo el rango en contra.

    Supone el peor caso: todas las órdenes del lado perdedor se llenan y el capital entero queda como margen.
    Long/neutral: precio promedio de las compras entre el inferior y el precio, menos (1/apalancamiento − mantenimiento).
    Short: al revés, hacia arriba. Spot no se liquida.
    """
    if g["tipo"] == "SPOT":
        return None
    lev = apalancamiento(g)
    niv = gd.niveles(g["inferior"], g["superior"], int(g["grids"]), g["modo"])
    if g["tipo"] == "FUTURES_SHORT":
        lado = [x for x in niv if x > precio] or [g["superior"]]
        return float(np.mean(lado)) * (1 + 1 / lev - MANT_MARGEN)
    lado = [x for x in niv if x < precio] or [g["inferior"]]
    return float(np.mean(lado)) * (1 - 1 / lev + MANT_MARGEN)


# ---------- Backtest ----------
def velas_15m(coin, dias=DIAS_BACKTEST + 4):
    """Velas de 15 min (Binance spot o espejo; si no, Hyperliquid). Se guardan en memoria para esta corrida."""
    if coin in _CACHE_15M:
        return _CACHE_15M[coin]
    fin = int(time.time() * 1000)
    ini = fin - dias * 86_400_000
    df = None
    try:
        partes, desde = [], ini
        while desde < fin:
            r = gd._get(f"{gd.SPOT}/klines", symbol=coin + "USDT", interval="15m", startTime=desde, limit=1000)
            if not r:
                break
            partes += r
            desde = int(r[-1][0]) + 900_000
            if len(r) < 1000:
                break
        if len(partes) > 500:
            df = pd.DataFrame(partes).iloc[:, :6]
            df.columns = list("tohlcv")
            df = df.astype(float)
    except Exception:  # noqa: BLE001
        df = None
    if df is None:
        try:
            r = requests.post(gd.HL, timeout=gd.T, json={"type": "candleSnapshot", "req": {
                "coin": coin, "interval": "15m", "startTime": ini, "endTime": fin}})
            r.raise_for_status()
            df = pd.DataFrame(r.json())[list("tohlcv")].astype(float)
        except Exception:  # noqa: BLE001
            df = None
    _CACHE_15M[coin] = df
    return df


def _simular(c, rel, sl_rel, tp_rel, corto, com):
    """Una ventana. c: array (n, 4) o,h,l,c; rel: niveles relativos al precio inicial. Devuelve (neta %, llenados, salida)."""
    p0 = c[0, 0]
    niv = rel * p0
    sl, tp = sl_rel * p0, (tp_rel * p0 if tp_rel else None)
    n = len(niv) - 1
    peso = 1 / n                                    # capital repartido parejo entre los tramos
    # tramo i (entre niv[i] y niv[i+1]): long = "tengo" moneda comprada esperando vender en niv[i+1]
    if corto:
        tengo = [niv[i + 1] < p0 for i in range(n)]  # short: vendido en los tramos por debajo del precio
        entrada = [p0 if t else None for t in tengo]
    else:
        tengo = [niv[i] > p0 for i in range(n)]      # long/spot/neutral: comprado en los tramos por encima
        entrada = [p0 if t else None for t in tengo]
    hechas, llenados, salida, fin = 0.0, 0, "fin", c[-1, 3]

    def mover(a, b):
        nonlocal hechas, llenados
        if b > a:   # sube: cruza niveles hacia arriba
            for i in range(n):
                if a < niv[i + 1] <= b and tengo[i] and not corto:
                    hechas += (niv[i + 1] / entrada[i] - 1) * peso - 2 * com * peso
                    tengo[i], entrada[i] = False, None
                    llenados += 1
                if a < niv[i + 1] <= b and not tengo[i] and corto:
                    tengo[i], entrada[i] = True, niv[i + 1]
        else:       # baja
            for i in range(n):
                if b <= niv[i] < a and not tengo[i] and not corto:
                    tengo[i], entrada[i] = True, niv[i]
                if b <= niv[i] < a and tengo[i] and corto:
                    hechas += (entrada[i] / niv[i] - 1) * peso - 2 * com * peso
                    tengo[i], entrada[i] = False, None
                    llenados += 1

    for o, h, l, cl in c:
        camino = (o, l, h, cl) if cl >= o else (o, h, l, cl)
        cortado = False
        for a, b in zip(camino, camino[1:]):
            # stops: si el tramo los toca, se cierra todo ahí
            if not corto and b < a and b <= sl:
                mover(a, sl)
                fin, salida, cortado = sl, "stop", True
                break
            if corto and b > a and b >= sl:
                mover(a, sl)
                fin, salida, cortado = sl, "stop", True
                break
            if tp and not corto and b > a and b >= tp:
                mover(a, tp)
                fin, salida, cortado = tp, "tp", True
                break
            if tp and corto and b < a and b <= tp:
                mover(a, tp)
                fin, salida, cortado = tp, "tp", True
                break
            mover(a, b)
        if cortado:
            break
    abierto = sum(((fin / entrada[i] - 1) if not corto else (entrada[i] / fin - 1)) * peso
                  for i in range(n) if tengo[i])
    return (hechas + abierto - (com * peso * sum(tengo))) * 100, llenados, salida


def backtest(g, m, coin, horas):
    """Simula el grid (mismos % de distancia al precio) arrancando cada 12 h de los últimos 30 días.

    No es el futuro: dice cómo le habría ido a esta misma estructura en el último mes.
    """
    df = velas_15m(coin)
    if df is None or len(df) < 400:
        return None
    precio = m["indicadores"]["precio"]
    corto = g["tipo"] == "FUTURES_SHORT"
    com = gd.COMISION["SPOT" if g["tipo"] == "SPOT" else "FUTURES"]
    c = df[["o", "h", "l", "c"]].to_numpy()
    largo = max(4, int(horas * 4))
    inicios = range(0, len(c) - largo, 48)  # cada 12 h

    def correr(n_grids):
        rel = np.array(gd.niveles(g["inferior"], g["superior"], n_grids, g["modo"])) / precio
        sl_rel = g["stop_loss"] / precio
        tp_rel = g["take_profit"] / precio if g.get("take_profit") else None
        res = [_simular(c[k:k + largo], rel, sl_rel, tp_rel, corto, com) for k in inicios]
        if not res:
            return None
        netas = np.array([r[0] for r in res])
        return {"ventanas": len(res), "neta_prom_%": round(float(netas.mean()), 2),
                "neta_mediana_%": round(float(np.median(netas)), 2),
                "ganadoras_%": round(float((netas > 0).mean() * 100), 1),
                "peor_%": round(float(netas.min()), 2), "mejor_%": round(float(netas.max()), 2),
                "stop_%": round(sum(r[2] == "stop" for r in res) / len(res) * 100, 1),
                "tp_%": round(sum(r[2] == "tp" for r in res) / len(res) * 100, 1),
                "llenados_dia": round(float(np.mean([r[1] for r in res])) / (horas / 24), 1)}

    base = correr(int(g["grids"]))
    if not base:
        return None
    # separación óptima: probar menos y más grids (siempre con paso neto positivo)
    probados = []
    for f in (.6, .8, 1.25, 1.5):
        n = int(round(int(g["grids"]) / f))
        if gd.GRIDS_MIN <= n <= gd.GRIDS_MAX and n != int(g["grids"]) and \
                gd.neta_por_grid(g["inferior"], g["superior"], n, g["modo"], g["tipo"])[0] > 0:
            r = correr(n)
            if r:
                probados.append((n, r))
    mejor = max([(int(g["grids"]), base)] + probados, key=lambda x: x[1]["neta_prom_%"])
    base["horas"] = int(horas)
    base["dias"] = DIAS_BACKTEST
    base["ganancia_dia_%"] = round(base["neta_prom_%"] / (horas / 24), 2)
    if mejor[0] != int(g["grids"]) and mejor[1]["neta_prom_%"] > base["neta_prom_%"] + .05:
        base["mejor_grids"] = mejor[0]
        base["mejor_neta_prom_%"] = mejor[1]["neta_prom_%"]
    return base
