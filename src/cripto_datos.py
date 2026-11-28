"""Datos para la pestaña Cripto: velas, indicadores, derivados, sentimiento, on-chain y sector.

Monedas y fuentes del fundamental: config.yaml → cripto (activos, info). Todo gratis y sin API key.
Verificados con curl el 2026-11-19 (BTC, ETH, HYPE) y el 2026-11-26 (NEAR: velas y contexto de Hyperliquid,
TVL de DefiLlama /v2/historicalChainTvl/Near, fees de DefiLlama slugs "near" (la red) y "near-protocol"
(ecosistema, incluye NEAR Intents), commits de GitHub nearprotocol/nearcore).
CoinGecko /coins/<id> ya no devuelve developer_data (null incluso para bitcoin): los commits salen de GitHub.
"""
import os
import time

import pandas as pd
import requests

HL = "https://api.hyperliquid.xyz/info"
# En GitHub Actions (servidores de EE. UU.) api.binance.com da 451: se usa el espejo data-api.binance.vision
BINANCE_SPOT = os.getenv("BINANCE_SPOT_URL", "https://api.binance.com/api/v3")
BINANCE_FUT = "https://fapi.binance.com"
LLAMA = "https://api.llama.fi"
# por defecto, si config.yaml no trae cripto.info
INFO_DEFECTO = {"BTC": {"nombre": "Bitcoin", "onchain": {"hashrate": True}},
                "ETH": {"nombre": "Ethereum", "onchain": {"tvl_chain": "Ethereum"}},
                "HYPE": {"nombre": "Hyperliquid", "onchain": {"fees": "hyperliquid"}}}
T = 20
T_MEMPOOL = 45  # mempool.space a veces tarda ~25 s


def _post(body):
    r = requests.post(HL, json=body, timeout=T)
    r.raise_for_status()
    return r.json()


def _get(url, **p):
    r = requests.get(url, params=p, timeout=T, headers={"User-Agent": "radar-macro"})
    r.raise_for_status()
    return r.json()


# ---------- Velas ----------
def _velas_hl(coin, dias):
    fin = int(time.time() * 1000)
    data = _post({"type": "candleSnapshot",
                  "req": {"coin": coin, "interval": "1d", "startTime": fin - dias * 86_400_000, "endTime": fin}})
    df = pd.DataFrame(data)
    if df.empty:
        raise ValueError("Hyperliquid no tiene velas")
    return df


def _velas_binance(coin, dias):
    df = pd.DataFrame(_get(f"{BINANCE_SPOT}/klines", symbol=coin + "USDT", interval="1d", limit=min(dias, 1000))).iloc[:, :6]
    df.columns = list("tohlcv")
    return df


def velas(coin, dias=300):
    """(velas diarias, fuente). Hyperliquid; si falla, Binance spot <coin>USDT."""
    errores = []
    for nombre, fn in (("Hyperliquid", _velas_hl), ("Binance", _velas_binance)):
        try:
            df = fn(coin, dias)
            for c in ["o", "h", "l", "c", "v"]:
                df[c] = df[c].astype(float)
            df["fecha"] = pd.to_datetime(df["t"].astype("int64"), unit="ms")
            return df[["fecha", "o", "h", "l", "c", "v"]], nombre
        except Exception as e:  # noqa: BLE001
            errores.append(f"{nombre}: {e}")
    raise RuntimeError(" | ".join(errores))


def _rsi(s, n=14):
    d = s.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    p = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + g / p)


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def indicadores(df):
    c = df["c"]
    precio = c.iloc[-1]
    ema12, ema26 = c.ewm(span=12).mean(), c.ewm(span=26).mean()
    macd = ema12 - ema26
    senal = macd.ewm(span=9).mean()
    ult30 = df.tail(30)

    def sma(n):
        return _r(c.tail(n).mean(), 2) if len(c) >= n else None

    out = {
        "precio": _r(precio),
        "var_24h_%": _r((precio / c.iloc[-2] - 1) * 100, 2),
        "var_7d_%": _r((precio / c.iloc[-8] - 1) * 100, 2),
        "var_30d_%": _r((precio / c.iloc[-31] - 1) * 100, 2) if len(c) > 31 else None,
        "sma20": sma(20), "sma50": sma(50), "sma200": sma(200),
        "rsi14": _r(_rsi(c).iloc[-1], 1),
        "macd": _r(macd.iloc[-1]), "macd_senal": _r(senal.iloc[-1]),
        "macd_cruce": "alcista" if macd.iloc[-1] > senal.iloc[-1] else "bajista",
        "max_30d": _r(ult30["h"].max()), "min_30d": _r(ult30["l"].min()),
        "max_periodo": _r(df["h"].max()),
        "dist_max_periodo_%": _r((precio / df["h"].max() - 1) * 100, 1),
        "volumen_vs_prom20": _r(df["v"].iloc[-1] / df["v"].tail(20).mean(), 2),
        # soportes/resistencias simples: mínimos y máximos de 7 y 30 días
        "soporte_7d": _r(df.tail(7)["l"].min()), "resistencia_7d": _r(df.tail(7)["h"].max()),
        "dias_de_historia": len(df),
    }
    for n in (20, 50, 200):
        if out[f"sma{n}"]:
            out[f"sobre_sma{n}"] = bool(precio > out[f"sma{n}"])
    return out


