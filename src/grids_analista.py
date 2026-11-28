"""Claude revisa la propuesta de grid de cada moneda; Python valida todo antes de mostrarlo."""
import json
import math

from src import grids_datos as gd
from src import grids_prob as gp
from src import grids_extra as gx
from src.llm import pedir_json

SISTEMA = """Sos un trader cuantitativo especializado en grid bots de Binance.
Te paso, para cada moneda de "monedas" (hoy BTC, HYPE, ZEC y NEAR): indicadores, régimen, mapa de liquidez estimado,
derivados, eventos macro de hoy y propuestas base de grid calculadas en Python (una por tipo; "tipo_base" es la sugerida).
Cada moneda trae "sector" y "lev_max"; "sectores" trae el ánimo de cada sector (cambio 24 h de la categoría en CoinGecko)
y los titulares de hoy que lo mencionan.
Para cada moneda:
- Decidí el veredicto: ABRIR / CON_CUIDADO / NO_ABRIR. Los grids ganan en rango y pierden en tendencia:
  con régimen de tendencia fuerte o un evento macro de alto impacto en las próximas horas, sé conservador.
- Si hoy queda un evento macro de alto impacto por salir, recomendá abrir después del dato (con la hora)
  o ampliar rango y SL, y decilo explícitamente. Los que tienen "ya_paso": true ya salieron.
  Si "macro" es null, el calendario no respondió: decilo, no asumas que no hay eventos.
- Si mercados.futuros_en es "Hyperliquid", los datos de futuros (funding, OI, libro) vienen de Hyperliquid porque Binance futuros
  no respondió: el grid igual se abre en Binance (los precios son casi iguales); usalos con normalidad, sin descartar FUTURES por eso.
- Elegí el tipo: SPOT o FUTURES (NEUTRAL / LONG / SHORT), entre los que tienen propuesta, y el apalancamiento
  máximo: nunca más que "lev_max" de la moneda. BTC hasta 3x. HYPE, ZEC y NEAR son altcoins volátiles:
  máximo 2x (y cualquier moneda nueva sin "lev_max", también 2x). SPOT siempre 1x.
- Sector: NEAR es del sector IA. Considerá las noticias de IA y el ánimo general de las monedas de IA
  ("sectores" → "IA") en su veredicto: un sector IA en fuerte movimiento o con noticias grandes puede sacar a NEAR
  del rango aunque sus indicadores se vean tranquilos. Si "titulares_hoy" está vacío, no inventes noticias.
- Probabilidades: "probabilidades" trae la volatilidad esperada (Deribit = opciones reales; "volatilidad histórica" =
  estimación propia, pesala menos y no la llames probabilidad de mercado). Cada propuesta trae "prob" con la chance de
  tocar cada nivel en su duración. Usalas para elegir rango, SL y duración: buscá que el rango se toque poco y el SL
  mucho menos. Con más de 35 % de tocar el SL no puede ser ABRIR. Citá esos números en "porque" solo si son exactamente
  los niveles y la duración de una propuesta; si cambiás algo, no calcules probabilidades vos.
- Duración: lateral 48-72 h; transición 24 h; tendencia: no abrir, o 12-24 h con grid a favor de la tendencia.
- Confirmá o ajustá rango, cantidad de grids, SL, TP y duración. Si ajustás, usá solo niveles que estén
  en los datos (muros de liquidez, soportes, ATR, horizontes de probabilidad) y explicá por qué en una frase.
- En LONG, SPOT y NEUTRAL el SL va debajo del rango y el TP arriba. En SHORT, al revés.
  En NEUTRAL el "take_profit" de arriba es en realidad un segundo stop: es obligatorio.
- Modo: geométrico si el rango supera 8 %, si no aritmético. Paso bruto por grid entre 0,4 % y 1,2 %.
- "perfil_volumen" (últimos 20 días): POC = precio con más volumen, VAH/VAL = bordes de la zona de valor (70 % del volumen).
  Son los soportes/resistencias más fuertes: preferí bordes del grid cerca de VAL/VAH y evitá dejar el POC justo afuera.
- "vwap" (anclado al lunes): VWAP semanal y sus bandas ±1σ/±2σ. Precio sobre el VWAP = compradores al mando en la semana;
  las bandas de ±2σ suelen frenar el precio.
- Te devuelvo después un backtest de cada grid (últimos 30 días): no lo inventes ni lo cites vos.
- No inventes precios ni datos. Español rioplatense, frases cortas.
- Tené en cuenta el rango de la SEMANA ANTERIOR ("semana"): si el precio sigue dentro y fue una semana lateral,
  es un buen candidato de rango; si lo rompió, el borde roto pasa a ser soporte/resistencia.
- Para la PRÓXIMA SEMANA ("proyeccion", con sus estimaciones histórica / realizada / implícita): confirmá o ajustá
  el rango proyectado y decí el sesgo en 1 frase. Es una estimación estadística, no una predicción: no lo presentes
  como seguro.
- Devolvé también "grid_semanal" con los mismos campos que el grid diario (partí de "propuestas_semanal", duración
  "7 días") y "proyeccion": {"inferior": n, "superior": n, "sesgo": "alcista | bajista | lateral", "porque": "1-2 frases"}.
Respondé SOLO JSON (apalancamiento como "1x"; números sin separador de miles):
{
 "contexto": "1-2 frases del mercado hoy para grids",
 "monedas": {
  "BTC": {
   "veredicto": "ABRIR | CON_CUIDADO | NO_ABRIR",
   "tipo": "SPOT | FUTURES_NEUTRAL | FUTURES_LONG | FUTURES_SHORT",
   "apalancamiento": "1x",
   "inferior": n, "superior": n, "grids": n, "modo": "aritmético | geométrico",
   "stop_loss": n, "take_profit": n | null,
   "duracion": "48 h",
   "cerrar_si": "condición de cierre anticipado",
   "porque": "2-3 frases",
   "riesgos": ["..."],
   "grid_semanal": {"veredicto": "...", "tipo": "...", "apalancamiento": "1x", "inferior": n, "superior": n,
                    "grids": n, "modo": "...", "stop_loss": n, "take_profit": n | null, "duracion": "7 días",
                    "cerrar_si": "...", "porque": "2-3 frases", "riesgos": ["..."]},
   "proyeccion": {"inferior": n, "superior": n, "sesgo": "alcista | bajista | lateral", "porque": "1-2 frases"}
  },
  "HYPE": {...}, "ZEC": {...}, "NEAR": {...}   (una entrada por cada moneda de "monedas")
 }
}"""

