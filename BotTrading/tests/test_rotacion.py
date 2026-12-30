"""La rotación del bróker: dos huecos que van cambiando a lo que más sube."""
from datetime import datetime, timedelta, timezone
from unittest import mock

import pandas as pd

import bot
import config
import decisiones
import prices
import server
import storage
import strategy
from tests.base import PruebaBot

FIJOS = {"SP500", "ORO", "BONOS"}


class PruebaRotacion(PruebaBot):
    def setUp(self):
        super().setUp()
        # Un martes cualquiera: en fin de semana el bróker no opera.
        self.simular(mock.patch.object(strategy, "mercado_abierto", lambda _: True))
        self.precio_nuevo = 50.0
        self.simular(mock.patch.object(
            prices, "precio_broker", lambda _: self.precio_nuevo))
        self.estado = storage.estado_inicial()
        self.datos = self.estado["wallets"]["broker"]
        # Sin satélite, para que las cuentas salgan redondas.
        self.datos["ajustes"]["reparto"] = {"seguro": 1.0, "loteria": 0.0}
        self.datos["efectivo"] = {"seguro": 2500.0, "loteria": 0.0}
        for a in config.ACTIVOS["broker"]:
            self.poner_precio(self.estado, "broker", a["simbolo"], 100.0)

    def suben(self, *mejores, faltan=()):
        """Yahoo dice que esos son los que más suben, por ese orden."""
        subidas = {t: 0.0 for t in config.UNIVERSO_ROTACION if t not in faltan}
        subidas.update({t: 0.9 - i / 10 for i, t in enumerate(mejores)})
        self.descarga = self.simular(mock.patch.object(
            prices, "subidas_broker", mock.Mock(return_value=subidas)))

    def pasan(self, **tiempo):
        for clave in ("fecha", "intento"):
            if self.datos["rotacion"].get(clave):
                antes = datetime.fromisoformat(self.datos["rotacion"][clave])
                self.datos["rotacion"][clave] = (antes - timedelta(**tiempo)).isoformat()

    def ciclo(self):
        bot.actualizar_rotacion(self.estado)
        strategy.ejecutar(self.estado, "broker")
        return set(self.cartera(self.estado, "broker"))


class Rotar(PruebaRotacion):
    def test_los_huecos_los_ocupa_lo_que_mas_sube(self):
        self.suben("SMH", "USO", "XLE")
        self.assertEqual(self.ciclo(), FIJOS | {"SMH", "USO"})
        cartera = self.cartera(self.estado, "broker")
        self.assertAlmostEqual(cartera["SMH"], 500, delta=10)
        self.assertAlmostEqual(cartera["SP500"], 500, delta=10)

    def test_al_mes_cambia_solo_lo_que_ya_no_toca(self):
        self.suben("SMH", "USO")
        self.ciclo()
        antes = self.operaciones("broker")

        self.suben("USO", "EWZ")
        self.pasan(days=10)
        self.assertEqual(self.ciclo(), FIJOS | {"SMH", "USO"})      # aún no toca
        self.assertEqual(self.operaciones("broker"), antes)

        self.pasan(days=21)
        self.assertEqual(self.ciclo(), FIJOS | {"USO", "EWZ"})
        self.assertEqual(self.operaciones("broker"), antes + 2)     # una venta y una compra

    def test_no_repite_lo_que_ya_es_fijo_ni_lo_del_satelite(self):
        self.datos["activos"][0]["id"] = "XLK"                      # XLK pasa a ser fijo
        self.datos["posiciones"].append({
            "simbolo": "SMH", "id_fuente": "SMH", "cubo": "loteria", "cantidad": 1,
            "precio_entrada": 50.0, "precio_maximo": 50.0, "parcial_hecho": False,
            "importe": 50.0, "abierta": ""})
        self.suben("XLK", "SMH", "USO", "EWZ")
        bot.actualizar_rotacion(self.estado)
        self.assertEqual([e["simbolo"] for e in self.datos["rotacion"]["elegidos"]],
                         ["USO", "EWZ"])

    def test_si_ganan_los_de_la_lista_se_quedan_esos_mismos(self):
        # FEZ es Europa 50 con otro nombre: comprarlo sería pagar por nada.
        self.suben("FEZ", "EEM")
        self.assertEqual(self.ciclo(), FIJOS | {"EUSTX", "EMERG"})

    def test_la_lista_del_usuario_y_la_referencia_no_cambian(self):
        self.suben("SMH", "USO")
        bot.actualizar_rotacion(self.estado)
        # Lo elegido necesita precio al día desde antes de comprarlo.
        self.assertLessEqual({"SMH", "USO"}, set(prices._a_valorar_broker(self.estado)))
        self.ciclo()
        simbolos = {a["simbolo"] for a in config.ACTIVOS["broker"]}
        self.assertEqual({a["simbolo"] for a in self.datos["activos"]}, simbolos)
        self.assertEqual(set(self.datos["referencia"]["posiciones"]), simbolos)
        # Y todo sigue teniendo quien lea su precio.
        self.assertEqual(set(prices._a_valorar_broker(self.estado)), simbolos | {"SMH", "USO"})

    def test_apagarla_devuelve_los_de_siempre(self):
        self.suben("SMH", "USO")
        self.ciclo()
        self.datos["ajustes"]["rotacion_meses"] = 0
        # Lo que hay que vender conserva su precio hasta que se vende.
        self.assertIn("SMH", prices._a_valorar_broker(self.estado))
        self.assertEqual(self.ciclo(), {a["simbolo"] for a in config.ACTIVOS["broker"]})
        self.assertIsNone(strategy.aviso_rotacion(self.estado, "broker"))

    def test_cambiar_los_meses_no_espera_al_mes_siguiente(self):
        self.suben("SMH", "USO")
        self.ciclo()
        self.datos["ajustes"]["rotacion_meses"] = 6
        self.suben("EWZ", "USO")
        self.assertEqual(self.ciclo(), FIJOS | {"USO", "EWZ"})

    def test_se_puede_juzgar_lo_que_se_vendio(self):
        self.suben("SMH", "USO")
        self.ciclo()
        self.pasan(days=31)
        self.suben("USO", "EWZ")
        self.ciclo()
        self.assertEqual(self.datos["vendidos"]["SMH"]["id"], "SMH")
        self.estado["ultima_consulta"] = storage.ahora()
        self.estado["precios"]["SMH"] = {"precio": 40.0, "wallet": "broker",
                                         "ts": storage.ahora()}
        venta = next(d for d in decisiones.evaluar(self.estado, "broker")
                     if d["tipo"] == "venta" and d["simbolo"] == "SMH")
        self.assertEqual(venta["veredicto"], "bien")


