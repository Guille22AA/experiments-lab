"""
El bucle del bot.

Paso 1: consulta precios, guarda estado y saldos. Todavía no compra ni vende.
Vive en su propio hilo, así que cerrar la ventana del navegador no lo detiene.
"""
import logging
import math
import threading
import time
from datetime import datetime, timedelta, timezone

import config
import prices
import scanner
import storage
import strategy

log = logging.getLogger("bot")

# Bloqueo para que el hilo del bot y el servidor web no escriban a la vez.
candado = threading.Lock()
_parar = threading.Event()

# Pausa en memoria. Se consulta al instante, sin esperar al cerrojo: si el
# bot está en mitad de un escaneo, el cerrojo puede tardar casi un minuto en
# soltarse, y el botón del panel se quedaría colgado hasta entonces.
_pausa = threading.Event()


def esta_activo():
    return not _pausa.is_set()


def poner_activo(valor):
    """Surte efecto inmediatamente. La persistencia va aparte."""
    if valor:
        _pausa.clear()
    else:
        _pausa.set()
    _despertar.set()


# Permite cortar la espera entre ciclos al reanudar, en vez de tener que
# aguantar los 5 minutos completos.
_despertar = threading.Event()


def valor_wallet(estado, wallet):
    """
    Valor total de una wallet = efectivo + valor de mercado de sus posiciones.
    En el paso 1 no hay posiciones, así que es solo el efectivo.
    """
    datos = estado["wallets"][wallet]
    total = sum(datos["efectivo"].values())
    valor_seguro = datos["efectivo"]["seguro"]
    valor_loteria = datos["efectivo"]["loteria"]

    for posicion in datos["posiciones"]:
        precio = estado["precios"].get(posicion["simbolo"], {}).get("precio")
        if precio is None:
            precio = posicion["precio_entrada"]
        valor = posicion["cantidad"] * precio
        total += valor
        if posicion["cubo"] == "loteria":
            valor_loteria += valor
        else:
            valor_seguro += valor

    return total, valor_seguro, valor_loteria


def actualizar_precios_loteria(estado):
    """
    Las posiciones del cubo lotería no salen de la lista fija de config,
    así que hay que pedir su precio aparte. Si no, no se sabría cuándo salir.
    """
    ids_cripto, tickers_broker = [], []
    for wallet, datos in estado["wallets"].items():
        for p in datos["posiciones"]:
            if p["cubo"] != "loteria":
                continue
            destino = ids_cripto if wallet == "crypto" else tickers_broker
            destino.append(p.get("id_fuente", p["simbolo"]))

    if ids_cripto:
        try:
            precios_por_id = scanner.precios_cripto_por_id(ids_cripto)
            for wallet, datos in estado["wallets"].items():
                for p in datos["posiciones"]:
                    valor = precios_por_id.get(p.get("id_fuente"))
                    if valor:
                        estado["precios"][p["simbolo"]] = {
                            "precio": valor, "wallet": "crypto", "ts": storage.ahora()}
        except Exception as e:
            log.warning("No se pudieron valorar posiciones de cripto: %s", e)

    if tickers_broker:
        try:
            cambio = prices._cambio_eur_usd()
            precios_ticker = scanner.precios_broker_por_id(tickers_broker, cambio)
            for simbolo, valor in precios_ticker.items():
                estado["precios"][simbolo] = {
                    "precio": valor, "wallet": "broker", "ts": storage.ahora()}
        except Exception as e:
            log.warning("No se pudieron valorar posiciones de bróker: %s", e)


def seguir_vendidos(estado):
    """
    Precio de las apuestas ya vendidas. El bot no lo usa para operar: es solo
    para que el panel pueda decir si venderlas fue buena idea.
    """
    limite = datetime.now(timezone.utc) - timedelta(days=config.DIAS_SEGUIR_VENDIDOS)
    for wallet, datos in estado["wallets"].items():
        datos["vendidos"] = {s: v for s, v in datos["vendidos"].items()
                             if datetime.fromisoformat(v["ts"]) > limite}
        abiertas = {p["simbolo"] for p in datos["posiciones"]}
        ids = {v["id"]: s for s, v in datos["vendidos"].items() if s not in abiertas}
        if not ids:
            continue
        try:
            if wallet == "crypto":
                leidos = scanner.precios_cripto_por_id(list(ids))
            else:
                leidos = scanner.precios_broker_por_id(list(ids), prices._cambio_eur_usd())
        except Exception as e:
            log.warning("No se pudo mirar el precio de lo ya vendido: %s", e)
            continue
        for id_fuente, precio in leidos.items():
            if id_fuente in ids and precio and math.isfinite(precio):
                estado["precios"][ids[id_fuente]] = {
                    "precio": precio, "wallet": wallet, "ts": storage.ahora()}


