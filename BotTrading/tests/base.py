"""
Base común de las pruebas.

Dos garantías, para poder lanzarlas con el bot en marcha:
  - Nunca tocan data/: todas las rutas de config apuntan a una carpeta temporal.
  - Nunca salen a internet: cualquier petición sin simular hace fallar la prueba.
"""
import gc
import logging
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

import config
import storage
import strategy

# Precios inventados, del mismo orden que los reales.
PRECIOS_CRIPTO = {"BTC": 50000.0, "ETH": 1500.0, "SOL": 60.0,
                  "BNB": 450.0, "XRP": 0.8, "USDC": 0.93}


def _sin_red(*args, **kwargs):
    raise AssertionError(f"Una prueba ha intentado salir a internet: {args}")


class PruebaBot(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        # storage deja que Python cierre por su cuenta cada conexión a SQLite.
        # Windows no borra un archivo abierto, así que aquí se fuerza el cierre.
        self.addCleanup(gc.collect)
        self.datos = Path(carpeta.name)

        # Se mueven todas las rutas que cuelgan de data/, no una lista escrita
        # a mano: así, si mañana se añade otro archivo, también queda a salvo.
        original = config.DATA_DIR
        rutas = {nombre: self.datos / valor.relative_to(original)
                 for nombre, valor in vars(config).items()
                 if isinstance(valor, Path) and valor.is_relative_to(original)}
        self.simular(mock.patch.multiple(config, **rutas))

        self.simular(mock.patch("requests.get", _sin_red))
        self.simular(mock.patch("yfinance.Ticker", _sin_red))

        # Ese cierre tardío también llenaría la pantalla de avisos.
        avisos = warnings.catch_warnings()
        avisos.__enter__()
        self.addCleanup(avisos.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)

        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

        storage.preparar_bd()

    def simular(self, parche):
        """Aplica un parche y lo deshace al acabar la prueba."""
        self.addCleanup(parche.stop)
        return parche.start()

    # --- Ayudas para montar situaciones --------------------------------
    def estado_cripto(self, **precios_extra):
        estado = storage.estado_inicial()
        for simbolo, precio in {**PRECIOS_CRIPTO, **precios_extra}.items():
            self.poner_precio(estado, "crypto", simbolo, precio)
        return estado

    def poner_precio(self, estado, wallet, simbolo, precio):
        estado["precios"][simbolo] = {"precio": precio, "wallet": wallet, "ts": ""}

    def poner_tendencia(self, estado, fuera=()):
        """Da por leída la tendencia de hoy, con esas monedas por debajo."""
        datos = estado["wallets"]["crypto"]
        datos["tendencia"] = {
            a["simbolo"]: {"fecha": "", "dias": datos["ajustes"]["tendencia_dias"],
                           "id": a["id"], "dentro": a["simbolo"] not in fuera}
            for a in datos["activos"]}

    def cartera(self, estado, wallet="crypto"):
        """{simbolo: valor en euros} de lo que hay comprado."""
        return {p["simbolo"]: strategy.valor_posicion(estado, p)
                for p in estado["wallets"][wallet]["posiciones"]}

    def operaciones(self, wallet="crypto"):
        return len(storage.leer_operaciones(wallet, limite=500))
