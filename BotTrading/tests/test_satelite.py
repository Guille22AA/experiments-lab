"""El satélite (cubo lotería) cuando está desactivado."""
import strategy
from tests.base import PruebaBot


class SateliteDesactivado(PruebaBot):
    def test_se_cierra_entero_y_no_vuelve_a_apostar(self):
        # Solo 4 € en total: menos que el umbral de rebalanceo y que la orden
        # mínima. Aun así tiene que cerrarse, o seguiría apostando siempre.
        estado = self.estado_cripto(AAA=1.0)
        self.poner_tendencia(estado)
        strategy.ejecutar(estado, "crypto")
        datos = estado["wallets"]["crypto"]
        datos["efectivo"]["loteria"] = 1.0
        datos["posiciones"].append({
            "simbolo": "AAA", "id_fuente": "aaa", "cubo": "loteria",
            "cantidad": 3.0, "precio_entrada": 1.0, "precio_maximo": 1.0,
            "parcial_hecho": False, "importe": 3.0, "abierta": ""})

        candidato = {"simbolo": "BBB", "id": "bbb", "precio": 1.0,
                     "actividad": 1.0, "cambio": 5.0}
        strategy.ejecutar(estado, "crypto", [candidato])

        self.assertNotIn("AAA", self.cartera(estado))
        self.assertNotIn("BBB", self.cartera(estado))
        self.assertAlmostEqual(datos["efectivo"]["loteria"], 0, places=2)
