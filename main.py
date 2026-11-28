"""Radar Macro: genera el informe diario en docs/index.html.

Uso:
    python main.py --demo   # datos ficticios, sin API
    python main.py          # informe real
    python main.py --solo grids   # recalcula solo la pestaña Grids
"""
import argparse
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader, select_autoescape

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

DOCS = RAIZ / "docs"
ARCHIVO = DOCS / "archivo"
PLANTILLAS = RAIZ / "templates"
DATA = DOCS / "data"

# qué claves del informe se guardan en cada docs/data/<pestaña>.json
PESTANAS = {
    "noticias": ["calendario", "noticias", "mercados", "analisis", "fallos", "fecha", "generado"],
    "x": ["x"],
    "cripto": ["cripto", "datos_cripto"],
    "tendencia": ["tendencia", "datos_tend"],
    "grids": ["grids"],
}


def log(msg):
    print(f"[radar] {msg}", flush=True)


def paso(nombre, fn, fallos, defecto=None):
    """Corre un paso; si falla, lo anota y devuelve `defecto` para que el informe salga igual."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log(f"⚠️  {nombre} falló: {e}")
        fallos.append(f"{nombre}: {e}")
        return defecto


def guardar_datos(d, solo=None):
    """Guarda docs/data/<pestaña>.json. Escribe a un temporal y reemplaza, para no dejar un archivo a medias."""
    DATA.mkdir(parents=True, exist_ok=True)
    for nombre in [solo] if solo else PESTANAS:
        tmp = DATA / f"{nombre}.tmp"
        tmp.write_text(json.dumps({k: d.get(k) for k in PESTANAS[nombre]}, ensure_ascii=False, indent=1, default=str),
                       encoding="utf-8")
        tmp.replace(DATA / f"{nombre}.json")


def leer_datos(nombre):
    try:
        return json.loads((DATA / f"{nombre}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def grids_de_hoy(cfg):
    """El cálculo de las 11:35 (--solo grids) si ya se hizo hoy; si no, None."""
    g = (leer_datos("grids") or {}).get("grids")
    hoy = datetime.now(ZoneInfo(cfg.get("zona_horaria", "America/Montevideo")))
    return g if g and g.get("origen") == "solo" and g.get("fecha") == f"{hoy:%Y-%m-%d}" else None


def calcular_grids(cfg, origen, titulares=None):
    from src import grids_analista, grids_datos
    tz = cfg.get("zona_horaria", "America/Montevideo")
    if titulares is None:  # --solo grids: los titulares del informe de hoy, si ya se generó
        n = leer_datos("noticias") or {}
        hoy = datetime.now(ZoneInfo(tz)).strftime("%d/%m/%Y")
        titulares = [f"[{x['fuente']}] {x['titulo']}" for x in n.get("noticias") or []] if n.get("fecha") == hoy else []
    log("Grids: datos (Binance)…")
    datos = grids_datos.recolectar(cfg, tz, titulares)
    if datos["macro"] is None:  # ForexFactory no respondió: usar el calendario del informe, si es de hoy
        n = leer_datos("noticias") or {}
        ahora = datetime.now(ZoneInfo(tz))
        if n.get("calendario") and n.get("fecha") == ahora.strftime("%d/%m/%Y"):
            datos["macro"] = {"feriado_eeuu": False, "eventos": [
                {**{k: e[k] for k in ("hora", "pais", "evento", "consenso", "previo")},
                 "ya_paso": e["hora"] < ahora.strftime("%H:%M")}
                for e in n["calendario"] if e["dia"] == "Hoy" and e["impacto"] == "High"]}
    log("Grids: Claude revisa las propuestas…")
    analisis = grids_analista.analizar(datos, cfg.get("modelo", "sonnet"))
    if analisis["error"]:
        log(f"⚠️  Grids, Claude falló: {analisis['error']}")
    ahora = datetime.now(ZoneInfo(tz))
    return {"origen": origen, "fecha": f"{ahora:%Y-%m-%d}", "generado": f"{ahora:%H:%M}", "datos": datos, "analisis": analisis}


def con_candado():
    """Evita que el informe y los grids corran a la vez (se suelta solo al terminar el proceso)."""
    if os.name != "nt":
        return None
    import msvcrt
    (RAIZ / "logs").mkdir(exist_ok=True)
    f = open(RAIZ / "logs" / "radar.lock", "w")  # noqa: SIM115
    limite = time.time() + 45 * 60
    while True:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return f
        except OSError:
            if time.time() > limite:
                raise RuntimeError("otra corrida de Radar Macro no termina") from None
            time.sleep(5)


def _secciones(html):
    return {m.group(1): m for m in re.finditer(r'<section id="tab-(\w+)"[^>]*>.*?</section>', html, re.S)}


def solo_grids(cfg):
    """Recalcula la pestaña Grids y vuelve a armar docs/index.html con las demás pestañas tal como estaban."""
    tz = ZoneInfo(cfg.get("zona_horaria", "America/Montevideo"))
    grids = calcular_grids(cfg, "solo")
    if not grids["analisis"]["monedas"]:
        raise RuntimeError("ninguna moneda disponible: se deja la pestaña Grids anterior")
    ahora = datetime.now(tz)
    partes = {n: leer_datos(n) for n in PESTANAS if n != "grids"}
    guardar_datos({"grids": grids}, "grids")
    d = {k: None for ks in PESTANAS.values() for k in ks}
    for p in partes.values():
        d.update(p or {})
    d["grids"] = grids
    html = render(d, cfg, False, ahora)
    faltan = [n for n, p in partes.items() if p is None]
    indice = DOCS / "index.html"
    if faltan and indice.exists():
        # informe anterior a docs/data: se conservan sus secciones (y su fecha) tal cual
        viejo = indice.read_text(encoding="utf-8")
        if '<span class="demo">' not in viejo:
            viejas = _secciones(viejo)
            for n in faltan:
                actual = _secciones(html).get(n)
                if n in viejas and actual:
                    html = html[:actual.start()] + viejas[n].group(0) + html[actual.end():]
            meta = re.search(r'<div class="meta">.*?</div>', viejo, re.S)
            if meta and "noticias" in faltan:
                html = re.sub(r'<div class="meta">.*?</div>', lambda _: meta.group(0), html, count=1, flags=re.S)
    indice.write_text(html, encoding="utf-8")
    log("✅ Pestaña Grids actualizada en docs/index.html")


def datos_demo():
    d = json.loads((PLANTILLAS / "demo.json").read_text(encoding="utf-8"))
    d["x"]["generado"] = datetime.now(timezone.utc).isoformat()
    for n in d["noticias"]:
        n.setdefault("ts", 0)
    return d


def datos_reales(cfg):
    from src import analista, calendario, cripto_analista, cripto_datos, mercados, noticias, se_habla, telegram

    fallos = []
    tz = cfg.get("zona_horaria", "America/Montevideo")
    modelo = cfg.get("modelo", "sonnet")

    log("Calendario…")
    cal = paso("Calendario (ForexFactory)", lambda: calendario.obtener(cfg, tz), fallos, [])
    log("Noticias…")
    nots, f = noticias.obtener(cfg.get("fuentes_rss", {}), cfg.get("horas_atras", 18))
    fallos += [f"Noticias {x}" for x in f]
    log("Mercados…")
    mer, f = mercados.obtener(cfg.get("mercados", {}))
    fallos += [f"Mercados {x}" for x in f]

    log("Claude analiza el día…")
    analisis = paso("Análisis de Claude", lambda: analista.analizar(cal, nots, mer, list(fallos), modelo), fallos)

    # --- Telegram 24 h (lo usan Lo que se habla, Cripto y Tendencia) ---
    cr = cfg.get("cripto", {})
    sh = cfg.get("se_habla", {})
    horas_tg = sh.get("horas_telegram", 24)
    log("Telegram…")
    tg = paso("Telegram 24 h", lambda: telegram.leer(cr.get("telegram", []), horas_tg), fallos, [])

    # --- Pestaña Lo que se habla ---
    log(f"Lo que se habla: Claude resume ({len(tg)} mensajes de Telegram + blogs)…")
    x = paso("Lo que se habla", lambda: se_habla.generar(
        cr.get("telegram", []), sh.get("blogs_rss", {}), modelo, horas_tg, sh.get("dias_blogs", 7), tg), fallos)

    # --- Pestaña Cripto ---
    log("Cripto: datos…")
    datos_cripto = paso("Datos cripto", lambda: cripto_datos.recolectar(
        cr.get("activos"), cr.get("info"), cfg.get("sectores")), fallos)
    cripto = None
    if datos_cripto:
        log(f"Cripto: Claude puntúa ({len(tg)} mensajes de Telegram)…")
        cripto = paso("Análisis cripto", lambda: cripto_analista.analizar(
            datos_cripto, noticias.titulares(nots), tg, modelo), fallos)

    # --- Pestaña Tendencia ---
    from src import tendencia_analista, tendencia_datos
    log("Tendencia: datos (CoinGecko, DefiLlama, yfinance; tarda ~1-2 min por el límite de CoinGecko)…")
    datos_tend = paso("Datos tendencia", tendencia_datos.recolectar, fallos, {})
    for k in ("cripto_error", "acciones_error"):
        if datos_tend.get(k):
            fallos.append(f"Tendencia {k.split('_')[0]}: {datos_tend[k]}")
    tendencia = None
    if datos_tend.get("candidatas") or datos_tend.get("acciones"):
        log("Tendencia: Claude puntúa…")
        titulares = noticias.titulares(nots)
        for a in datos_tend.get("acciones", []):
            titulares += [f"[{a['ticker']}] {t}" for t in a.get("titulares", []) if t]
        tendencia = paso("Análisis tendencia", lambda: tendencia_analista.analizar(
            datos_tend, titulares, tg, modelo), fallos)

    # --- Pestaña Grids --- (si ya se hizo el cálculo de las 11:35, no se pisa)
    grids = grids_de_hoy(cfg) or paso("Grids", lambda: calcular_grids(cfg, "informe", noticias.titulares(nots)), fallos)

    return {"calendario": cal, "noticias": nots, "mercados": mer, "analisis": analisis,
            "x": x, "datos_cripto": datos_cripto, "cripto": cripto,
            "datos_tend": datos_tend, "tendencia": tendencia, "grids": grids, "fallos": fallos}


def _hora_local(x, cfg):
    """Hora (Montevideo) en que se generó el resumen de "Lo que se habla"."""
    try:
        f = datetime.fromisoformat(x["generado"]).astimezone(ZoneInfo(cfg.get("zona_horaria", "America/Montevideo")))
        return f.strftime("%d/%m %H:%M")
    except Exception:  # noqa: BLE001
        return ""


def formato_precio(x):
    """Precio legible: 62,150.00 · 1.2345 · 0.000123."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "—"
    if x >= 1000:
        return f"{x:,.2f}"
    if x >= 1:
        return f"{x:,.4f}".rstrip("0").rstrip(".") if x < 10 else f"{x:,.2f}"
    if x >= 0.0001:
        return f"{x:.6f}".rstrip("0").rstrip(".")
    return f"{x:.10f}".rstrip("0").rstrip(".")  # sin notación científica (ej. 0.00000145)