SESGOS = ("alcista", "bajista", "lateral")

VEREDICTOS = ("ABRIR", "CON_CUIDADO", "NO_ABRIR")
NUMEROS = ("inferior", "superior", "grids", "modo", "stop_loss", "take_profit")


def niveles_ok(m):
    """Precios que salen de los datos: Claude solo puede usar estos (±0,5 %)."""
    i = m["indicadores"]
    precio = i["precio"]
    sr, mu, z = gd.candidatos(i, m["liquidez"])
    ok = sr + mu + z + [i[k] for k in ("ema20_4h", "ema50_4h", "bb_sup_4h", "bb_inf_4h", "ema20_1d", "ema50_1d")
                        if k in i]
    ok += gp.niveles(m)
    ok += [precio + s * k * i["atr_1d"] for s in (-1, 1) for k in (1, 1.5, 2, 2.5, 3)]
    for clave in ("propuestas", "propuestas_semanal"):
        ok += [p[k] for p in (m.get(clave) or {}).values() if p
               for k in ("inferior", "superior", "stop_loss", "take_profit") if p.get(k)]
    pv, vw = m.get("perfil_volumen"), m.get("vwap")
    if pv:
        ok += [pv["poc"], pv["vah"], pv["val"]]
    if vw:
        ok += [vw[k] for k in ("vwap", "b1_inf", "b1_sup", "b2_inf", "b2_sup")]
    s, p = m.get("semana"), m.get("proyeccion")
    if s:
        ok += [s["minimo"], s["maximo"], *s["recorte"]]
    if p:
        ok += [p["inferior"], p["superior"]]
        ok += [e[k] for e in p["estimaciones"].values() for k in ("inferior", "superior")]
    return ok