def actualizar_tendencia(estado):
    """
    Una vez al día, mira si cada moneda del cubo seguro está por encima de su
    media. Solo se usan cierres diarios: con el precio de cada cinco minutos,
    un bajón de un rato bastaría para vender.

    Si una lectura falla, se conserva la anterior y se reintenta en el
    siguiente ciclo.
    """
    datos = estado["wallets"]["crypto"]
    medias = strategy.medias_tendencia(estado, "crypto")
    if not medias:
        return

    hoy = datetime.now(timezone.utc).date().isoformat()
    for activo in config.activos_de(estado, "crypto", "seguro"):
        simbolo = activo["simbolo"]
        marca = {"fecha": hoy, "medias": medias, "id": activo["id"]}
        previo = datos["tendencia"].get(simbolo, {})
        if all(previo.get(k) == v for k, v in marca.items()):
            continue
        try:
            cierres = prices.cierres_diarios_cripto(activo["id"])
        except Exception as e:
            log.warning("Sin histórico para la tendencia de %s: %s", simbolo, e)
            continue
        if not cierres:
            log.warning("CoinGecko no devolvió histórico para %s", simbolo)
            continue
        a_favor = [strategy.calcular_tendencia(cierres, dias, config.TENDENCIA_BANDA)
                   for dias in medias]
        parte = sum(a_favor) / len(medias)
        datos["tendencia"][simbolo] = {**marca, "parte": parte}
        log.info("[crypto] Tendencia de %s: supera el %.0f %% de sus medias.",
                 simbolo, parte * 100)

    strategy.confirmar_tendencias(estado, "crypto")


def actualizar_rotacion(estado):
    """
    Una vez al mes, elige qué ocupa los huecos que rotan en el bróker: lo que
    más ha subido en los últimos meses. Aquí solo se decide; quien compra y
    vende es strategy.ajustar_seguro.

    Todo o nada: si faltan datos no se cambia nada y se reintenta más tarde.
    Elegir con media lista vendería algo solo porque Yahoo no ha contestado.
    """
    datos = estado["wallets"]["broker"]
    meses = strategy.ajustes(estado, "broker").get("rotacion_meses", 0)
    base = config.activos_de(estado, "broker", "seguro")
    if meses <= 0 or not any(a.get("rota") for a in base):
        datos["rotacion"] = {}
        return
    if not strategy.mercado_abierto("broker"):
        return

    ahora = datetime.now(timezone.utc)
    # Si cambian los ajustes o la lista, no se espera al mes siguiente.
    marca = {"meses": meses, "lista": [[a["id"], bool(a.get("rota"))] for a in base]}
    previa = datos["rotacion"]
    if previa.get("marca") == marca and previa.get("fecha") and (
            ahora - datetime.fromisoformat(previa["fecha"])
            < timedelta(days=config.ROTACION_CADA_DIAS)):
        return
    if previa.get("intento") and (ahora - datetime.fromisoformat(previa["intento"])
                                  ).total_seconds() < config.ESCANEO_CADA_SEGUNDOS:
        return
    previa["intento"] = storage.ahora()

    try:
        subidas = {t: s for t, s in prices.subidas_broker(meses).items() if math.isfinite(s)}
        faltan = {e["ticker"] for e in previa.get("elegidos", [])} - set(subidas)
        if faltan or len(subidas) < len(config.UNIVERSO_ROTACION) * 0.9:
            log.warning("[broker] Rotación aplazada: solo hay datos de %d de %d activos.",
                        len(subidas), len(config.UNIVERSO_ROTACION))
            return
        elegidos = strategy.elegir_rotacion(estado, "broker", subidas)
        con_precio = {a["simbolo"] for a in base}
        nuevos = {}
        for e in elegidos:
            if e["simbolo"] not in con_precio:
                nuevos[e["simbolo"]] = prices.precio_broker(e["id"])
    except Exception as e:
        log.warning("[broker] Rotación aplazada: %s", e)
        return
    if not elegidos or not all(p and math.isfinite(p) for p in nuevos.values()):
        log.warning("[broker] Rotación aplazada: falta el precio de algún elegido.")
        return

    for simbolo, precio in nuevos.items():
        estado["precios"][simbolo] = {
            "precio": precio, "wallet": "broker", "ts": storage.ahora()}
    datos["rotacion"] = {"fecha": storage.ahora(), "marca": marca, "elegidos": elegidos}
    log.info("[broker] Rotación: tocan %s.", ", ".join(
        f"{e['simbolo']} ({e['subida'] * 100:+.0f} %)" for e in elegidos))


def toca_escanear(estado):
    """
    Los filtros de entrada usan el cambio de 24 h, un dato que apenas se
    mueve en cinco minutos. Escanear en cada ciclo no aporta información,
    solo da más ocasiones de entrar y de pagar comisiones.
    """
    ultimo = estado.get("ultimo_escaneo")
    if not ultimo:
        return True
    transcurrido = (datetime.now(timezone.utc)
                    - datetime.fromisoformat(ultimo)).total_seconds()
    return transcurrido >= config.ESCANEO_CADA_SEGUNDOS