# ---------- Derivados ----------
def _derivados_binance(coin):
    """Mismo formato que Hyperliquid (funding pasado a por hora). Respaldo si la moneda no está en Hyperliquid."""
    sym = coin + "USDT"
    p = _get(f"{BINANCE_FUT}/fapi/v1/premiumIndex", symbol=sym)
    oi = _get(f"{BINANCE_FUT}/fapi/v1/openInterest", symbol=sym)
    tk = _get(f"{BINANCE_FUT}/fapi/v1/ticker/24hr", symbol=sym)
    f = float(p["lastFundingRate"]) / 8  # Binance cobra cada 8 h
    return {"funding_hora_%": round(f * 100, 4), "funding_anual_%": round(f * 24 * 365 * 100, 1),
            "open_interest": float(oi["openInterest"]),
            "open_interest_usd": round(float(oi["openInterest"]) * float(p["markPrice"])),
            "volumen_24h_usd": round(float(tk["quoteVolume"])), "fuente": "Binance futuros (respaldo)"}


def derivados(activos):
    res = {}
    try:
        meta, ctxs = _post({"type": "metaAndAssetCtxs"})
        for activo, ctx in zip(meta["universe"], ctxs):
            if activo["name"] in activos:
                f = float(ctx["funding"])
                res[activo["name"]] = {
                    "funding_hora_%": round(f * 100, 4),
                    "funding_anual_%": round(f * 24 * 365 * 100, 1),
                    "open_interest": float(ctx["openInterest"]),
                    "open_interest_usd": round(float(ctx["openInterest"]) * float(ctx["markPx"])),
                    "volumen_24h_usd": round(float(ctx["dayNtlVlm"])),
                    "fuente": "Hyperliquid",
                }
    except Exception:  # noqa: BLE001
        pass
    for coin in activos:
        if coin not in res:
            try:
                res[coin] = _derivados_binance(coin)
            except Exception as e:  # noqa: BLE001
                res[coin] = {"error": str(e)[:200]}
    return res


def fear_greed():
    d = requests.get("https://api.alternative.me/fng/?limit=7", timeout=T).json()["data"]
    return {"hoy": int(d[0]["value"]), "clasificacion": d[0]["value_classification"],
            "hace_7d": int(d[-1]["value"])}


# ---------- Fundamental / on-chain ----------
def _hashrate():
    h = requests.get("https://mempool.space/api/v1/mining/hashrate/1m", timeout=T_MEMPOOL).json()
    serie = h["hashrates"]
    return {"hashrate_EH": round(h["currentHashrate"] / 1e18, 1),
            "hashrate_var_30d_%": round((serie[-1]["avgHashrate"] / serie[0]["avgHashrate"] - 1) * 100, 1)}


def _tvl(chain):
    tvl = _get(f"{LLAMA}/v2/historicalChainTvl/{chain}")
    return {"tvl_usd": round(tvl[-1]["tvl"]), "tvl_var_30d_%": round((tvl[-1]["tvl"] / tvl[-31]["tvl"] - 1) * 100, 1)}


