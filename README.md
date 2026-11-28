# 📡 Radar Macro

Un informe de inteligencia de mercado que se genera cada mañana (7:00 Montevideo), no un simple agregador de noticias.

> ⚠️ Herramienta de análisis informativo, no recomendación de inversión.

## Qué hace

1. **Calendario económico** (ForexFactory): eventos de hoy y mañana con consenso y dato previo.
2. **Noticias** de las últimas 18 h por RSS (Fed, BCE, CNBC, MarketWatch, FT, Investing.com, Yahoo Finance, CoinDesk).
3. **Mercados** (yfinance): DXY, bono a 10 años, futuros del S&P y el Nasdaq, VIX, BTC, ETH, oro, petróleo, EUR/USD y USD/JPY.
4. **Claude analiza** todo y separa lo que **mueve el mercado** (puntaje 1–5) del **ruido**; para cada dato clave dice qué espera el mercado, qué número sería sorpresa y cómo reaccionarían **dólar, bonos, Nasdaq y Bitcoin**.
5. Genera una **página web** (`docs/index.html`, mobile-first, modo oscuro) y, si se configura, manda un **aviso por Telegram**.
6. Guarda historial en `docs/archivo/AAAA-MM-DD.html`.
7. Si una fuente falla, el informe se genera igual con el resto (y lo avisa al pie).

La página tiene cinco pestañas: **📰 Noticias** (el informe), **🗣️ Lo que se habla**, **₿ Cripto**, **📈 Tendencia** y **🧮 Grids**.

## Cómo usa Claude (sin API, con tu suscripción)

El informe **no usa la API de Anthropic ni `ANTHROPIC_API_KEY`**. Llama a **Claude Code en modo headless** (`claude -p`) en tu PC, que usa tu suscripción de Claude. Todo está en `src/llm.py` (`preguntar(sistema, contenido)`): pasa el prompt por stdin, sin herramientas, con timeout de 10 minutos y el modelo de `config.yaml` (`sonnet`).

