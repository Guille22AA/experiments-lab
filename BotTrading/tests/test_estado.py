"""Abrir un estado guardado por una versión anterior del bot."""
import json

import config
import storage
from tests.base import PruebaBot


class Migracion(PruebaBot):
    def test_un_estado_antiguo_recibe_lo_que_le_falta(self):
        estado = storage.estado_inicial()
        del estado["divisas_por_corregir"]
        for datos in estado["wallets"].values():
            del datos["tendencia"]
            del datos["vendidos"]
            datos["ajustes"].pop("tendencia_dias", None)
            datos["ajustes"].pop("tendencia_dias_rapida", None)

        storage.migrar(estado)

        cripto, broker = estado["wallets"]["crypto"], estado["wallets"]["broker"]
        self.assertEqual(cripto["tendencia"], {})
        self.assertEqual(cripto["vendidos"], {})
        self.assertEqual(cripto["ajustes"]["tendencia_dias"], 50)
        self.assertEqual(cripto["ajustes"]["tendencia_dias_rapida"], 0)
        # En el bróker el filtro empeoraba: no tiene que aparecer.
        self.assertNotIn("tendencia_dias", broker["ajustes"])
        self.assertNotIn("tendencia_dias_rapida", broker["ajustes"])

    def test_las_medias_de_antes_pasan_a_las_nuevas_una_sola_vez(self):
        estado = storage.estado_inicial()
        cripto = estado["wallets"]["crypto"]
        del cripto["confirmadas"]
        cripto["ajustes"].update(tendencia_dias=150, tendencia_dias_rapida=50)
        storage.migrar(estado)
        self.assertEqual(cripto["ajustes"]["tendencia_dias"], 50)
        self.assertEqual(cripto["ajustes"]["tendencia_dias_rapida"], 0)
        self.assertEqual(cripto["confirmadas"], {})     # todas entran ya

        # Si luego el usuario vuelve a poner 150 y 50, se le respeta.
        cripto["ajustes"].update(tendencia_dias=150, tendencia_dias_rapida=50)
        storage.migrar(estado)
        self.assertEqual(cripto["ajustes"]["tendencia_dias"], 150)
        self.assertEqual(cripto["ajustes"]["tendencia_dias_rapida"], 50)

    def test_unas_medias_elegidas_por_el_usuario_no_se_tocan(self):
        estado = storage.estado_inicial()
        cripto = estado["wallets"]["crypto"]
        del cripto["confirmadas"]
        cripto["ajustes"].update(tendencia_dias=120, tendencia_dias_rapida=50)
        storage.migrar(estado)
        self.assertEqual(cripto["ajustes"]["tendencia_dias"], 120)

    def test_se_respeta_el_reparto_que_ya_tenia_el_usuario(self):
        estado = storage.estado_inicial()
        ajustes = estado["wallets"]["crypto"]["ajustes"]
        ajustes["reparto"] = {"seguro": 0.85, "loteria": 0.15}
        storage.migrar(estado)
        self.assertAlmostEqual(ajustes["reparto"]["loteria"], 0.15)


class EstadoRoto(PruebaBot):
    def test_la_copia_de_seguridad_tambien_se_pone_al_dia(self):
        antiguo = storage.estado_inicial()
        antiguo["wallets"]["crypto"]["efectivo"]["seguro"] = 123.0
        del antiguo["wallets"]["crypto"]["tendencia"]
        storage.preparar_carpetas()
        copia = config.BACKUP_DIR / "estado-2026-12-14.json"
        copia.write_text(json.dumps(antiguo), encoding="utf-8")
        config.STATE_FILE.write_text("{a medio escribir", encoding="utf-8")

        cripto = storage.cargar_estado()["wallets"]["crypto"]

        self.assertEqual(cripto["efectivo"]["seguro"], 123.0)   # sale de la copia
        self.assertEqual(cripto["tendencia"], {})               # y ya puesta al día