def _fees(slug, prefijo="fees"):
    f = _get(f"{LLAMA}/summary/fees/{slug}", dataType="dailyFees")
    out = {f"{prefijo}_24h_usd": f.get("total24h"), f"{prefijo}_7d_usd": f.get("total7d"),
           f"{prefijo}_30d_usd": f.get("total30d"), f"{prefijo}_var_1d_%": f.get("change_1d")}
    try:
        i = _get(f"{LLAMA}/summary/fees/{slug}", dataType="dailyRevenue")
        nombre = "ingresos" if prefijo == "fees" else f"{prefijo}_ingresos"
        out.update({f"{nombre}_24h_usd": i.get("total24h"), f"{nombre}_30d_usd": i.get("total30d")})
    except Exception:  # noqa: BLE001
        pass
    return out


def _commits(repo):
    """Commits de las últimas 4 semanas y de las 4 anteriores (GitHub; la primera consulta puede dar 202)."""
    for _ in range(4):
        r = requests.get(f"https://api.github.com/repos/{repo}/stats/commit_activity", timeout=25,
                         headers={"Accept": "application/vnd.github+json", "User-Agent": "radar-macro"})
        if r.status_code == 200 and r.json():
            w = [x["total"] for x in r.json()]
            return {"repo": repo, "commits_4sem": sum(w[-4:]), "commits_4sem_previas": sum(w[-8:-4])}
        r.raise_for_status()
        time.sleep(3)  # 202: GitHub está calculando las estadísticas
    raise RuntimeError("GitHub no devolvió estadísticas a tiempo")


def onchain(activos, info):
    """Fundamental por moneda según config.yaml → cripto.info.<moneda>.onchain. Cada dato tolera fallos."""
    out = {}
    for coin in activos:
        conf = (info.get(coin) or {}).get("onchain") or {}
        if not conf:
            continue
        d = {}
        pasos = []
        if conf.get("hashrate"):
            pasos.append(("hashrate", _hashrate, ()))
        if conf.get("tvl_chain"):
            pasos.append(("tvl", _tvl, (conf["tvl_chain"],)))
        if conf.get("fees"):
            pasos.append(("fees", _fees, (conf["fees"],)))
        if conf.get("fees_ecosistema"):
            pasos.append(("fees_ecosistema", _fees, (conf["fees_ecosistema"], "fees_ecosistema")))
        if conf.get("github"):
            pasos.append(("commits", _commits, (conf["github"],)))
        for nombre, fn, args in pasos:
            try:
                d.update(fn(*args))
            except Exception as e:  # noqa: BLE001
                d[f"error_{nombre}"] = str(e)[:200]
        out[coin] = d
    return out


def sectores(activos, info, conf):
    """Ánimo 24 h de cada sector de las monedas (categoría de CoinGecko, config.yaml → sectores)."""
    usados = {(info.get(c) or {}).get("sector") for c in activos} & set(conf or {})
    if not usados:
        return {}
    cats = {x["id"]: x for x in _get("https://api.coingecko.com/api/v3/coins/categories")}
    out = {}
    for s in sorted(usados):
        cat = cats.get(conf[s].get("coingecko")) or {}
        cambio = cat.get("market_cap_change_24h")
        out[s] = {"monedas": [c for c in activos if (info.get(c) or {}).get("sector") == s],
                  "categoria": cat.get("name"), "cambio_24h_%": None if cambio is None else round(cambio, 2),
                  "market_cap_usd": round(cat["market_cap"]) if cat.get("market_cap") else None,
                  "principales": cat.get("top_3_coins_id")}
    return out


def recolectar(activos=None, info=None, sectores_conf=None):
    """Devuelve todo junto; cada bloque tolera fallos. `info` = config.yaml → cripto.info."""
    info = {**INFO_DEFECTO, **(info or {})}
    activos = [str(a).upper() for a in (activos or list(INFO_DEFECTO))]
    datos = {"activos": {}}
    for coin in activos:
        i = info.get(coin) or {}
        base = {"nombre": i.get("nombre") or coin, "sector": i.get("sector")}
        try:
            df, fuente = velas(coin)
            datos["activos"][coin] = {**base, "tecnico": indicadores(df), "fuente_velas": fuente}
        except Exception as e:  # noqa: BLE001
            datos["activos"][coin] = {**base, "tecnico": {"error": str(e)}}
    for clave, fn in (("derivados", lambda: derivados(activos)), ("fear_greed", fear_greed),
                      ("onchain", lambda: onchain(activos, info)),
                      ("sectores", lambda: sectores(activos, info, sectores_conf))):
        try:
            datos[clave] = fn()
        except Exception as e:  # noqa: BLE001
            datos[clave] = {"error": str(e)}
    return datos
