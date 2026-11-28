"""Claude puntúa fundamental / técnico / sentimiento para cada activo de config.yaml → cripto.activos."""
import json

from src.llm import pedir_json

SISTEMA = """Sos un analista cripto. Con los datos que te paso (indicadores ya calculados, derivados,
Fear & Greed, on-chain, ánimo por sector y noticias de las últimas 24 h) puntuá CADA activo de "activos"
(hoy BTC, ETH, HYPE y NEAR) en tres criterios, del 1 al 10:

- FUNDAMENTAL: salud de la red/protocolo y noticias de fondo (adopción, ETFs, regulación, hackeos,
  hashrate en BTC, TVL/actividad en ETH, fees/ingresos y buybacks en HYPE; en NEAR: TVL y su variación
  de 30 d, fees e ingresos de la red y del ecosistema con NEAR Intents, y commits de 4 semanas contra
  las 4 anteriores).
- TÉCNICO: estructura del precio. Usá SOLO los indicadores dados (medias, RSI, MACD, volumen, niveles).
- SENTIMIENTO: posicionamiento y ánimo (Fear & Greed, funding, open interest, tono de noticias).
  Extremos de euforia (F&G > 80, funding anual muy alto) son RIESGO de corrección: no puntúes 9-10
  solo por euforia; explicá el riesgo. Miedo extremo puede ser oportunidad contraria: decilo.
- SECTOR: NEAR pertenece al sector IA (cada activo trae su "sector"). En su fundamental y su sentimiento
  considerá también las noticias de IA (NEAR AI, alianzas, lanzamientos, chips, grandes empresas de IA)
  y el ánimo general de las monedas de IA ("sectores" → "IA": cambio 24 h de la categoría en CoinGecko),
  no solo las noticias de la red. Si no hay noticias de IA en los datos, decilo; no las inventes.

Escala: 1-2 muy bajista · 3-4 bajista · 5-6 neutral · 7-8 alcista · 9-10 muy alcista.
Sé consistente: si no hay datos suficientes para un criterio, poné 5 y decí "sin datos suficientes".
Si un bloque de datos trae "error", decí qué falta (ej.: "sin dato de funding").
No inventes cifras: usá solo las que te paso. Español rioplatense, frases cortas.

Respondé SOLO JSON válido:
{
 "resumen_dia": "1-2 frases sobre el mercado cripto hoy",
 "activos": {
  "BTC": {
   "fundamental": {"puntaje": 1-10, "porque": "1 frase"},
   "tecnico":     {"puntaje": 1-10, "porque": "1 frase"},
   "sentimiento": {"puntaje": 1-10, "porque": "1 frase"},
   "sesgo": "alcista | bajista | neutral",
   "niveles": {"soporte": número, "resistencia": número},
   "vigilar": "qué evento o nivel mirar hoy"
  },
  "ETH": {...}, "HYPE": {...}, "NEAR": {...}   (una entrada por cada activo de "activos")
 }
}"""


def analizar(datos_cripto, noticias, telegram, modelo):
    contenido = (
        "DATOS DE MERCADO:\n" + json.dumps(datos_cripto, ensure_ascii=False, default=str)
        + "\n\nNOTICIAS (24 h):\n" + "\n".join(f"- {n}" for n in noticias[:60])
        + "\n\nTELEGRAM (24 h):\n" + "\n".join(f"- {t}" for t in telegram[:60])
    )
    res = pedir_json(SISTEMA, contenido, modelo)
    # solo los activos pedidos, en el orden de config.yaml
    pedidos = list((datos_cripto or {}).get("activos") or {})
    if pedidos:
        res["activos"] = {c: res["activos"][c] for c in pedidos if c in res.get("activos", {})}
    # el puntaje general se calcula en Python, no lo decide Claude
    for a in res["activos"].values():
        ps = []
        for k in ("fundamental", "tecnico", "sentimiento"):
            a[k]["puntaje"] = max(1, min(10, int(round(float(a[k]["puntaje"])))))
            ps.append(a[k]["puntaje"])
        a["general"] = round(sum(ps) / 3, 1)
    return res