def problemas(g, m):
    """Lista de reglas que no cumple el grid `g` (vacía si está todo bien)."""
    i = m["indicadores"]
    precio = i["precio"]
    try:
        inf, sup, sl = (float(g[k]) for k in ("inferior", "superior", "stop_loss"))
        n = int(g["grids"])
        tp = None if g.get("take_profit") is None else float(g["take_profit"])
        if not all(math.isfinite(x) and x > 0 for x in (inf, sup, sl, tp or 1)):
            return ["números inválidos"]
    except (KeyError, TypeError, ValueError):
        return ["faltan números"]
    out = []
    corto, neutral = g["tipo"] == "FUTURES_SHORT", g["tipo"] == "FUTURES_NEUTRAL"
    if not inf < precio < sup:
        out.append("el precio no está dentro del rango")
    if not gd.GRIDS_MIN <= n <= gd.GRIDS_MAX:
        out.append("cantidad de grids fuera de 10-150")
    if g.get("modo") not in ("aritmético", "geométrico"):
        out.append("modo inválido")
    if (sl <= sup) if corto else (sl >= inf):
        out.append("stop loss del lado equivocado o dentro del rango")
    if tp is not None and ((tp >= inf) if corto else (tp <= sup)):
        out.append("take profit del lado equivocado o dentro del rango")
    if neutral and tp is None:
        out.append("falta el stop superior del grid neutral")
    if out:
        return out
    if gd.neta_por_grid(inf, sup, n, g["modo"], g["tipo"])[0] <= 0:
        out.append("grids tan angostos que no cubren la comisión")

    # nada de precios inventados: cada nivel tiene que salir de los datos (tolerancia: 0,5 %)
    ok = niveles_ok(m)
    ok_stop = ok + [b + s * a * f for b in (inf, sup) for s in (-1, 1) for f in (.5, 1)
                    for a in (i["atr_4h"], i["atr_1d"])]
    for nombre, x, lista in (("inferior", inf, ok), ("superior", sup, ok), ("stop loss", sl, ok_stop),
                             ("take profit", tp, ok_stop)):
        if x is not None and min(abs(x / y - 1) for y in lista if y > 0) > .005:
            out.append(f"{nombre} no sale de los datos")
    return out


def _lev(txt, coin, tipo):
    if tipo == "SPOT":
        return "1x"
    try:
        n = int(float(str(txt).lower().replace("x", "").strip()))
    except ValueError:
        n = 1
    return f"{max(1, min(gd.lev_max(coin), n))}x"


