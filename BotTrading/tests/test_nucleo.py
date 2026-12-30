"""El núcleo (cubo seguro): reparto por pesos y filtro de tendencia."""
from unittest import mock

import bot
import config
import prices
import server
import storage
import strategy
from tests.base import PRECIOS_CRIPTO, PruebaBot


class Reparto(PruebaBot):
    def test_respeta_el_peso_de_cada_activo(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")

        cartera = self.cartera(estado)
        self.assertEqual(set(cartera), set(PRECIOS_CRIPTO))
        # USDC pesa 2 y las demás 1.
        self.assertAlmostEqual(cartera["USDC"] / cartera["BTC"], 2, delta=0.05)

    def test_con_todo_en_su_sitio_no_opera(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        antes = self.operaciones()
        self.assertGreater(antes, 0)

        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.operaciones(), antes)


class FiltroTendencia(PruebaBot):
    def test_sin_lectura_no_compra_a_ciegas(self):
        estado = self.estado_cripto()
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.cartera(estado), {})

    def test_sin_lectura_tampoco_vende(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        antes = self.cartera(estado)

        estado["wallets"]["crypto"]["tendencia"] = {}
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.cartera(estado), antes)

    def test_lo_que_esta_fuera_no_se_compra_ni_se_reparte(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado, fuera=("BTC", "SOL"))
        strategy.ejecutar(estado, "crypto")

        cartera = self.cartera(estado)
        self.assertEqual(set(cartera), {"ETH", "BNB", "XRP", "USDC"})
        # 300 € entre 7 partes: cada moneda sigue con una sola, no con más.
        self.assertLess(cartera["ETH"], 300 / 7 + 1)
        # Las dos partes que faltan esperan en efectivo.
        efectivo = estado["wallets"]["crypto"]["efectivo"]["seguro"]
        self.assertAlmostEqual(efectivo, 300 * 2 / 7, delta=2)

    def test_al_perder_la_tendencia_se_vende_entera(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        self.assertIn("ETH", self.cartera(estado))

        self.poner_tendencia(estado, fuera=("ETH",))
        strategy.ejecutar(estado, "crypto")
        self.assertNotIn("ETH", self.cartera(estado))

    def test_al_recuperarla_se_vuelve_a_comprar(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado, fuera=("BTC", "ETH", "SOL"))
        strategy.ejecutar(estado, "crypto")

        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(set(self.cartera(estado)), set(PRECIOS_CRIPTO))

    def test_desactivado_no_vende_nada(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        antes = self.cartera(estado)

        self.poner_tendencia(estado, fuera=("BTC",))
        estado["wallets"]["crypto"]["ajustes"]["tendencia_dias"] = 0
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.cartera(estado), antes)


class DosMitades(PruebaBot):
    """Cada moneda va en dos mitades: una mira la media rápida y otra la lenta."""

    ENTERA = 300 / 7        # 300 € entre 7 partes (USDC pesa 2)

    def con(self, estado=None, **tendencia):
        estado = estado or self.estado_cripto()
        estado["wallets"]["crypto"]["ajustes"].update(
            tendencia_dias=150, tendencia_dias_rapida=50)
        self.poner_tendencia(estado, **tendencia)
        strategy.ejecutar(estado, "crypto")
        return estado

    def test_con_una_sola_media_a_favor_compra_la_mitad(self):
        cartera = self.cartera(self.con(a_medias=("ETH",)))
        self.assertAlmostEqual(cartera["ETH"], self.ENTERA / 2, delta=0.5)
        self.assertAlmostEqual(cartera["BTC"], self.ENTERA, delta=0.5)

    def test_sube_y_baja_por_mitades(self):
        estado = self.con(fuera=("ETH",))
        self.assertNotIn("ETH", self.cartera(estado))
        for tendencia, parte in (({"a_medias": ("ETH",)}, 0.5), ({}, 1),
                                 ({"a_medias": ("ETH",)}, 0.5)):
            self.con(estado, **tendencia)
            self.assertAlmostEqual(self.cartera(estado)["ETH"], self.ENTERA * parte, delta=1)
        self.con(estado, fuera=("ETH",))
        self.assertNotIn("ETH", self.cartera(estado))

    def test_el_cambio_de_mitad_no_espera_al_umbral(self):
        # Media moneda es un 7 % de la wallet: con un margen del 30 % no se
        # movería nunca si no fuera porque ha cambiado la tendencia.
        estado = self.con()
        estado["wallets"]["crypto"]["ajustes"]["umbral_rebalanceo"] = 0.30
        self.con(estado, a_medias=("ETH",))
        self.assertAlmostEqual(self.cartera(estado)["ETH"], self.ENTERA / 2, delta=1)

    def test_quedarse_a_medias_no_genera_operaciones(self):
        estado = self.con(a_medias=("ETH", "BTC"))
        antes = self.operaciones()
        self.con(estado, a_medias=("ETH", "BTC"))
        self.assertEqual(self.operaciones(), antes)

    def test_una_lectura_de_la_version_anterior_no_sirve(self):
        estado = self.con()
        antes = self.cartera(estado)
        for activo in config.ACTIVOS["crypto"]:
            estado["wallets"]["crypto"]["tendencia"][activo["simbolo"]] = {
                "fecha": "", "dias": 150, "id": activo["id"], "dentro": False}
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.cartera(estado), antes)

    def test_la_lectura_diaria_mira_las_dos_medias(self):
        # Tras una caída larga, un rebote supera la media de 50 y no la de 150.
        cierres = [200.0] * 250 + [100.0] * 100 + [115.0] * 5
        self.simular(mock.patch.object(prices, "cierres_diarios_cripto", lambda _: cierres))
        estado = self.con()
        bot.actualizar_tendencia(estado)
        self.assertEqual(estado["wallets"]["crypto"]["tendencia"]["BTC"]["parte"], 0.5)

        estado["wallets"]["crypto"]["ajustes"]["tendencia_dias_rapida"] = 0
        bot.actualizar_tendencia(estado)
        self.assertEqual(estado["wallets"]["crypto"]["tendencia"]["BTC"]["parte"], 0)

    def test_el_aviso_del_panel_distingue_fuera_y_a_medias(self):
        estado = self.con(fuera=("BTC",), a_medias=("ETH",))
        aviso = strategy.aviso_tendencia(estado, "crypto")
        self.assertIn("BTC: por debajo de sus medias de 50 y 150 días", aviso)
        self.assertIn("ETH: por encima de solo una", aviso)

    def test_la_media_rapida_se_cambia_desde_el_panel(self):
        storage.guardar_estado(self.estado_cripto())
        respuesta = server.app.test_client().post(
            "/api/ajustes/crypto", json={"tendencia_dias_rapida": 5})
        ajustes = respuesta.get_json()["ajustes"]
        self.assertEqual(ajustes["tendencia_dias_rapida"], config.TENDENCIA_DIAS_MINIMO)
        self.assertEqual(ajustes["tendencia_dias"], 50)