def render(d, cfg, demo, ahora, prefijo=""):
    archivos = sorted((p.stem for p in ARCHIVO.glob("*.html")), reverse=True)[:14] if ARCHIVO.exists() else []
    env = Environment(loader=FileSystemLoader(PLANTILLAS), autoescape=select_autoescape(["html", "j2"]))
    env.filters["usd"] = formato_precio
    env.filters["pct"] = lambda v: "<1" if v < 1 else f"{v:.0f}"
    return env.get_template("informe.html.j2").render(
        demo=demo,
        fecha=d.get("fecha") or ahora.strftime("%d/%m/%Y"),
        generado=d.get("generado") or ahora.strftime("%d/%m/%Y %H:%M"),
        calendario=d["calendario"] or [],
        noticias=d["noticias"] or [],
        mercados=d["mercados"] or [],
        analisis=d["analisis"],
        fallos=d.get("fallos") or [],
        x=d.get("x"),
        x_generado=_hora_local(d.get("x"), cfg),
        cripto=d["cripto"],
        datos_cripto=d["datos_cripto"],
        datos_tend=d.get("datos_tend") or {},
        tendencia=d.get("tendencia"),
        grids=d.get("grids"),
        capital_usd=((cfg or {}).get("grids") or {}).get("capital_usd", 1000),
        archivos=archivos,
        prefijo=prefijo,
    )