def validar(coin, m, g, clave="propuestas"):
    """Grid final de una moneda: lo de Claude si cumple las reglas; si no, la propuesta base de Python.

    `clave` = "propuestas" (grid diario) o "propuestas_semanal" (grid de 7 días). None si no hay propuesta.
    """
    props = m.get(clave) or {}
    if not props:
        return None
    g = {k: v for k, v in g.items() if k not in ("grid_semanal", "proyeccion")} if isinstance(g, dict) else {}
    avisos = []
    if not g:
        tendencia = m["regimen"].startswith("tendencia")
        g = {**props[m["tipo_base"]], "veredicto": "NO_ABRIR" if tendencia else "CON_CUIDADO",
             "porque": "Claude no pudo revisar esta moneda: se muestra la propuesta calculada.", "riesgos": []}
        avisos.append("sin revisión de Claude")
    if g.get("tipo") not in props:
        g = {**g, **props[m["tipo_base"]]}
        avisos.append("tipo de grid no disponible")
    if g.get("veredicto") not in VEREDICTOS:
        g["veredicto"] = "CON_CUIDADO"
        avisos.append("veredicto inválido")
    base = props[g["tipo"]]
    malos = problemas(g, m)
    if malos:
        g.update({k: base[k] for k in NUMEROS})
        avisos += malos
    pedido = str(g.get("apalancamiento", "1x"))
    g["apalancamiento"] = _lev(pedido, coin, g["tipo"])
    if pedido.strip().lower() != g["apalancamiento"]:
        avisos.append(f"apalancamiento limitado a {g['apalancamiento']}")
    for k in ("inferior", "superior", "stop_loss", "take_profit"):
        g[k] = gd.redondear(None if g.get(k) is None else float(g[k]), m["tick"])
    g["grids"] = int(g["grids"])
    # reglas fijas: el modo depende del ancho del rango y el paso bruto va de 0,4 % a 1,2 %
    modo = "geométrico" if g["superior"] / g["inferior"] - 1 > .08 else "aritmético"
    if modo != g["modo"]:
        g["modo"] = modo
        avisos.append(f"modo {modo} por el ancho del rango")
    com = 2 * gd.COMISION["SPOT" if g["tipo"] == "SPOT" else "FUTURES"] * 100
    minimo, maximo = (x + com for x in gd.neta_por_grid(g["inferior"], g["superior"], g["grids"], g["modo"], g["tipo"]))
    if minimo < .35 or maximo > 1.3:
        n = gd.n_grids(g["inferior"], g["superior"], m["indicadores"]["precio"], gd.paso_grid(m["indicadores"]), g["modo"])
        if n != g["grids"]:
            avisos.append(f"grids de {g['grids']} a {n} para un paso de 0,4-1,2 %")
            g["grids"] = n
    for k in ("duracion", "cerrar_si"):
        g[k] = g.get(k) or base[k]
    g["riesgos"] = g["riesgos"] if isinstance(g.get("riesgos"), list) else []
    g["avisos"] = avisos

    precio = m["indicadores"]["precio"]
    g["neta_min"], g["neta_max"] = gd.neta_por_grid(g["inferior"], g["superior"], g["grids"], g["modo"], g["tipo"])
    g["dist_sl"] = round((g["stop_loss"] / precio - 1) * 100, 1)
    g["perdida_max"] = gd.perdida_max(g, precio)
    g["prob"] = gp.del_grid(g, m)
    if g["veredicto"] == "ABRIR" and g["prob"]["tocar_sl"] > gp.SL_MAX:
        g["veredicto"] = "CON_CUIDADO"
        avisos.append(f"veredicto bajado: {g['prob']['tocar_sl']} % de tocar el stop")
    g["liquidacion"] = gx.liquidacion(g, precio)
    liqd = g["liquidacion"]
    if liqd and ((g["tipo"] == "FUTURES_SHORT" and liqd <= g["stop_loss"]) or
                 (g["tipo"] != "FUTURES_SHORT" and liqd >= g["stop_loss"])):
        avisos.append(f"⚠️ la liquidación aprox. ({liqd:,.2f}) llega antes que el stop: bajá el apalancamiento")
        if g["veredicto"] == "ABRIR":
            g["veredicto"] = "CON_CUIDADO"
    try:
        g["backtest"] = gx.backtest(g, m, coin, gp.horas(g["duracion"]))
    except Exception:  # noqa: BLE001
        g["backtest"] = None
    bt = g["backtest"]
    if bt:  # el último mes manda: si este mismo grid perdió seguido, no se recomienda abrirlo
        if bt["ganadoras_%"] < 35 and g["veredicto"] != "NO_ABRIR":
            g["veredicto"] = "NO_ABRIR"
            avisos.append(f"veredicto bajado: en el backtest ganó solo el {bt['ganadoras_%']} % de las veces")
        elif (bt["ganadoras_%"] < 50 or bt["neta_prom_%"] < 0) and g["veredicto"] == "ABRIR":
            g["veredicto"] = "CON_CUIDADO"
            avisos.append(f"veredicto bajado: backtest con {bt['ganadoras_%']} % ganadoras y {bt['neta_prom_%']:+.2f} % promedio")
    g["cono"] = gx.cono(m)
    g["barra"] = barra(g, m)
    g["escalera"] = escalera(g, m)
    return g


def _repartir(ys, gap, lo=0.0, hi=100.0):
    """Posiciones de etiquetas sin superponerse: separa en `gap` manteniendo el orden, dentro de [lo, hi]."""
    out = []
    for y in ys:
        out.append(max(y, out[-1] + gap) if out else max(y, lo))
    exceso = out[-1] - hi if out else 0
    if exceso > 0:  # se pasó por abajo: se corre todo hacia arriba lo necesario
        for k in range(len(out) - 1, -1, -1):
            limite = hi if k == len(out) - 1 else out[k + 1] - gap
            out[k] = min(out[k], limite)
    return out