class RotacionSinDatos(PruebaRotacion):
    """Si Yahoo falla no se vende nada: se reintenta más tarde."""

    def setUp(self):
        super().setUp()
        self.suben("SMH", "USO")
        self.antes = self.ciclo()
        self.pasan(days=31)

    def test_faltan_muchos(self):
        self.suben("EWZ", "XLE", faltan=("QQQ", "IWM", "EWJ", "EWG"))
        self.assertEqual(self.ciclo(), self.antes)

    def test_falta_justo_uno_que_se_tiene(self):
        self.suben("EWZ", "XLE", faltan=("SMH",))
        self.assertEqual(self.ciclo(), self.antes)

    def test_el_elegido_no_tiene_precio(self):
        self.suben("EWZ", "XLE")
        self.precio_nuevo = None
        self.assertEqual(self.ciclo(), self.antes)

    def test_yahoo_no_responde_y_no_se_insiste_en_cada_ciclo(self):
        fallo = self.simular(mock.patch.object(
            prices, "subidas_broker", mock.Mock(side_effect=OSError("sin red"))))
        self.assertEqual(self.ciclo(), self.antes)
        self.ciclo()
        self.assertEqual(fallo.call_count, 1)
        self.pasan(hours=2)
        self.ciclo()
        self.assertEqual(fallo.call_count, 2)


class RotacionAlrededor(PruebaBot):
    """Cálculo de la subida, estados antiguos y panel."""

    def test_la_subida_se_mide_sobre_los_meses_pedidos(self):
        cierres = [50.0] * 100 + [100.0] * 63 + [150.0]
        datos = pd.concat({t: pd.DataFrame({"Close": cierres})
                           for t in config.UNIVERSO_ROTACION if t != "QQQ"}, axis=1)
        self.simular(mock.patch("yfinance.download", lambda *a, **k: datos))
        self.assertAlmostEqual(prices.subidas_broker(3)["SMH"], 0.5)
        self.assertAlmostEqual(prices.subidas_broker(4)["SMH"], 2.0)
        self.assertNotIn("QQQ", prices.subidas_broker(3))
        self.assertEqual(prices.subidas_broker(18), {})             # sin histórico bastante

    def test_un_estado_antiguo_empieza_a_rotar(self):
        estado = storage.estado_inicial()
        broker = estado["wallets"]["broker"]
        del broker["rotacion"], broker["ajustes"]["rotacion_meses"]
        for a in broker["activos"]:
            a.pop("rota", None)
        storage.migrar(estado)
        self.assertEqual({a["simbolo"] for a in broker["activos"] if a.get("rota")},
                         {"EUSTX", "EMERG"})
        self.assertEqual(broker["ajustes"]["rotacion_meses"], 12)
        self.assertNotIn("rotacion_meses", estado["wallets"]["crypto"]["ajustes"])

        # Si el usuario las desmarca, no se vuelven a marcar solas.
        for a in broker["activos"]:
            a.pop("rota", None)
        storage.migrar(estado)
        self.assertFalse(any(a.get("rota") for a in broker["activos"]))

    def test_desde_el_panel_se_marca_y_se_ajusta(self):
        storage.guardar_estado(storage.estado_inicial())
        web = server.app.test_client()
        activos = web.get("/api/activos/broker").get_json()["activos"]
        for a in activos:
            a["rota"] = a["simbolo"] == "ORO"
        guardados = web.post("/api/activos/broker", json={"activos": activos}).get_json()["activos"]
        self.assertEqual([a["simbolo"] for a in guardados if a.get("rota")], ["ORO"])

        r = web.post("/api/ajustes/broker", json={"rotacion_meses": 1}).get_json()
        self.assertEqual(r["ajustes"]["rotacion_meses"], config.ROTACION_MESES_MINIMO)
        r = web.post("/api/ajustes/crypto", json={"rotacion_meses": 6}).get_json()
        self.assertNotIn("rotacion_meses", r["ajustes"])