Requisitos: tener [Claude Code](https://claude.com/claude-code) instalado y con la sesión iniciada (correr `claude` una vez y loguearse). Cada informe hace 5 consultas (Noticias, Lo que se habla, Cripto, Tendencia y Grids), más 1 a las 11:35 (Grids), que cuentan para los límites de uso de tu plan.

## Instalación

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

## Uso

```powershell
generar_grids.bat            # recalcula solo la pestaña Grids, la abre y la sube
generar_informe.bat          # genera el informe, lo abre en el navegador y sube docs\ a GitHub
python main.py --demo        # datos ficticios, sin Claude
python main.py               # solo generar (sin abrir ni subir)
```

El detalle de cada corrida queda en `logs\radar.log`.

## Ejecución automática (Programador de tareas de Windows)

La tarea **"Radar Macro - informe diario"** corre `generar_informe.bat auto`:
- de **lunes a viernes a las 7:00**;
- y **al iniciar sesión**, por si a las 7:00 la compu estaba apagada. En ese caso, solo genera si es día hábil, ya son las 7:00 y todavía no existe el informe de hoy (`docs\archivo\AAAA-MM-DD.html`).

Después de generar, el `.bat` hace commit de `docs\` y lo sube a GitHub, y GitHub Pages lo publica en https://alexnayther.github.io/radar-macro/. Usa el `git` del PATH o, si no hay, el que trae GitHub Desktop.

Para verla o cambiarla: *Inicio → Programador de tareas → Biblioteca*. Para borrarla:

```powershell
Unregister-ScheduledTask -TaskName "Radar Macro - informe diario" -Confirm:$false
```

> El workflow de GitHub Actions se eliminó: en los servidores de GitHub no hay sesión de Claude Code, así que el informe se genera solo en tu PC.

## Configuración (`config.yaml`)

| Clave | Qué es |
|---|---|
| `modelo` | Modelo para `claude -p`: `sonnet` (por defecto), `opus` o `haiku` |
| `horas_atras` | Ventana de noticias RSS |
| `calendario` | Países e impacto mínimo del calendario |
| `mercados` | Activos (nombre → ticker de Yahoo) |
| `fuentes_rss` | Feeds de noticias |
| `se_habla` | Ventanas y blogs de analistas de "Lo que se habla" |
| `cripto` | Activos y canales de Telegram (los usan Cripto, Tendencia y Lo que se habla) |

`.env` (opcional, ver `.env.example`): `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `URL_PUBLICA`.

## Estructura

```
main.py               orquesta todo
generar_informe.bat   genera, abre y sube a GitHub (lo usa la tarea programada)
config.yaml           configuración
requirements.txt
.env.example
src/llm.py            preguntar(): Claude Code headless (claude -p)
src/calendario.py     calendario económico
src/noticias.py       titulares RSS
src/mercados.py       precios (yfinance)
src/analista.py       análisis con Claude (prompt en la variable SISTEMA)
src/se_habla.py       resumen de "Lo que se habla"
src/aviso.py          Telegram (bot)
src/telegram.py       lectura de canales públicos de Telegram
src/cripto_datos.py   velas, indicadores, derivados, sentimiento, on-chain
src/cripto_analista.py  puntajes cripto con Claude
src/tendencia_datos.py  líder cripto, candidatas y acciones ganadoras
src/tendencia_analista.py  explicaciones y top 3 con Claude
src/grids_datos.py    indicadores, liquidez estimada y propuesta de grid
src/grids_prob.py     probabilidades con opciones de Deribit
src/grids_analista.py revisión de Claude + validación en Python
docs/data/*.json      datos de cada pestaña (para regenerar una sola)
templates/            diseño HTML (informe.html.j2) + datos demo (demo.json)
```

## 🗣️ Lo que se habla

Resumen hecho por Claude, **durante el informe diario**, de lo más relevante que publicaron tus fuentes: canales públicos de Telegram de las **últimas 24 h** y blogs de analistas de los **últimos 7 días** (son tesis, no breaking news). La pestaña muestra la hora en que se generó. No usa la API de X (es paga): lee las mismas fuentes gratis desde la vista pública de Telegram (`https://t.me/s/<canal>`) y los RSS.

Fuentes verificadas con `curl` (19/11/2026):

| Cuenta en X | Fuente | Estado |
|---|---|---|
| @WatcherGuru | TG `watcherguru` | ✅ |
| @WuBlockchain | TG `wublockchainenglish` | ✅ |
| @WhaleAlert | TG `whale_alert_io` | ✅ |
| @Cointelegraph | TG `cointelegraph` | ✅ |
| @zachxbt | TG `investigations` | ✅ (publica cada pocos días) |
| @lookonchain | TG `lookonchainchannel` | ✅ (canal "Lookonchain"; `lookonchain` no tiene vista pública) |
| @tier10k | — | ❌ omitido: sin canal público legible |
| @VitalikButerin | `vitalik.eth.limo/feed.xml` | ✅ |
| @LynAldenContact | `lynalden.com/feed/` | ✅ |
| @Checkmatey | `checkonchain.substack.com/feed` | ✅ |
| @RaoulGMI | `raoulpal.substack.com/feed` | ✅ |
| @woonomic | — | ❌ omitido: Substack sin publicaciones |
| @hasufl | — | ❌ omitido: último post ago-2025 |
| @saylor | — | ❌ omitido: no tiene blog con RSS |
| @aantonop | — | ❌ omitido: último post 2020 |

Para cambiar fuentes: `cripto.telegram` y `se_habla.blogs_rss` en `config.yaml`.

## ₿ Cripto

En cada informe diario muestra, para **BTC, ETH, HYPE y NEAR** (lista en `config.yaml` → `cripto.activos`), tres puntajes del 1 al 10:

| Criterio | Qué mide | Datos |
|---|---|---|
| **Fundamental** | Salud de la red/protocolo y noticias de fondo | Noticias + Telegram 24 h, hashrate (BTC), TVL (ETH), fees de Hyperliquid (HYPE); NEAR: TVL y variación 30 d, fees/ingresos de la red y del ecosistema (NEAR Intents), commits de 4 semanas en GitHub |
| **Técnico** | Estructura del precio | Velas diarias: SMA 20/50/200, RSI 14, MACD, distancia a máximos, volumen, soportes/resistencias |
| **Sentimiento** | Posicionamiento | Fear & Greed, funding y open interest (Hyperliquid; si una moneda no está, Binance futuros), tono de noticias, ánimo del sector (NEAR: monedas de IA en CoinGecko) |

Para agregar o quitar monedas, editá `cripto.activos`; en `cripto.info` va el nombre, el sector y de dónde sacar el fundamental (`hashrate`, `tvl_chain`, `fees`, `fees_ecosistema`, `github`). CoinGecko ya no publica `developer_data`, por eso los commits salen de la API pública de GitHub.

Escala: 1–2 muy bajista · 3–4 bajista · 5–6 neutral · 7–8 alcista · 9–10 muy alcista. La euforia extrema se trata como riesgo, no como 10 automático.

- Los indicadores técnicos se **calculan en Python** (`src/cripto_datos.py`); Claude solo los interpreta. El puntaje general (promedio) también se calcula en Python.
- Fuentes gratis, sin API key: API de Hyperliquid (velas, funding, OI), alternative.me (Fear & Greed), DefiLlama (TVL, fees), mempool.space (hashrate).
- Si una fuente falla, el informe sale igual y Claude lo menciona. Si falla todo el bloque, la pestaña dice "No disponible hoy".

Probar los datos:

```bash
python -c "from src import cripto_datos; import json; print(json.dumps(cripto_datos.recolectar(), indent=1, default=str))"
```

## 📈 Tendencia

Se genera en el informe diario, como la pestaña Cripto. Tiene dos apartados:

**🪙 Cripto en tendencia**
- **🏆 Líder del día:** la cripto que más subió en 24 h dentro del top 250 de CoinGecko, con capitalización ≥ US$500 M y volumen ≥ US$20 M, sin stablecoins ni tokens wrapped/staked/tokenizados. Claude explica por qué subió usando las noticias y Telegram; si no hay noticia, lo dice.
- **🥇 Top 3:** de unas 15 candidatas (las 8 mejores a 7 días + CoinGecko Trending + BTC, ETH, SOL y HYPE), Python calcula el técnico (RSI, MACD, medias, volumen) y junta fundamentales (TVL y fees de DefiLlama, commits) y percepción (votos y watchlist de CoinGecko, trending). Claude puntúa Fundamental, Técnico y Percepción (1–10) y elige las 3 más equilibradas. El puntaje general (promedio) se calcula en Python.

**📊 Acciones: top 3 de la última sesión**
- Las 3 que más subieron en la última sesión de EE. UU. (screener `day_gainers` de yfinance), con capitalización ≥ US$2.000 M, precio ≥ US$5 y volumen ≥ 1 M. Claude explica la suba con los titulares de `yf.Ticker(t).news`.

Notas:
- Todo gratis (CoinGecko público, DefiLlama, yfinance). CoinGecko limita a ~30 pedidos/min: hay pausas de 2,5 s, reintentos con espera creciente ante un 429 y caché en memoria. Normalmente tarda 2–3 minutos, pero si CoinGecko limita (por ejemplo, después de varias corridas seguidas) puede llegar a 10 minutos.
- Además de los filtros por símbolo y nombre, se excluyen las categorías de CoinGecko de stablecoins, oro tokenizado y RWA, y cualquier activo que casi no se movió en 7 y 30 días (stablecoins nuevas, préstamos tokenizados).
- El overview de fees de DefiLlama ya no trae `gecko_id`: se cruza por slug/nombre con `/protocols`.
- Si una fuente falla, esa parte muestra "No disponible hoy" y el resto sale igual.

Probar los datos:

```bash
python -c "from src import tendencia_datos as t; import json; print(json.dumps(t.recolectar(), indent=1, default=str)[:3000])"
```

## 🧮 Grids

Para **BTC, HYPE, ZEC y NEAR**, un veredicto (abrir / con cuidado / no abrir) y los parámetros de un grid bot de Binance: tipo, rango, cantidad de grids, modo, stop loss, take profit, apalancamiento máximo (BTC 3x, HYPE, ZEC y NEAR 2x) y duración. Cada moneda trae un grid diario y uno semanal, el rango de la semana anterior y la proyección de la próxima.

Las monedas se eligen en `config.yaml` → `grids.monedas`, sin tocar el código. En `grids.info` va el nombre, el sector y el apalancamiento máximo de cada una (si una moneda no tiene info, se la trata como altcoin volátil: máximo 2x). En `sectores` (compartido con la pestaña Cripto) se configura el ánimo de cada sector (categoría de CoinGecko) y las palabras para buscar sus titulares del día (hoy: IA, para NEAR). Si Binance no tiene algún dato de una moneda, se usa Hyperliquid como respaldo y la tarjeta lo aclara.

> Herramienta informativa. Los grids pierden en tendencias fuertes. No es recomendación de inversión. El programa no opera ni se conecta a tu cuenta.

- **Horario:** lunes a viernes a las 11:35 (Montevideo), tarea "Radar Macro - grids". También al iniciar sesión, si a esa hora la compu estaba apagada. El informe de las 7:00 la calcula con la nota "Se actualiza a las 11:35".
- **Datos:** API pública de Binance (spot y futuros), con Hyperliquid como respaldo de velas. Los cuatro pares existen en spot y en futuros (verificado el 24/11/2026).
- **Niveles:** los calcula Python (`src/grids_datos.py`). Claude los revisa, y Python rechaza lo que no cumpla las reglas o no salga de los datos (tolerancia 0,5 %); en ese caso usa la propuesta base y lo marca "Ajustado automáticamente".
- **Liquidez:** es una estimación (muros del libro + liquidaciones 10x/25x/50x desde los swings de 72 h). Binance solo entrega una parte del libro: en BTC, unos ±2,5 %.
- **Stop loss:** detrás de la zona fuerte más cercana bajo el rango, si está a menos de 1 ATR diario; si no, a 0,5 ATR de 4 h. Al revés en Short.
- **Probabilidad:** con las opciones de Deribit (BTC y HYPE) se estima la chance de tocar cada borde, el stop y el take profit en la duración recomendada. ZEC y NEAR no tienen opciones ahí: se usa la volatilidad histórica de 7 días, que no es una probabilidad de mercado. Entra en el ancho del rango base (promedio entre ATR y 2 desvíos esperados), se la pasa a Claude, y con más de 35 % de tocar el stop el veredicto no puede ser "Abrir". Supone precio sin tendencia. (Polymarket y Kalshi no se usan: la red los bloquea.)
- **Neutral:** pierde para los dos lados, así que lleva stop inferior y stop superior.
- **Pérdida máxima:** supone capital repartido en partes iguales entre los grids y precio directo al stop. No incluye ganancias de grids, comisiones, funding ni deslizamiento.

Verificar la tarea:

```powershell
Get-ScheduledTask -TaskName "Radar Macro - grids" | Get-ScheduledTaskInfo
```

## En la nube (sin tu PC prendida)

El workflow `.github/workflows/informe.yml` genera todo en GitHub con **tu suscripción de Claude** (no la API):
- Lunes a viernes **7:05** (Montevideo): informe completo · **11:40**: solo la pestaña Grids.
- A mano: pestaña **Actions → Informe diario → Run workflow** (elegís `informe` o `grids`). Funciona desde la app de GitHub en el celular.

Configuración (una sola vez):
1. En tu PC: `claude setup-token` → copiá el token (`sk-ant-oat01-…`).
2. GitHub → **Settings → Secrets and variables → Actions → New repository secret**: `CLAUDE_CODE_OAUTH_TOKEN` = el token.
3. **Settings → Pages**: Deploy from a branch · `main` · `/docs`.

Notas:
- Los servidores de GitHub están en EE. UU. y `api.binance.com` los bloquea: los datos spot salen de `data-api.binance.vision` (mismo formato). Los de futuros de Binance pueden fallar allí; se usa Hyperliquid como respaldo.
- La página se puede instalar como app (manifest + service worker) y muestra el último informe guardado si no hay conexión.
- Si también usás las tareas programadas de tu PC, los `.bat` primero traen lo que publicó la nube y no repiten el informe.
