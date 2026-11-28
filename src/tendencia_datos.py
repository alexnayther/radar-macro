"""Datos para la pestaña Tendencia: cripto líder, candidatas top 3 y acciones ganadoras.

Endpoints verificados el 2026-11-19:
- CoinGecko público (markets, search/trending, market_chart, coins/{id}): OK, sin key.
- DefiLlama /protocols: OK, trae gecko_id.
- DefiLlama /overview/fees: OK, pero YA NO trae gecko_id → se cruza por slug/nombre con /protocols.
- yfinance 1.8: yf.screen("day_gainers") y Ticker.news OK (news viene con la clave "content").
"""
import time

import pandas as pd
import requests
import yfinance as yf

CG = "https://api.coingecko.com/api/v3"
T = 25
PAUSA_CG = 2.5  # CoinGecko público: ~30 pedidos/min
EXCLUIR = {"usdt", "usdc", "dai", "fdusd", "usde", "usds", "tusd", "pyusd", "usd1", "busd", "rlusd", "usdtb",
           "usd0", "frax", "gho", "lusd", "crvusd", "eurc", "xaut", "paxg",
           "wbtc", "weth", "steth", "wsteth", "weeth", "cbbtc", "reth", "wbeth", "susde", "jitosol",
           "msol", "bnsol", "lbtc", "solvbtc", "meth", "ezeth", "rseth", "cbeth", "oseth", "tbtc"}
EXCLUIR_NOMBRE = r"Wrapped|Staked|Bridged|USD|Restaked|Liquid Staking|Tokenized|xStock|Prestock"
REFERENCIA = ["bitcoin", "ethereum", "solana", "hyperliquid"]

_cache = {}


def _get(url, **params):
    """GET con caché en memoria y reintento ante el límite de CoinGecko (429)."""
    clave = (url, tuple(sorted(params.items())))
    if clave in _cache:
        return _cache[clave]
    for intento in range(4):
        r = requests.get(url, params=params, timeout=T, headers={"accept": "application/json"})
        if r.status_code == 429:
            time.sleep(20 * (intento + 1))  # 20, 40, 60, 80 s
            continue
        r.raise_for_status()
        _cache[clave] = r.json()
        return _cache[clave]
    raise RuntimeError(f"Límite de pedidos en {url}")


def _num(x, n=2):
    return None if x is None or pd.isna(x) else round(float(x), n)


# ---------- Cripto ----------
def universo():
    data = _get(f"{CG}/coins/markets", vs_currency="usd", order="market_cap_desc", per_page=250,
                page=1, price_change_percentage="24h,7d,30d")
    df = pd.DataFrame(data)
    df = df[~df["symbol"].str.lower().isin(EXCLUIR)]
    df = df[~df["name"].str.contains(EXCLUIR_NOMBRE, case=False, regex=True)]
    df = df[~df["id"].isin(_ids_categoria_excluida())]
    # activos "anclados" (stablecoins nuevas, préstamos tokenizados): casi no se mueven en 7 y 30 días
    quietos = (df["price_change_percentage_7d_in_currency"].abs() < 1) & \
              (df["price_change_percentage_30d_in_currency"].abs() < 2)
    df = df[~quietos]
    df = df[(df["market_cap"] >= 500e6) & (df["total_volume"] >= 20e6)]
    return df


def _ids_categoria_excluida():
    """ids de CoinGecko en categorías de stablecoins y activos tokenizados (si falla, se sigue sin esto)."""
    ids = set()
    for cat in ("stablecoins", "tokenized-gold", "real-world-assets-rwa"):
        try:
            time.sleep(PAUSA_CG)
            for c in _get(f"{CG}/coins/markets", vs_currency="usd", category=cat, per_page=250, page=1):
                ids.add(c["id"])
        except Exception:  # noqa: BLE001
            pass
    return ids


def _fila(r):
    return {
        "id": r["id"], "nombre": r["name"], "simbolo": r["symbol"].upper(), "imagen": r["image"],
        "precio": _num(r["current_price"], 8), "cap": _num(r["market_cap"], 0), "volumen": _num(r["total_volume"], 0),
        "rank": int(r["market_cap_rank"]) if not pd.isna(r["market_cap_rank"]) else None,
        "var_24h_%": _num(r.get("price_change_percentage_24h_in_currency")) or 0,
        "var_7d_%": _num(r.get("price_change_percentage_7d_in_currency")) or 0,
        "var_30d_%": _num(r.get("price_change_percentage_30d_in_currency")) or 0,
    }


def lider(df):
    r = df.sort_values("price_change_percentage_24h_in_currency", ascending=False).iloc[0]
    return _fila(r)


def trending_ids():
    try:
        return [c["item"]["id"] for c in _get(f"{CG}/search/trending")["coins"]]
    except Exception:  # noqa: BLE001
        return []


def _rsi(s, n=14):
    d = s.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    p = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + g / p)


def tecnico(coin_id):
    data = _get(f"{CG}/coins/{coin_id}/market_chart", vs_currency="usd", days=200, interval="daily")
    c = pd.Series([p[1] for p in data["prices"]])
    v = pd.Series([p[1] for p in data["total_volumes"]])
    precio = c.iloc[-1]
    macd = c.ewm(span=12).mean() - c.ewm(span=26).mean()
    out = {"rsi14": _num(_rsi(c).iloc[-1], 1),
           "macd_cruce": "alcista" if macd.iloc[-1] > macd.ewm(span=9).mean().iloc[-1] else "bajista",
           "volumen_vs_prom20": _num(v.iloc[-1] / v.tail(20).mean()),
           "dist_max_200d_%": _num((precio / c.max() - 1) * 100, 1),
           "dias_de_historia": len(c)}
    for n in (20, 50, 200):
        if len(c) >= n:
            out[f"sobre_sma{n}"] = bool(precio > c.tail(n).mean())
        else:
            out[f"sobre_sma{n}"] = None  # sin historia suficiente
    return out


