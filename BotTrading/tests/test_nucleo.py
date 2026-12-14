"""El núcleo (cubo seguro): reparto por pesos y filtro de tendencia."""
import config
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