def buscar_candidatos(estado):
    """Escanea el mercado buscando candidatos para el cubo lotería."""
    resultado = {"crypto": [], "broker": []}
    if not toca_escanear(estado):
        return resultado
    estado["ultimo_escaneo"] = storage.ahora()

    try:
        resultado["crypto"] = scanner.candidatos_cripto(estado)
        log.info("Escaneo cripto: %d candidatos pasan los filtros.",
                 len(resultado["crypto"]))
    except Exception as e:
        log.warning("Fallo escaneando cripto: %s", e)

    if strategy.mercado_abierto("broker"):
        try:
            cambio = prices._cambio_eur_usd()
            resultado["broker"] = scanner.candidatos_broker(estado, cambio)
            log.info("Escaneo bróker: %d candidatos pasan los filtros.",
                     len(resultado["broker"]))
        except Exception as e:
            log.warning("Fallo escaneando bróker: %s", e)

    # Se guarda lo que ha visto el escáner, compre o no el bot (por falta de
    # hueco o efectivo): así el panel puede enseñar justo lo que haría falta
    # para replicar la entrada a mano, con dinero real.
    estado["candidatos"] = {
        "crypto": resultado["crypto"][:15],
        "broker": resultado["broker"][:15],
        "actualizado": storage.ahora(),
    }

    return resultado


def un_ciclo(estado):
    """Una vuelta completa: leer precios, actualizar estado, guardar."""
    lecturas, errores = prices.leer_todos(estado)

    for wallet, precios_wallet in lecturas.items():
        for simbolo, precio in precios_wallet.items():
            # Un precio vacío no puede tumbar el ciclo: se sigue con el último.
            if not math.isfinite(precio) or precio <= 0:
                log.warning("Precio no válido para %s, se ignora.", simbolo)
                continue
            estado["precios"][simbolo] = {
                "precio": precio,
                "wallet": wallet,
                "ts": storage.ahora(),
            }
            storage.registrar_precio(wallet, simbolo, precio, config.MONEDA)

    estado["ultima_consulta"] = storage.ahora()
    estado["ultimo_error"] = "; ".join(errores) if errores else None
    estado["bot_activo"] = esta_activo()

    # Si han pulsado pausa mientras se leían precios, no se opera:
    # se guardan los datos y se para aquí.
    if not esta_activo():
        storage.guardar_estado(estado)
        log.info("Pausado durante el ciclo. No se ha operado.")
        return

    # Valorar las posiciones del cubo lotería, que no están en la lista fija.
    actualizar_precios_loteria(estado)

    # Qué monedas del cubo seguro toca tener y cuáles esperan en efectivo.
    actualizar_tendencia(estado)

    # Qué ocupa este mes los huecos que rotan en el bróker.
    actualizar_rotacion(estado)

    # Mismo ritmo que el escáner: una vez por hora sobra.
    if toca_escanear(estado):
        seguir_vendidos(estado)

    # Buscar candidatos nuevos para el cubo lotería.
    candidatos = buscar_candidatos(estado)

    # Con los precios ya actualizados, la estrategia decide y opera.
    for wallet in estado["wallets"]:
        try:
            strategy.ejecutar(estado, wallet, candidatos.get(wallet))
        except Exception as e:
            log.exception("[%s] Fallo ejecutando la estrategia: %s", wallet, e)

    for wallet in estado["wallets"]:
        total, seguro, loteria = valor_wallet(estado, wallet)
        storage.registrar_saldo(
            wallet, total, seguro, loteria,
            sum(estado["wallets"][wallet]["efectivo"].values()),
            estado["wallets"][wallet]["aportado"],
            strategy.valor_referencia(estado, wallet),
        )

    storage.guardar_estado(estado)
    storage.copia_diaria(estado)

    leidos = sum(len(v) for v in lecturas.values())
    log.info("Ciclo completado. %d precios leídos.", leidos)


def bucle():
    log.info("Bot arrancado. Intervalo: %d s", config.INTERVALO_SEGUNDOS)

    # Al arrancar se respeta cómo se dejó la última vez.
    if not storage.cargar_estado().get("bot_activo", True):
        _pausa.set()
        log.info("El bot estaba en pausa la última vez. Sigue en pausa.")

    while not _parar.is_set():
        try:
            if esta_activo():
                with candado:
                    un_ciclo(storage.cargar_estado())
            else:
                log.debug("En pausa, no se consulta nada.")
        except Exception as e:
            log.exception("Error inesperado en el ciclo: %s", e)

        # Espera troceada: se corta al cerrar el programa o al reanudar.
        _despertar.clear()
        for _ in range(config.INTERVALO_SEGUNDOS):
            if _parar.is_set() or _despertar.is_set():
                break
            _parar.wait(1)
    log.info("Bucle detenido.")


def arrancar_en_segundo_plano():
    hilo = threading.Thread(target=bucle, name="bot", daemon=True)
    hilo.start()
    return hilo


def detener():
    _parar.set()
    _despertar.set()