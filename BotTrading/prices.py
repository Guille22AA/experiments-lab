"""
Lectura de precios reales.

  Cripto  -> CoinGecko (gratis, sin clave). Devuelve directamente en euros.
  Bróker  -> Yahoo Finance vía yfinance. Cada valor viene en su moneda
             (dólares casi siempre) y se pasa a euros.

Si una fuente falla, se devuelve lo que se haya podido leer y se registra el
fallo. El bot no debe caerse porque una petición vaya mal.
"""
import logging
import math

import requests
import yfinance as yf

import config
import storage

log = logging.getLogger("bot")

COINGECKO = "https://api.coingecko.com/api/v3/simple/price"
MONEDAS = "https://api.coingecko.com/api/v3/coins"
TIMEOUT = 15


def precios_cripto(estado):
    """Devuelve {simbolo: precio_en_euros}."""
    activos = config.activos_de(estado, "crypto")
    ids = ",".join(a["id"] for a in activos)
    respuesta = requests.get(
        COINGECKO,
        params={"ids": ids, "vs_currencies": "eur"},
        timeout=TIMEOUT,
        headers=config.cabeceras_coingecko(),
    )
    respuesta.raise_for_status()
    datos = respuesta.json()

    resultado = {}
    for activo in activos:
        valor = datos.get(activo["id"], {}).get("eur")
        if valor is not None and math.isfinite(float(valor)):
            resultado[activo["simbolo"]] = float(valor)
        else:
            log.warning("CoinGecko no devolvió precio para %s", activo["simbolo"])
    return resultado


def cierres_diarios_cripto(id_fuente, dias=365):
    """
    Cierres diarios en dólares, del más antiguo al más reciente.

    En dólares y no en euros a propósito: la tendencia tiene que medir la
    moneda, no el cambio EUR/USD. En euros, hasta una stablecoin como USDC
    parecería subir y bajar. 365 días es el máximo de la clave gratuita.
    """
    respuesta = requests.get(
        f"{MONEDAS}/{id_fuente}/market_chart",
        params={"vs_currency": "usd", "days": dias, "interval": "daily"},
        timeout=TIMEOUT,
        headers=config.cabeceras_coingecko(),
    )
    respuesta.raise_for_status()
    precios = [float(p) for _, p in respuesta.json().get("prices", []) if p]
    # El último punto es el precio de ahora mismo, no un cierre: se descarta.
    return precios[:-1]


def _ultimo_cierre(datos):
    """
    Último cierre que de verdad tiene precio, o None. Yahoo a veces devuelve
    la fila de hoy vacía (NaN): sin este filtro, ese hueco llegaba hasta la
    base de datos y tumbaba el ciclo entero, sin revisar ningún stop.
    """
    if datos.empty:
        return None
    cierres = datos["Close"].dropna()
    return float(cierres.iloc[-1]) if len(cierres) else None


def _cambio_eur_usd():
    """Cuántos dólares vale un euro. Se usa para pasar el lado bróker a euros."""
    cambio = _ultimo_cierre(yf.Ticker("EURUSD=X").history(period="5d", interval="1d"))
    if not cambio:
        raise RuntimeError("Sin datos de cambio EUR/USD")
    return cambio


def _euros_por_unidad(moneda, cambio):
    """
    Cuántos euros vale una unidad de esa moneda. No todo lo que da Yahoo está
    en dólares: el Euro Stoxx 50 ya viene en euros.
    """
    if moneda == "EUR":
        return 1.0
    if moneda == "USD":
        return 1 / cambio
    if moneda == "GBp":      # Londres cotiza en peniques, no en libras
        return _euros_por_unidad("GBP", cambio) / 100
    valor = _ultimo_cierre(yf.Ticker(f"{moneda}EUR=X").history(period="5d", interval="1d"))
    if not valor:
        raise RuntimeError(f"Sin datos de cambio para {moneda}")
    return valor


