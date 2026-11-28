"""Claude explica el líder, puntúa candidatas (top 3) y explica las acciones ganadoras."""
import json

from src.llm import pedir_json

SISTEMA = """Sos un analista de cripto y bolsa. Te paso datos ya calculados y titulares del día.
Tareas:
1) LÍDER CRIPTO: explicá en 1-2 frases por qué subió. Si no hay noticia que lo explique, decí
   "sin noticia clara: posible movimiento técnico o especulativo" y advertí si subió mucho con poca capitalización.
2) TOP 3 CRIPTO: puntuá CADA candidata del 1 al 10 en:
   - FUNDAMENTAL: uso real, TVL/fees (DefiLlama), desarrollo (commits), categoría, noticias de fondo.
   - TÉCNICO: SOLO con los indicadores dados (medias, RSI, MACD, volumen, distancia a máximos).
     RSI > 75 tras una suba fuerte = riesgo de sobrecompra, no sumes puntos por eso.
   - PERCEPCIÓN DEL PÚBLICO: votos positivos, usuarios en watchlist, si está en trending, tono de noticias/Telegram.
   Escala: 1-2 muy malo · 3-4 malo · 5-6 neutral · 7-8 bueno · 9-10 excelente.
   Si falta un dato (null o "error"), decilo y no lo inventes; con datos insuficientes poné 5.
   Elegí las 3 con mejor combinación equilibrada (no premies solo el hype).
3) ACCIONES: para cada una, 1-2 frases de por qué subió según los titulares. Si no hay titulares claros, decilo.
No inventes cifras. Español rioplatense, frases cortas.
Respondé SOLO JSON válido:
{
 "lider": {"porque": "...", "riesgo": "1 frase"},
 "top3": [
   {"id": "id de CoinGecko tal cual te lo paso",
    "fundamental": {"puntaje": n, "porque": "..."},
    "tecnico": {"puntaje": n, "porque": "..."},
    "percepcion": {"puntaje": n, "porque": "..."},
    "resumen": "1 frase"}
 ],
 "acciones": [{"ticker": "...", "porque": "..."}]
}"""

CRITERIOS = ("fundamental", "tecnico", "percepcion")


def analizar(datos, titulares, telegram, modelo):
    contenido = (
        "DATOS:\n" + json.dumps(datos, ensure_ascii=False, default=str)
        + "\n\nTITULARES DEL DÍA:\n" + "\n".join(f"- {t}" for t in titulares[:60])
        + "\n\nTELEGRAM 24 h:\n" + "\n".join(f"- {t}" for t in telegram[:60])
    )
    res = pedir_json(SISTEMA, contenido, modelo)
    # puntaje general calculado en Python; unir con los datos de mercado de cada candidata
    por_id = {c["id"]: c for c in datos.get("candidatas", [])}
    top = []
    for t in res.get("top3", []):
        if t.get("id") not in por_id:
            continue  # descartar ids que no estén entre las candidatas
        ps = []
        for k in CRITERIOS:
            t[k]["puntaje"] = max(1, min(10, int(round(float(t[k]["puntaje"])))))
            ps.append(t[k]["puntaje"])
        t["general"] = round(sum(ps) / 3, 1)
        t["mercado"] = por_id[t["id"]]
        top.append(t)
    res["top3"] = sorted(top, key=lambda x: x["general"], reverse=True)[:3]
    return res