def percepcion_y_dev(coin_id):
    d = _get(f"{CG}/coins/{coin_id}", localization="false", tickers="false", market_data="false",
             community_data="true", developer_data="true")
    dev = d.get("developer_data") or {}
    return {
        "votos_positivos_%": d.get("sentiment_votes_up_percentage"),
        "usuarios_watchlist": d.get("watchlist_portfolio_users"),
        "categorias": (d.get("categories") or [])[:4],
        "commits_4_semanas": dev.get("commit_count_4_weeks"),
    }


def defillama():
    """Mapa gecko_id → {tvl, tvl_var_7d_%, fees_24h, fees_30d}."""
    mapa, por_clave = {}, {}
    try:
        protocolos = requests.get("https://api.llama.fi/protocols", timeout=60).json()
        # las versiones (Aave V2, V3…) suelen no tener gecko_id: heredan el de su protocolo padre
        padre_a_gid = {p["parentProtocol"]: p["gecko_id"] for p in protocolos
                       if p.get("parentProtocol") and p.get("gecko_id")}
        for p in protocolos:
            padre = p.get("parentProtocol") or ""
            # último recurso: el slug del padre ("parent#uniswap") suele coincidir con el id de CoinGecko
            gid = p.get("gecko_id") or padre_a_gid.get(padre) or (padre.split("#", 1)[1] if "#" in padre else None)
            if not gid:
                continue
            m = mapa.setdefault(gid, {})
            if p.get("tvl"):
                m["tvl"] = m.get("tvl", 0) + round(p["tvl"])
            if p.get("change_7d") is not None and "tvl_var_7d_%" not in m:
                m["tvl_var_7d_%"] = round(p["change_7d"], 1)
            for k in (p.get("slug"), (p.get("name") or "").lower()):
                if k:
                    por_clave[k] = gid
    except Exception:  # noqa: BLE001
        pass
    try:
        fees = requests.get("https://api.llama.fi/overview/fees", timeout=60, params={
            "excludeTotalDataChart": "true", "excludeTotalDataChartBreakdown": "true"}).json()
        for p in fees.get("protocols", []):
            gid = p.get("gecko_id") or por_clave.get(p.get("slug")) or por_clave.get((p.get("name") or "").lower())
            if not gid:
                continue
            m = mapa.setdefault(gid, {})
            m["fees_24h"] = (m.get("fees_24h") or 0) + (p.get("total24h") or 0)
            m["fees_30d"] = (m.get("fees_30d") or 0) + (p.get("total30d") or 0)
    except Exception:  # noqa: BLE001
        pass
    return mapa


def candidatas(df, max_n=15):
    trend = trending_ids()
    validos = set(df["id"])
    ids = list(df.sort_values("price_change_percentage_7d_in_currency", ascending=False)["id"].head(8))
    ids += [i for i in trend if i in validos]
    ids += REFERENCIA
    vistos, unicos = set(), []
    for i in ids:
        if i not in vistos and i in validos:
            vistos.add(i)
            unicos.append(i)
    llama = defillama()
    out = []
    for cid in unicos[:max_n]:
        fila = _fila(df[df["id"] == cid].iloc[0])
        try:
            time.sleep(PAUSA_CG)
            fila["tecnico"] = tecnico(cid)
            time.sleep(PAUSA_CG)
            fila["percepcion"] = percepcion_y_dev(cid)
            time.sleep(PAUSA_CG)
        except Exception as e:  # noqa: BLE001
            fila["error"] = str(e)
        fila["en_trending"] = cid in trend
        fila["fundamental_defillama"] = llama.get(cid, {})
        out.append(fila)
    return out


# ---------- Acciones ----------
def acciones_ganadoras(n=3):
    res = yf.screen("day_gainers", count=100)
    filas = []
    for q in res.get("quotes", []):
        cap = q.get("marketCap") or 0
        precio = q.get("regularMarketPrice") or 0
        vol = q.get("regularMarketVolume") or 0
        if cap >= 2e9 and precio >= 5 and vol >= 1e6:
            filas.append({
                "ticker": q["symbol"], "empresa": q.get("longName") or q.get("shortName"),
                "var_%": round(q.get("regularMarketChangePercent") or 0, 2),
                "precio": precio, "cap": cap, "volumen": vol,
                "bolsa": q.get("fullExchangeName"),
            })
    filas.sort(key=lambda x: x["var_%"], reverse=True)
    top = filas[:n]
    for f in top:
        try:
            t = yf.Ticker(f["ticker"])
            f["sector"] = t.info.get("sector")
            f["titulares"] = [(x.get("content") or x).get("title") for x in (t.news or [])[:6]]
        except Exception:  # noqa: BLE001
            f["titulares"] = []
    return top


def recolectar():
    datos = {}
    try:
        df = universo()
        datos["lider"] = lider(df)
        datos["candidatas"] = candidatas(df)
    except Exception as e:  # noqa: BLE001
        datos["cripto_error"] = str(e)
    try:
        datos["acciones"] = acciones_ganadoras()
    except Exception as e:  # noqa: BLE001
        datos["acciones_error"] = str(e)
    return datos