def escalera(g, m):
    """Gráfico grande del grid: cada nivel con su precio y distancia al precio actual (y: 0 = arriba = más caro)."""
    precio = m["indicadores"]["precio"]
    neutral = g["tipo"] == "FUTURES_NEUTRAL"
    items = [("tp", "Stop sup." if neutral else "Take prof.", g.get("take_profit")),
             ("sup", "Superior", g["superior"]), ("px", "Precio", precio),
             ("inf", "Inferior", g["inferior"]), ("sl", "Stop inf." if neutral else "Stop loss", g["stop_loss"])]
    items = [(t, e, float(x)) for t, e, x in items if x]
    a, b = min(x for *_, x in items), max(x for *_, x in items)
    lq = g.get("liquidacion")
    if lq and a - (b - a) * .5 <= lq <= b + (b - a) * .5:  # si está muy lejos no se dibuja (aplastaría el gráfico)
        items.append(("liqd", "Liquidación", float(lq)))
        a, b = min(a, lq), max(b, lq)
    margen = (b - a) * .08 or precio * .01
    a, b = a - margen, b + margen
    L = m["liquidez"]
    for tipo, nombre, d in (("muro", "Muro", L.get("muros") or {}), ("liq", "Liquid.", L.get("liquidaciones") or {})):
        for lado in ("arriba", "abajo"):
            for x in (d.get(lado) or [])[:2]:
                if a <= x["precio"] <= b:
                    items.append((tipo, nombre, float(x["precio"])))
    if m.get("semana"):
        for nombre, x in (("Máx. sem.", m["semana"]["maximo"]), ("Mín. sem.", m["semana"]["minimo"])):
            if a <= x <= b:
                items.append(("sem", nombre, float(x)))
    pv, vw = m.get("perfil_volumen"), m.get("vwap")
    if pv:
        for nombre, x in (("POC", pv["poc"]), ("VAH", pv["vah"]), ("VAL", pv["val"])):
            if a <= x <= b:
                items.append(("vp", nombre, float(x)))
    if vw:
        for nombre, x in (("VWAP sem.", vw["vwap"]), ("VWAP +1σ", vw["b1_sup"]), ("VWAP −1σ", vw["b1_inf"])):
            if a <= x <= b:
                items.append(("vwap", nombre, float(x)))

    def y(x):
        return round((b - x) / (b - a) * 100, 2)

    items.sort(key=lambda t: -t[2])
    ys = [y(x) for *_, x in items]
    alto = max(420, len(items) * 31)        # px del área del gráfico: crece si hay muchos niveles
    etiquetas = _repartir(ys, 30 / alto * 100, 1.5, 98.5)
    hist = []
    if pv:
        paso_b = (pv["bins"][1]["precio"] - pv["bins"][0]["precio"]) if len(pv["bins"]) > 1 else 0
        hist = [{"y": y(x["precio"] + paso_b / 2), "h": round(paso_b / (b - a) * 100, 3), "vol": x["vol"]}
                for x in pv["bins"] if a <= x["precio"] <= b]
    conos = {}
    for h, c in (g.get("cono") or {}).items():
        conos[h] = {k: y(min(max(c[k], a), b)) for k in ("abajo_1s", "arriba_1s", "abajo_2s", "arriba_2s")}
    niv = gd.niveles(g["inferior"], g["superior"], int(g["grids"]), g["modo"])
    paso = max(1, math.ceil(len(niv) / 60))
    return {"items": [{"tipo": t, "nombre": e, "precio": x, "dist": round((x / precio - 1) * 100, 2), "y": yy, "ly": round(ly, 2)}
                      for (t, e, x), yy, ly in zip(items, ys, etiquetas)],
            "alto": alto, "hist": hist, "conos": conos,
            "sup": y(g["superior"]), "inf": y(g["inferior"]), "precio": y(precio),
            "niveles": [y(x) for x in niv[::paso]], "n": int(g["grids"]),
            "paso_%": round(((g["superior"] / g["inferior"]) ** (1 / int(g["grids"])) - 1) * 100, 3) if g["modo"] == "geométrico"
                      else round((g["superior"] - g["inferior"]) / int(g["grids"]) / precio * 100, 3)}


def barra(g, m):
    """Posiciones (0-100 %) para la mini barra."""
    precio = m["indicadores"]["precio"]
    pts = [x for x in (g["stop_loss"], g["inferior"], precio, g["superior"], g["take_profit"]) if x]
    a, b = min(pts), max(pts)
    margen = (b - a) * .06
    a, b = a - margen, b + margen

    def pos(x):
        return None if x is None else round((x - a) / (b - a) * 100, 1)

    zonas = []
    for tipo, d in (("muro", m["liquidez"]["muros"] or {}), ("liq", m["liquidez"]["liquidaciones"])):
        zonas += [{"tipo": tipo, "pos": pos(x["precio"]), "precio": x["precio"]}
                  for lado in ("arriba", "abajo") for x in d.get(lado, []) if a <= x["precio"] <= b]
    return {"sl": pos(g["stop_loss"]), "inf": pos(g["inferior"]), "precio": pos(precio), "sup": pos(g["superior"]),
            "tp": pos(g["take_profit"]), "zonas": zonas}


