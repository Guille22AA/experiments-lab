"""Abrir un estado guardado por una versión anterior del bot."""
import storage
from tests.base import PruebaBot


class Migracion(PruebaBot):
    def test_un_estado_antiguo_recibe_lo_que_le_falta(self):
        estado = storage.estado_inicial()
        del estado["divisas_por_corregir"]
        for datos in estado["wallets"].values():
            del datos["tendencia"]
            datos["ajustes"].pop("tendencia_dias", None)

        storage.migrar(estado)

        cripto, broker = estado["wallets"]["crypto"], estado["wallets"]["broker"]
        self.assertEqual(cripto["tendencia"], {})
        self.assertEqual(cripto["ajustes"]["tendencia_dias"], 150)
        # En el bróker el filtro empeoraba: no tiene que aparecer.
        self.assertNotIn("tendencia_dias", broker["ajustes"])

    def test_se_respeta_el_reparto_que_ya_tenia_el_usuario(self):
        estado = storage.estado_inicial()
        ajustes = estado["wallets"]["crypto"]["ajustes"]
        ajustes["reparto"] = {"seguro": 0.85, "loteria": 0.15}
        storage.migrar(estado)
        self.assertAlmostEqual(ajustes["reparto"]["loteria"], 0.15)