def _leer_euros(ticker_yahoo, cambio):
    """(precio en euros, euros por unidad de su moneda), o None sin datos."""
    ticker = yf.Ticker(ticker_yahoo)
    cierre = _ultimo_cierre(ticker.history(period="5d", interval="1d"))
    moneda = (ticker.history_metadata or {}).get("currency")
    # Sin saber la moneda es mejor quedarse con el último precio bueno que
    # arriesgarse a convertirlo mal.
    if not cierre or not moneda:
        return None
    euros = _euros_por_unidad(moneda, cambio)
    return cierre * euros, euros


def precio_broker(ticker_yahoo):
    """Precio en euros de un solo valor, o None si Yahoo no lo da."""
    leido = _leer_euros(ticker_yahoo, _cambio_eur_usd())
    return leido[0] if leido else None


def subidas_broker(meses):
    """
    {ticker: lo que ha subido en esos meses} de todo el universo de rotación.
    Con dividendos incluidos: si no, los bonos parecerían no dar nada.
    """
    sesiones = meses * 21
    datos = yf.download(
        list(config.UNIVERSO_ROTACION), period="2y", interval="1d",
        group_by="ticker", progress=False, auto_adjust=True, threads=True)
    subidas = {}
    for ticker in config.UNIVERSO_ROTACION:
        try:
            cierres = datos[ticker]["Close"].dropna()
        except KeyError:
            continue
        if len(cierres) > sesiones:
            subidas[ticker] = float(cierres.iloc[-1] / cierres.iloc[-1 - sesiones] - 1)
    return subidas


def _a_valorar_broker(estado):
    """
    Todo lo que necesita precio: la lista del usuario (la referencia la sigue
    usando aunque haya rotado), lo elegido en la rotación y lo que aún quede
    en cartera por vender.
    """
    activos = {a["simbolo"]: a["id"] for a in config.activos_de(estado, "broker")}
    for a in config.activos_en_juego(estado, "broker"):
        activos.setdefault(a["simbolo"], a["id"])
    for p in estado["wallets"]["broker"]["posiciones"]:
        if p["cubo"] == "seguro":
            activos.setdefault(p["simbolo"], p["id_fuente"])
    return activos


def precios_broker(estado):
    """
    Devuelve {simbolo: precio_en_euros}. De paso corrige, una sola vez, las
    posiciones guardadas cuando todo se trataba como si fueran dólares.
    """
    cambio = _cambio_eur_usd()
    resultado = {}
    for simbolo, ticker_yahoo in _a_valorar_broker(estado).items():
        try:
            leido = _leer_euros(ticker_yahoo, cambio)
            if not leido:
                log.warning("Yahoo no devolvió datos para %s", simbolo)
                continue
            resultado[simbolo], euros = leido
            storage.corregir_divisa(estado, simbolo, euros * cambio)
        except Exception as e:
            log.warning("Fallo leyendo %s: %s", simbolo, e)
    return resultado


def verificar_id_broker(ticker):
    """
    Comprueba que un ticker de Yahoo Finance devuelve precio, antes de dejar
    que el usuario lo añada a su lista de activos desde el panel.
    """
    try:
        datos = yf.Ticker(ticker).history(period="5d", interval="1d")
        return not datos.empty
    except Exception:
        return False


def leer_todos(estado):
    """
    Devuelve (precios, errores).
    precios = {"crypto": {...}, "broker": {...}}
    """
    precios = {"crypto": {}, "broker": {}}
    errores = []

    try:
        precios["crypto"] = precios_cripto(estado)
    except Exception as e:
        errores.append(config.texto("error_cripto", e=e))
        log.error("Fallo leyendo precios de cripto: %s", e)

    try:
        precios["broker"] = precios_broker(estado)
    except Exception as e:
        errores.append(config.texto("error_broker", e=e))
        log.error("Fallo leyendo precios de bróker: %s", e)

    return precios, errores