def validar_proy(m, p):
    """Proyección final: la de Claude si sus bordes salen de los datos y contienen al precio; si no, la de Python."""
    base = m.get("proyeccion")
    if not base:
        return None
    out = {**base, "comentario": "", "de_claude": False, "avisos": []}
    if not isinstance(p, dict):
        return out
    out["comentario"] = str(p.get("porque") or "")
    if p.get("sesgo") in SESGOS:
        out["sesgo"] = p["sesgo"]
    precio = m["indicadores"]["precio"]
    try:
        inf, sup = float(p["inferior"]), float(p["superior"])
    except (KeyError, TypeError, ValueError):
        return out
    ok = niveles_ok(m)
    if not inf < precio < sup:
        out["avisos"].append("el rango de Claude no contiene al precio")
    elif any(min(abs(x / y - 1) for y in ok if y > 0) > .005 for x in (inf, sup)):
        out["avisos"].append("el rango de Claude no sale de los datos")
    elif abs(inf / base["inferior"] - 1) > .001 or abs(sup / base["superior"] - 1) > .001:  # no solo redondeo
        out.update(inferior=inf, superior=sup, de_claude=True,
                   coincidencias=gd.coincidencias(inf, sup, m["indicadores"], m.get("semana"), m["liquidez"]))
        out["mas_menos_%"] = round((sup - inf) / 2 / precio * 100, 2)
    return out


def barra_semana(m, proy):
    """Posiciones (0-100 %) de la barra: semana anterior, proyección, precio y muros."""
    s, precio = m.get("semana"), m["indicadores"]["precio"]
    pts = [precio] + ([s["minimo"], s["maximo"]] if s else []) + ([proy["inferior"], proy["superior"]] if proy else [])
    if len(pts) < 3:
        return None
    a, b = min(pts), max(pts)
    margen = (b - a) * .06
    a, b = a - margen, b + margen

    def pos(x):
        return round((x - a) / (b - a) * 100, 1)

    muros = [{"pos": pos(x["precio"]), "precio": x["precio"]}
             for lado in ("arriba", "abajo") for x in (m["liquidez"]["muros"] or {}).get(lado, []) if a <= x["precio"] <= b]
    return {"precio": pos(precio), "muros": muros,
            "s_min": pos(s["minimo"]) if s else None, "s_max": pos(s["maximo"]) if s else None,
            "p_inf": pos(proy["inferior"]) if proy else None, "p_sup": pos(proy["superior"]) if proy else None}


def analizar(datos, modelo):
    """{contexto, monedas, semanal, proyeccion, error}. Si Claude falla, salen igual las propuestas de Python."""
    vivas = {c: m for c, m in datos["monedas"].items() if not m.get("error")}
    res, error = {}, None
    if vivas:
        try:
            # a Claude no se le mandan las curvas de opciones crudas
            para_claude = {c: {**m, "probabilidades": {k: v for k, v in m["probabilidades"].items() if k != "curvas"},
                               **{clave: {t: {**p, "prob": gp.del_grid(p, m)} for t, p in (m.get(clave) or {}).items()}
                                  for clave in ("propuestas", "propuestas_semanal")}}
                           for c, m in vivas.items()}
            res = pedir_json(SISTEMA, json.dumps({**datos, "monedas": para_claude}, ensure_ascii=False), modelo)
        except Exception as e:  # noqa: BLE001
            error = str(e)[:300]
    de_claude = {c: (x if isinstance(x, dict) else {}) for c, x in (res.get("monedas") or {}).items()}
    proy = {c: validar_proy(m, de_claude.get(c, {}).get("proyeccion")) for c, m in vivas.items()}
    for c, m in vivas.items():
        if proy[c]:
            proy[c]["barra"] = barra_semana(m, proy[c])
    return {"contexto": res.get("contexto", ""), "error": error,
            "monedas": {c: validar(c, m, de_claude.get(c)) for c, m in vivas.items()},
            "semanal": {c: validar(c, m, de_claude.get(c, {}).get("grid_semanal"), "propuestas_semanal")
                        for c, m in vivas.items()},
            "proyeccion": proy}
