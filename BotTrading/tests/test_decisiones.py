"""La tabla que dice si cada decisión del bot ha salido bien."""
from unittest import mock

import bot
import config
import decisiones
import scanner
import storage
import strategy
from tests.base import PruebaBot

AHORA = "2026-12-23T12:00:00+00:00"


class Decisiones(PruebaBot):
    def setUp(self):
        super().setUp()
        self.estado = storage.estado_inicial()
        self.estado["ultima_consulta"] = AHORA

    def operar(self, tipo, simbolo, precio, importe=100.0, comision=0.0, motivo="prueba"):
        storage.registrar_operacion("crypto", "loteria", tipo, simbolo, importe / precio,
                                    precio, importe, comision, None, None, motivo)

    def precio_hoy(self, simbolo, precio, ts=AHORA):
        self.estado["precios"][simbolo] = {"precio": precio, "wallet": "crypto", "ts": ts}

    def evaluar(self):
        return decisiones.evaluar(self.estado, "crypto")

    def test_comprar_y_que_suba_esta_bien(self):
        self.operar("compra", "AAA", 10.0, comision=1.0)
        self.precio_hoy("AAA", 12.0)
        fila, = self.evaluar()
        self.assertEqual(fila["veredicto"], "bien")
        self.assertAlmostEqual(fila["resultado"], 19.0)     # +20 € menos 1 € de comisión

    def test_vender_y_que_baje_esta_bien(self):
        self.operar("venta", "AAA", 10.0)
        self.precio_hoy("AAA", 8.0)
        fila, = self.evaluar()
        self.assertEqual(fila["veredicto"], "bien")
        self.assertAlmostEqual(fila["resultado"], 20.0)

    def test_vender_y_que_suba_esta_mal(self):
        self.operar("venta", "AAA", 10.0)
        self.precio_hoy("AAA", 12.0)
        fila, = self.evaluar()
        self.assertEqual(fila["veredicto"], "mal")
        self.assertAlmostEqual(fila["resultado"], -20.0)

    def test_un_cambio_minimo_no_es_ni_bien_ni_mal(self):
        self.operar("compra", "AAA", 10.0)
        self.precio_hoy("AAA", 10.05)
        self.assertEqual(self.evaluar()[0]["veredicto"], "igual")

    def test_lo_ya_vendido_se_mide_hasta_la_venta(self):
        self.operar("compra", "AAA", 10.0)
        self.operar("venta", "AAA", 8.0, importe=80.0)
        self.precio_hoy("AAA", 20.0)        # lo que haga después no cambia la compra
        venta, compra = self.evaluar()      # la más reciente va primero
        self.assertTrue(compra["cerrada"])
        self.assertAlmostEqual(compra["resultado"], -20.0)
        self.assertEqual(venta["veredicto"], "mal")

    def test_una_venta_parcial_no_cierra_la_compra(self):
        self.operar("compra", "AAA", 10.0)
        self.operar("venta", "AAA", 20.0, importe=100.0)    # solo la mitad
        self.precio_hoy("AAA", 30.0)
        _, compra = self.evaluar()
        self.assertFalse(compra["cerrada"])
        self.assertAlmostEqual(compra["resultado"], 200.0)

    def test_el_reparto_inicial_no_cuenta(self):
        self.operar("compra", "BTC", 10.0, motivo=config.texto("motivo_inversion_inicial"))
        self.precio_hoy("BTC", 12.0)
        self.assertEqual(self.evaluar(), [])

    def test_con_un_precio_viejo_no_da_veredicto(self):
        self.operar("venta", "AAA", 10.0)
        self.precio_hoy("AAA", 12.0, ts="2026-12-14T17:54:54+00:00")
        fila, = self.evaluar()
        self.assertIsNone(fila["veredicto"])
        self.assertIsNone(fila["resultado"])


class SeguirVendidos(PruebaBot):
    def test_se_sigue_mirando_lo_que_se_vendio(self):
        estado = self.estado_cripto(AAA=1.0)
        datos = estado["wallets"]["crypto"]
        datos["posiciones"].append({
            "simbolo": "AAA", "id_fuente": "moneda-aaa", "cubo": "loteria",
            "cantidad": 20.0, "precio_entrada": 1.0, "precio_maximo": 1.0,
            "parcial_hecho": False, "importe": 20.0, "abierta": ""})
        strategy.vender(estado, "crypto", "AAA", 20.0, "prueba")
        efectivo = dict(datos["efectivo"])

        self.simular(mock.patch.object(
            scanner, "precios_cripto_por_id", lambda ids: {i: 0.5 for i in ids}))
        bot.seguir_vendidos(estado)

        self.assertEqual(estado["precios"]["AAA"]["precio"], 0.5)
        self.assertEqual(datos["efectivo"], efectivo)       # solo mira, no opera
        self.assertEqual(self.cartera(estado), {})

    def test_a_los_90_dias_se_deja_de_mirar(self):
        estado = storage.estado_inicial()
        datos = estado["wallets"]["crypto"]
        datos["vendidos"]["AAA"] = {"id": "moneda-aaa", "ts": "2020-01-01T00:00:00+00:00"}
        bot.seguir_vendidos(estado)     # si lo mirase, saldría a la red y fallaría
        self.assertEqual(datos["vendidos"], {})
