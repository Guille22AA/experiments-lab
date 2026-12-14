"""Lectura de precios: huecos de Yahoo y conversión a euros."""
import copy
import math
from unittest import mock

import pandas as pd

import bot
import config
import prices
import storage
import strategy
from tests.base import PRECIOS_CRIPTO, PruebaBot

CAMBIO = 1.1            # dólares por euro
CIERRES = {"EURUSD=X": CAMBIO, "^STOXX50E": 6000.0}
MONEDAS = {"^STOXX50E": "EUR"}


class YahooFalso:
    """Imita yf.Ticker. La fila de hoy viene vacía, como pasa de verdad."""

    def __init__(self, ticker):
        self.ticker = ticker
        self.history_metadata = {"currency": MONEDAS.get(ticker, "USD")}

    def history(self, **_):
        return pd.DataFrame({"Close": [CIERRES.get(self.ticker, 100.0), math.nan]})


class PreciosBroker(PruebaBot):
    def setUp(self):
        super().setUp()
        self.simular(mock.patch("yfinance.Ticker", YahooFalso))

    def test_un_hueco_de_yahoo_usa_el_ultimo_precio_bueno(self):
        precios = prices.precios_broker(storage.estado_inicial())
        self.assertEqual(set(precios), {a["simbolo"] for a in config.ACTIVOS["broker"]})
        self.assertTrue(all(math.isfinite(p) for p in precios.values()), precios)

    def test_cada_activo_se_convierte_desde_su_moneda(self):
        precios = prices.precios_broker(storage.estado_inicial())
        self.assertAlmostEqual(precios["SP500"], 100 / CAMBIO)    # en dólares
        self.assertAlmostEqual(precios["EUSTX"], 6000.0)          # ya en euros


class CorreccionDeDivisa(PruebaBot):
    """Abrir un estado guardado cuando todo se trataba como dólares."""

    def setUp(self):
        super().setUp()
        self.simular(mock.patch("yfinance.Ticker", YahooFalso))

        estado = storage.estado_inicial()
        datos = estado["wallets"]["broker"]
        for activo in config.ACTIVOS["broker"]:
            simbolo = activo["simbolo"]
            precio = CIERRES.get(activo["id"], 100.0) / CAMBIO    # el cálculo antiguo
            self.poner_precio(estado, "broker", simbolo, precio)
            datos["posiciones"].append({
                "simbolo": simbolo, "id_fuente": activo["id"], "cubo": "seguro",
                "cantidad": 400 / precio, "precio_entrada": precio,
                "precio_maximo": precio, "parcial_hecho": False,
                "importe": 400.0, "abierta": ""})
        strategy.actualizar_referencia(estado, "broker")
        del estado["divisas_por_corregir"]      # los estados antiguos no la tienen
        self.estado = storage.migrar(estado)

    def leer_precios(self):
        for simbolo, precio in prices.precios_broker(self.estado).items():
            self.poner_precio(self.estado, "broker", simbolo, precio)

    def test_el_valor_no_da_un_salto(self):
        total = strategy.valor_total(self.estado, "broker")
        referencia = strategy.valor_referencia(self.estado, "broker")
        self.leer_precios()
        self.assertAlmostEqual(self.estado["precios"]["EUSTX"]["precio"], 6000.0)
        self.assertAlmostEqual(strategy.valor_total(self.estado, "broker"), total)
        self.assertAlmostEqual(
            strategy.valor_referencia(self.estado, "broker"), referencia)

    def test_solo_se_corrige_una_vez(self):
        self.assertIn("EUSTX", self.estado["divisas_por_corregir"])
        self.leer_precios()
        self.assertEqual(self.estado["divisas_por_corregir"], [])

        antes = copy.deepcopy(self.estado["wallets"]["broker"]["posiciones"])
        self.estado = storage.migrar(self.estado)
        self.leer_precios()
        self.assertEqual(self.estado["wallets"]["broker"]["posiciones"], antes)


class CicloCompleto(PruebaBot):
    def test_un_precio_vacio_no_tumba_el_ciclo(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        estado["ultimo_escaneo"] = storage.ahora()      # no toca escanear
        lecturas = {"crypto": {**PRECIOS_CRIPTO, "BTC": math.nan}, "broker": {}}
        self.simular(mock.patch.object(prices, "leer_todos", lambda _: (lecturas, [])))
        self.simular(mock.patch.object(
            prices, "cierres_diarios_cripto", lambda _id: [100.0] * 200))

        bot.un_ciclo(estado)

        self.assertEqual(estado["precios"]["BTC"]["precio"], PRECIOS_CRIPTO["BTC"])
        self.assertEqual(set(self.cartera(estado)), set(PRECIOS_CRIPTO))
        self.assertTrue(config.STATE_FILE.exists())
