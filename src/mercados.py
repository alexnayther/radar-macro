"""Precios con yfinance. Cada activo tolera fallos por separado."""
import yfinance as yf


def obtener(activos):
    """activos: {nombre: ticker}. Devuelve (lista, fallos)."""
    out, fallos = [], []
    for nombre, ticker in activos.items():
        try:
            h = yf.Ticker(ticker).history(period="10d", interval="1d", auto_adjust=False)
            h = h.dropna(subset=["Close"])
            if len(h) < 2:
                raise ValueError("sin datos")
            ult, ant = float(h["Close"].iloc[-1]), float(h["Close"].iloc[-2])
            sem = float(h["Close"].iloc[0])
            out.append({
                "nombre": nombre,
                "ticker": ticker,
                "precio": round(ult, 4),
                "var_1d": round((ult / ant - 1) * 100, 2),
                "var_semana": round((ult / sem - 1) * 100, 2),
            })
        except Exception as ex:  # noqa: BLE001
            fallos.append(f"{nombre} ({ticker}): {ex}")
    return out, fallos