class EntradaDirecta(PruebaBot):
    """Lo recién llegado se compra ya; el filtro lo protege tras superar su media."""

    CAIDA = [200.0] * 100 + [100.0]
    REBOTE = CAIDA + [300.0]
    RECAIDA = REBOTE + [90.0]

    def ciclo(self, estado, cierres):
        """Un día nuevo: se lee el histórico y se opera."""
        self.simular(mock.patch.object(prices, "cierres_diarios_cripto", lambda _: cierres))
        estado["wallets"]["crypto"]["tendencia"] = {}
        bot.actualizar_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        return self.cartera(estado)

    def test_compra_aunque_este_por_debajo_de_su_media(self):
        estado = self.estado_cripto()
        cartera = self.ciclo(estado, self.CAIDA)
        self.assertAlmostEqual(cartera["ETH"], 300 / 7, delta=0.5)
        motivos = {o["motivo"] for o in storage.leer_operaciones("crypto", limite=50)}
        self.assertEqual(motivos, {config.texto("motivo_entrada_directa")})

    def test_la_aguanta_mientras_no_supere_su_media(self):
        estado = self.estado_cripto()
        self.ciclo(estado, self.CAIDA)
        antes = self.operaciones()
        self.assertIn("ETH", self.ciclo(estado, self.CAIDA + [80.0, 60.0]))
        self.assertEqual(self.operaciones(), antes)

    def test_tras_superarla_ya_se_vende_si_vuelve_a_caer(self):
        estado = self.estado_cripto()
        self.ciclo(estado, self.CAIDA)
        antes = self.operaciones()
        self.assertIn("ETH", self.ciclo(estado, self.REBOTE))
        self.assertEqual(self.operaciones(), antes)     # confirmarla no es operar
        self.assertNotIn("ETH", self.ciclo(estado, self.RECAIDA))
        # Y una vez vendida por el filtro, no se recompra hasta que suba.
        self.assertNotIn("ETH", self.ciclo(estado, self.RECAIDA + [85.0]))

    def test_la_proteccion_sobrevive_a_un_reinicio(self):
        estado = self.estado_cripto()
        self.ciclo(estado, self.REBOTE)
        storage.guardar_estado(estado)
        self.assertNotIn("ETH", self.ciclo(storage.cargar_estado(), self.RECAIDA))

    def test_sin_lectura_no_se_compra_ni_siquiera_lo_nuevo(self):
        self.simular(mock.patch.object(prices, "cierres_diarios_cripto", lambda _: []))
        estado = self.estado_cripto()
        bot.actualizar_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        self.assertEqual(self.cartera(estado), {})

    def test_quitar_una_moneda_y_volver_a_ponerla_la_hace_nueva(self):
        estado = self.estado_cripto()
        datos = estado["wallets"]["crypto"]
        self.ciclo(estado, self.REBOTE)
        eth = next(a for a in datos["activos"] if a["simbolo"] == "ETH")
        datos["activos"].remove(eth)
        strategy.confirmar_tendencias(estado, "crypto")
        self.assertNotIn("ETH", datos["confirmadas"])

    def test_el_panel_avisa_de_lo_que_no_tiene_proteccion(self):
        estado = self.estado_cripto()
        self.poner_tendencia(estado, fuera=("BTC", "ETH"), nuevas=("ETH",))
        aviso = strategy.aviso_tendencia(estado, "crypto")
        self.assertIn("BTC: por debajo de su media de 50 días", aviso)
        self.assertIn("ETH: sin protección todavía", aviso)


class CalculoTendencia(PruebaBot):
    """Con una media de 20 días y la banda real del bot."""

    def dentro(self, cierres):
        return strategy.calcular_tendencia(cierres, 20, config.TENDENCIA_BANDA)

    def test_caida_clara_sale_y_subida_clara_vuelve(self):
        caida = [100.0] * 30 + [80.0]
        self.assertFalse(self.dentro(caida))
        self.assertTrue(self.dentro(caida + [120.0]))

    def test_dentro_de_la_banda_se_queda_como_estaba(self):
        # Un 1 % por debajo de la media no llega para salir...
        self.assertTrue(self.dentro([100.0] * 30 + [99.0]))
        # ...y, una vez fuera, quedarse pegado a la media no llega para volver.
        self.assertFalse(self.dentro([100.0] * 30 + [80.0] + [99.0] * 5))

    def test_sin_dias_suficientes_se_queda_dentro(self):
        self.assertTrue(self.dentro([100.0, 50.0, 10.0]))