def main():
    ap = argparse.ArgumentParser(description="Radar Macro")
    ap.add_argument("--demo", action="store_true", help="datos ficticios, sin Claude")
    ap.add_argument("--si-falta", action="store_true",
                    help="(tarea programada) solo genera si es día hábil, ya son las 7:00 y todavía no hay informe de hoy")
    ap.add_argument("--solo", choices=["grids"], help="recalcula solo esa pestaña")
    args = ap.parse_args()

    load_dotenv(RAIZ / ".env")
    cfg = yaml.safe_load((RAIZ / "config.yaml").read_text(encoding="utf-8"))
    url_publica = os.getenv("URL_PUBLICA") or cfg.get("url_publica", "")

    candado = None if args.demo else con_candado()  # noqa: F841  (se mantiene hasta el final)

    if args.solo:
        hoy = datetime.now(ZoneInfo(cfg.get("zona_horaria", "America/Montevideo")))
        if args.si_falta and (hoy.weekday() >= 5 or (hoy.hour, hoy.minute) < (11, 35) or grids_de_hoy(cfg)):
            log("Nada que hacer: fin de semana, antes de las 11:35 o los grids de hoy ya están.")
            sys.exit(3)
        solo_grids(cfg)
        return

    if args.si_falta:
        hoy = datetime.now(ZoneInfo(cfg.get("zona_horaria", "America/Montevideo")))
        if hoy.weekday() >= 5 or hoy.hour < 7 or (ARCHIVO / f"{hoy:%Y-%m-%d}.html").exists():
            log("Nada que hacer: fin de semana, antes de las 7:00 o el informe de hoy ya existe.")
            sys.exit(3)

    d = datos_demo() if args.demo else datos_reales(cfg)
    ahora = datetime.now(ZoneInfo(cfg.get("zona_horaria", "America/Montevideo")))

    DOCS.mkdir(exist_ok=True)
    (DOCS / ".nojekyll").touch()
    if not args.demo:
        d["fecha"], d["generado"] = ahora.strftime("%d/%m/%Y"), ahora.strftime("%d/%m/%Y %H:%M")
        guardar_datos(d)
        # primero el archivo del día, así aparece en la lista de links del index
        ARCHIVO.mkdir(exist_ok=True)
        (ARCHIVO / f"{ahora:%Y-%m-%d}.html").write_text(render(d, cfg, False, ahora, "../"), encoding="utf-8")
    (DOCS / "index.html").write_text(render(d, cfg, args.demo, ahora), encoding="utf-8")
    log(f"✅ docs/index.html generado{' (DEMO)' if args.demo else ''}")

    if not args.demo:
        log(f"📁 docs/archivo/{ahora:%Y-%m-%d}.html")
        if d["analisis"]:
            from src import aviso
            try:
                if aviso.enviar(d["analisis"], url_publica):
                    log("📨 Aviso enviado por Telegram")
            except Exception as e:  # noqa: BLE001
                log(f"⚠️  Telegram falló: {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
