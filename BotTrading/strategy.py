"""
La estrategia.

Paso 2 — solo el cubo seguro:

  1. Reparte el 85 % de la wallet entre los activos seguros, a partes iguales.
  2. Vigila la desviación. Si un activo se aleja de su objetivo más que el
     umbral, compra o vende hasta devolverlo a su sitio.
  3. El 15 % restante se queda en efectivo, reservado para el cubo lotería
     (que llega en el paso 3).

El rebalanceo dentro del cubo seguro es simétrico: vende un poco de lo que
sube y compra un poco de lo que baja. No predice nada, solo mantiene el
reparto que se decidió.

Aparte, y esto sí es asimétrico a propósito: si el cubo lotería crece por
encima de su objetivo, se vende el exceso. Si encoge, NO se repone sola.
Esa es la regla que limita la pérdida máxima del cubo arriesgado.
"""
import logging
import math
from datetime import datetime, timedelta, timezone

import config
import storage

log = logging.getLogger("bot")


def ajustes(estado, wallet):
    """Los ajustes vivos de una wallet. Nunca se leen de config directamente."""
    return estado["wallets"][wallet]["ajustes"]


# --- Utilidades --------------------------------------------------------
def precio_de(estado, simbolo):
    dato = estado["precios"].get(simbolo)
    return dato["precio"] if dato else None


def deslizamiento(wallet, cubo):
    """
    Cuánto peor es el precio real respecto al que se ve en pantalla.
    Nunca se compra al precio de la pantalla: hay horquilla, y en activos
    pequeños la propia orden mueve el precio en tu contra.
    """
    return config.DESLIZAMIENTO[wallet][cubo]


def comision(wallet, importe):
    reglas = config.COMISION[wallet]
    if reglas["tipo"] == "fijo":
        return reglas["valor"]
    return max(importe * reglas["valor"], reglas["minimo"])


def mercado_abierto(wallet):
    if not config.SOLO_DIAS_HABILES.get(wallet):
        return True
    return datetime.now().weekday() < 5


def buscar_posicion(datos, simbolo):
    for p in datos["posiciones"]:
        if p["simbolo"] == simbolo:
            return p
    return None


def valor_posicion(estado, posicion):
    precio = precio_de(estado, posicion["simbolo"]) or posicion["precio_entrada"]
    return posicion["cantidad"] * precio


def valor_cubo(estado, wallet, cubo):
    """Valor de un cubo = su efectivo sin invertir + sus posiciones."""
    datos = estado["wallets"][wallet]
    invertido = sum(valor_posicion(estado, p)
                    for p in datos["posiciones"] if p["cubo"] == cubo)
    return datos["efectivo"][cubo] + invertido


def valor_invertido(estado, wallet, cubo):
    datos = estado["wallets"][wallet]
    return sum(valor_posicion(estado, p)
               for p in datos["posiciones"] if p["cubo"] == cubo)


def valor_total(estado, wallet):
    datos = estado["wallets"][wallet]
    return (sum(datos["efectivo"].values())
            + sum(valor_posicion(estado, p) for p in datos["posiciones"]))


# --- Ejecución de órdenes ---------------------------------------------
def comprar(estado, wallet, simbolo, cubo, importe, motivo, id_fuente=None):
    """Compra por un importe en euros. La comisión sale aparte del efectivo."""
    datos = estado["wallets"][wallet]
    precio = precio_de(estado, simbolo)
    if not precio:
        return False

    bolsillo = datos["efectivo"][cubo]
    fee = comision(wallet, importe)
    if importe + fee > bolsillo:
        importe = bolsillo - comision(wallet, bolsillo)
        if importe < config.OPERACION_MINIMA:
            return False
        fee = comision(wallet, importe)

    if fee > importe * config.COSTE_MAXIMO_OPERACION:
        log.info("[%s] Descartada compra de %s por %.2f €: la comisión sería "
                 "el %.1f %% del importe.", wallet, simbolo, importe,
                 fee / importe * 100)
        return False

    # Se compra un poco más caro que el precio de pantalla.
    desliz = deslizamiento(wallet, cubo)
    precio_real = precio * (1 + desliz)
    cantidad = importe / precio_real
    datos["efectivo"][cubo] -= importe + fee
    datos["comisiones"] += fee
    datos["deslizamiento"] = datos.get("deslizamiento", 0.0) + importe * desliz

    posicion = buscar_posicion(datos, simbolo)
    if posicion:
        # Precio medio ponderado: mezcla la compra nueva con lo que ya había.
        total_cantidad = posicion["cantidad"] + cantidad
        posicion["precio_entrada"] = (
            posicion["cantidad"] * posicion["precio_entrada"] + cantidad * precio_real
        ) / total_cantidad
        posicion["cantidad"] = total_cantidad
        posicion["importe"] += importe
    else:
        datos["posiciones"].append({
            "simbolo": simbolo,
            "id_fuente": id_fuente or simbolo,
            "cubo": cubo,
            "cantidad": cantidad,
            "precio_entrada": precio_real,
            "precio_maximo": precio_real,      # para la salida por desplome
            "parcial_hecho": False,       # si ya se recogió la mitad al 2x
            "importe": importe,
            "abierta": storage.ahora(),
        })

    storage.registrar_operacion(
        wallet, cubo, "compra", simbolo, cantidad, precio_real, importe, fee,
        None, None, motivo,
    )
    log.info("[%s] COMPRA %s por %.2f € (%s)", wallet, simbolo, importe, motivo)
    return True


def vender(estado, wallet, simbolo, importe, motivo):
    """Vende por un importe en euros. Si pide más de lo que hay, vende todo."""
    datos = estado["wallets"][wallet]
    posicion = buscar_posicion(datos, simbolo)
    precio = precio_de(estado, simbolo)
    if not posicion or not precio:
        return False

    desliz = deslizamiento(wallet, posicion["cubo"])
    precio_real = precio * (1 - desliz)
    valor_total = posicion["cantidad"] * precio_real
    importe = min(importe, valor_total)

    # El mínimo protege de operaciones ridículas, pero NUNCA debe impedir
    # cerrar una posición entera: si no, una que se hunde queda atrapada.
    cierre_total = importe >= valor_total - 0.001
    if valor_total <= 0:
        return False
    if not cierre_total:
        if importe < config.OPERACION_MINIMA:
            return False
        if comision(wallet, importe) > importe * config.COSTE_MAXIMO_OPERACION:
            log.info("[%s] Descartada venta parcial de %s por %.2f €: comisión "
                     "demasiado alta para ese importe.", wallet, simbolo, importe)
            return False

    proporcion = importe / valor_total
    cantidad = posicion["cantidad"] * proporcion
    coste = posicion["importe"] * proporcion       # lo que costó esa parte
    fee = comision(wallet, importe)

    pl_abs = importe - coste - fee
    pl_pct = (pl_abs / coste) * 100 if coste else None

    datos["efectivo"][posicion["cubo"]] += max(importe - fee, 0.0)
    datos["comisiones"] += fee
    datos["deslizamiento"] = datos.get("deslizamiento", 0.0) + importe * desliz
    posicion["cantidad"] -= cantidad
    posicion["importe"] -= coste

    # Si queda una miga irrelevante, se cierra la posición del todo.
    if posicion["cantidad"] * precio_real < 0.01:
        datos["posiciones"].remove(posicion)
        # Al cerrar una apuesta, el activo queda vetado unos días. Sin esto,
        # un token que salta por stop y sigue pasando los filtros se recompra
        # en el ciclo siguiente y se entra en un bucle de comisiones.
        if posicion["cubo"] == "loteria":
            dias = ajustes(estado, wallet).get("cuarentena_dias", 0)
            if dias > 0:
                hasta = datetime.now(timezone.utc) + timedelta(days=dias)
                datos.setdefault("cuarentena", {})[simbolo] = hasta.isoformat(
                    timespec="seconds")
            # Para poder decir más adelante si venderla fue buena idea.
            datos.setdefault("vendidos", {})[simbolo] = {
                "id": posicion.get("id_fuente", simbolo), "ts": storage.ahora()}

    # El contador de aciertos es solo del cubo lotería: en el cubo seguro
    # las ventas son rebalanceo, no apuestas, y contarlas no diría nada.
    if posicion["cubo"] == "loteria":
        if pl_abs > 0:
            datos["aciertos"] += 1
        else:
            datos["fallos"] += 1

    storage.registrar_operacion(
        wallet, posicion["cubo"], "venta", simbolo, cantidad, precio_real, importe, fee,
        pl_pct, pl_abs, motivo,
    )
    log.info("[%s] VENTA %s por %.2f € (%+.1f %%) (%s)",
             wallet, simbolo, importe, pl_pct or 0, motivo)
    return True


# --- Filtro de tendencia del cubo seguro -------------------------------
def calcular_tendencia(cierres, dias, banda):
    """
    True si toca tener el activo, False si toca esperar en efectivo.

    Se recorre el histórico día a día. Se entra cuando el cierre supera su
    media en más que la banda y se sale cuando cae por debajo en más que la
    banda; entre medias se mantiene lo que hubiera. Como se recalcula siempre
    entero desde el histórico, reiniciar el bot no cambia la respuesta.

    Sin días suficientes para la media se devuelve True: no hay motivo para
    quedarse fuera. Una stablecoin no sale, porque no se aleja de su media.
    """
    dentro = True
    for i in range(dias, len(cierres) + 1):
        media = sum(cierres[i - dias:i]) / dias
        if cierres[i - 1] > media * (1 + banda):
            dentro = True
        elif cierres[i - 1] < media * (1 - banda):
            dentro = False
    return dentro


def medias_tendencia(estado, wallet):
    """
    Días de cada media en uso: [150, 50], [150] o [] si el filtro está apagado.
    El dinero de cada activo se reparte a partes iguales entre ellas.
    """
    a = ajustes(estado, wallet)
    if a.get("tendencia_dias", 0) <= 0:
        return []
    return [d for d in (a["tendencia_dias"], a.get("tendencia_dias_rapida", 0)) if d > 0]


def lectura_tendencia(estado, wallet, activo):
    """
    Lo que dice el mercado: 1 si el activo supera todas sus medias, 0.5 si
    supera una de dos, 0 si ninguna. None si todavía no hay lectura.
    """
    medias = medias_tendencia(estado, wallet)
    if not medias:
        return 1.0
    dato = estado["wallets"][wallet].get("tendencia", {}).get(activo["simbolo"])
    # Una lectura hecha con otras medias o con otra moneda no sirve.
    if not dato or dato.get("medias") != medias or dato["id"] != activo["id"]:
        return None
    return dato["parte"]


def confirmada(estado, wallet, activo):
    """True si el activo ya ha superado sus medias desde que está en la lista."""
    return (estado["wallets"][wallet].get("confirmadas", {}).get(activo["simbolo"])
            == activo["id"])


def confirmar_tendencias(estado, wallet):
    """
    Apunta los activos que ya superan sus medias: desde ese momento el filtro
    los protege. Los que salen de la lista se olvidan.
    """
    activos = config.activos_de(estado, wallet, "seguro")
    estado["wallets"][wallet]["confirmadas"] = {
        a["simbolo"]: a["id"] for a in activos
        if confirmada(estado, wallet, a) or lectura_tendencia(estado, wallet, a) == 1}


def parte_en_tendencia(estado, wallet, activo):
    """
    Qué parte de su dinero toca tener invertida ahora: 1 entera, 0.5 la mitad,
    0 nada. None si todavía no hay lectura para ese activo.

    Un activo que aún no ha superado sus medias ninguna vez se tiene entero:
    se compra nada más llegar, para no perderse el rebote, y se aguanta. El
    filtro solo puede venderlo después de haberlas superado.
    """
    parte = lectura_tendencia(estado, wallet, activo)
    if parte is not None and medias_tendencia(estado, wallet) \
            and not confirmada(estado, wallet, activo):
        return 1.0
    return parte


def aviso_tendencia(estado, wallet):
    """
    Explica en el panel qué está haciendo el filtro. Sin esto, una wallet
    entera en efectivo parecería estropeada, y no se sabría qué monedas están
    todavía sin protección.
    """
    activos = config.activos_de(estado, wallet, "seguro")
    partes = {a["simbolo"]: parte_en_tendencia(estado, wallet, a) for a in activos}
    sin_proteger = [a["simbolo"] for a in activos
                    if partes[a["simbolo"]] == 1
                    and lectura_tendencia(estado, wallet, a) != 1]
    fuera = [s for s, parte in partes.items() if parte == 0]
    a_medias = [s for s, parte in partes.items() if parte and parte < 1]

    medias = sorted(medias_tendencia(estado, wallet))
    frases = []
    if fuera and len(medias) == 1:
        frases.append(config.texto("aviso_tendencia", simbolos=", ".join(fuera),
                                   dias=medias[0]))
    elif fuera:
        frases.append(config.texto("aviso_tendencia_dos", simbolos=", ".join(fuera),
                                   rapida=medias[0], lenta=medias[1]))
    if a_medias:
        frases.append(config.texto("aviso_tendencia_mitad", simbolos=", ".join(a_medias)))
    if sin_proteger:
        frases.append(config.texto("aviso_sin_proteger", simbolos=", ".join(sin_proteger),
                                   dias=" y ".join(map(str, medias))
                                   if config.idioma() == "es" else
                                   " and ".join(map(str, medias))))
    return " ".join(frases) or None


# --- Rotación del cubo seguro (solo bróker) -----------------------------
def elegir_rotacion(estado, wallet, subidas):
    """
    Los que más han subido, tantos como activos marcados como "rota" haya.
    `subidas` es {ticker: subida}. Devuelve [] si no salen bastantes.
    """
    base = config.activos_de(estado, wallet, "seguro")
    fijos = {a["id"] for a in base if not a.get("rota")}
    rotan = {a["id"]: a for a in base if a.get("rota")}
    apostados = {p["simbolo"] for p in estado["wallets"][wallet]["posiciones"]
                 if p["cubo"] == "loteria"}

    elegidos = []
    for ticker in sorted(subidas, key=subidas.get, reverse=True):
        if len(elegidos) == len(rotan):
            break
        id_fuente = config.ROTACION_EQUIVALE.get(ticker, ticker)
        if id_fuente in fijos or ticker in fijos or ticker in apostados:
            continue
        # Si el elegido ya está en la lista del usuario, se queda ese mismo.
        propio = rotan.get(id_fuente) or rotan.get(ticker)
        elegidos.append({
            "simbolo": propio["simbolo"] if propio else ticker,
            "id": propio["id"] if propio else ticker,
            "nombre": propio["nombre"] if propio else config.UNIVERSO_ROTACION[ticker],
            "ticker": ticker, "subida": subidas[ticker]})
    return elegidos if len(elegidos) == len(rotan) else []


def aviso_rotacion(estado, wallet):
    """Qué está rotando ahora y cuándo se vuelve a mirar, para el panel."""
    rotacion = estado["wallets"][wallet].get("rotacion", {})
    # Solo lo que ha puesto la rotación lleva "ticker". Sin nada, está apagada.
    if not any(a.get("ticker") for a in config.activos_en_juego(estado, wallet)):
        return None
    pasados = (datetime.now(timezone.utc) - datetime.fromisoformat(rotacion["fecha"])).days
    return config.texto(
        "aviso_rotacion",
        activos=", ".join(f"{e['nombre']} ({e['simbolo']}, {e['subida'] * 100:+.0f} %)"
                          for e in rotacion["elegidos"]),
        meses=ajustes(estado, wallet)["rotacion_meses"],
        dias=max(config.ROTACION_CADA_DIAS - pasados, 0))


# --- Rebalanceo entre cubos -------------------------------------------
def recortar_loteria(estado, wallet):
    """
    Si el cubo lotería ha crecido por encima de su objetivo, se vende el
    exceso y ese dinero pasa al cubo seguro. Es recoger ganancias.

    Solo actúa hacia arriba. Si el cubo ha encogido no se hace nada:
    reponerlo es decisión manual, y así la pérdida queda acotada a lo que
    se le asignó. Esta asimetría es deliberada.
    """
    datos = estado["wallets"][wallet]
    total = valor_total(estado, wallet)
    if total <= 0:
        return

    objetivo = total * ajustes(estado, wallet)["reparto"]["loteria"]
    actual = valor_cubo(estado, wallet, "loteria")
    exceso = actual - objetivo
    if exceso <= 0:
        return

    # Con el cubo desactivado (objetivo 0) no hay margen que valga: se cierra
    # entero. Si no, un cubo pequeño seguiría apostando para siempre.
    cerrar = objetivo <= 0
    if not cerrar and exceso / total <= ajustes(estado, wallet)["umbral_rebalanceo"]:
        return

    # Primero se usa el efectivo del propio cubo, sin vender nada.
    desde_efectivo = min(exceso, datos["efectivo"]["loteria"])
    if desde_efectivo > 0:
        datos["efectivo"]["loteria"] -= desde_efectivo
        datos["efectivo"]["seguro"] += desde_efectivo
        exceso -= desde_efectivo
        log.info("[%s] %.2f € pasan de lotería a seguro (recogida de ganancias)",
                 wallet, desde_efectivo)

    if exceso < config.OPERACION_MINIMA and not cerrar:
        return

    # Si aún sobra, se recorta proporcionalmente de cada posición.
    invertido = valor_invertido(estado, wallet, "loteria")
    if invertido <= 0:
        return

    for posicion in list(p for p in datos["posiciones"] if p["cubo"] == "loteria"):
        valor = valor_posicion(estado, posicion)
        parte = exceso * (valor / invertido)
        # Si el recorte se lleva casi toda la posición, se cierra entera:
        # dejar una miga de dos euros solo sirve para pagar otra comisión.
        if parte >= valor * 0.9:
            parte = valor
        if parte >= config.OPERACION_MINIMA or parte >= valor:
            motivo = (config.texto("motivo_cierre_loteria") if cerrar
                      else config.texto("motivo_recogida_ganancias"))
            vender(estado, wallet, posicion["simbolo"], parte, motivo)

    # Lo liberado por esas ventas se traslada al cubo seguro.
    sobrante = valor_cubo(estado, wallet, "loteria") - objetivo
    traslado = min(max(sobrante, 0.0), datos["efectivo"]["loteria"])
    if traslado > 0:
        datos["efectivo"]["loteria"] -= traslado
        datos["efectivo"]["seguro"] += traslado


# --- Rebalanceo dentro del cubo seguro --------------------------------
def ajustar_seguro(estado, wallet):
    """
    Lleva cada activo seguro de vuelta a su peso objetivo dentro del cubo.
    Simétrico: vende un poco de lo que sube, compra un poco de lo que baja.
    No predice nada, solo mantiene el reparto decidido.

    Con el filtro de tendencia activo, lo que está por debajo de sus medias se
    vende y su parte espera en efectivo: no se reparte entre los demás, que
    sería concentrar el riesgo justo cuando el mercado cae. Si solo supera una
    de las dos medias, se tiene la mitad. Lo recién llegado se compra sin
    esperar (ver parte_en_tendencia).

    En bróker, lo que ha salido en la última rotación se vende entero y su
    hueco lo ocupa el elegido.
    """
    datos = estado["wallets"][wallet]
    en_juego = config.activos_en_juego(estado, wallet)
    activos = [a for a in en_juego if precio_de(estado, a["simbolo"]) is not None]
    if not activos:
        return

    presupuesto = valor_cubo(estado, wallet, "seguro")
    if presupuesto < config.OPERACION_MINIMA:
        return

    pesos = sum(a.get("peso", 1) for a in activos)
    umbral = ajustes(estado, wallet)["umbral_rebalanceo"]
    filtro = bool(medias_tendencia(estado, wallet))

    ordenes = []
    partes = {}

    propios = {a["simbolo"] for a in config.activos_de(estado, wallet)}
    fuera = set()
    if "rotacion_meses" in ajustes(estado, wallet):
        fuera = ({p["simbolo"] for p in datos["posiciones"] if p["cubo"] == "seguro"}
                 - {a["simbolo"] for a in en_juego})
    for simbolo in sorted(fuera):
        ordenes.append((simbolo, valor_posicion(estado, buscar_posicion(datos, simbolo)),
                        config.texto("motivo_rotacion_sale")))

    for activo in activos:
        simbolo = activo["simbolo"]
        posicion = buscar_posicion(datos, simbolo)
        actual = valor_posicion(estado, posicion) if posicion else 0.0

        parte = parte_en_tendencia(estado, wallet, activo)
        if parte is None:
            continue        # sin lectura aún: ni se compra ni se vende a ciegas
        partes[simbolo] = parte
        if posicion:
            posicion.setdefault("parte", parte)     # posiciones de antes de esto
        if parte == 0:
            if posicion:
                ordenes.append((simbolo, actual, config.texto("motivo_tendencia_fuera")))
            continue

        diferencia = actual - presupuesto * activo.get("peso", 1) / pesos * parte
        # El umbral es para no retocar lo que ya se tiene. Lo que falta entero
        # se compra siempre: si no, un activo con poco peso no entraría nunca.
        if posicion is None:
            ordenes.append((simbolo, diferencia, config.texto(
                "motivo_rotacion_entra" if activo.get("ticker") else
                "motivo_inversion_inicial" if not filtro else
                "motivo_entrada_directa"
                if lectura_tendencia(estado, wallet, activo) != parte else
                "motivo_tendencia_dentro" if parte == 1 else "motivo_tendencia_mitad")))
        elif filtro and parte != posicion["parte"]:
            # Ha cruzado una de sus medias: se mueve esa mitad aunque no llegue
            # al umbral, que está pensado para desvíos de precio.
            ordenes.append((simbolo, diferencia, config.texto(
                "motivo_tendencia_dentro" if parte == 1 else "motivo_tendencia_mitad")))
        elif abs(diferencia) / presupuesto > umbral:
            ordenes.append((simbolo, diferencia, config.texto(
                "motivo_rebalanceo_sube" if diferencia > 0 else "motivo_rebalanceo_baja")))

    # Las ventas primero: liberan efectivo para las compras de después.
    for simbolo, diferencia, motivo in sorted(ordenes, key=lambda o: -o[1]):
        hecha = False
        if diferencia > 0:
            hecha = vender(estado, wallet, simbolo, diferencia, motivo)
        else:
            importe = min(-diferencia, datos["efectivo"]["seguro"])
            if importe >= orden_minima(wallet):
                hecha = comprar(estado, wallet, simbolo, "seguro", importe, motivo)
        # Se apunta con qué parte ha quedado, para notar cuándo cambia. Si la
        # orden no ha salido no se apunta, y se reintenta en el próximo ciclo.
        posicion = buscar_posicion(datos, simbolo)
        if hecha and posicion and simbolo in partes:
            posicion["parte"] = partes[simbolo]
        # Se sigue mirando su precio, para decir si cambiarlo fue buena idea.
        # Los de la lista del usuario ya tienen siempre precio.
        if hecha and simbolo in fuera and simbolo not in propios:
            datos.setdefault("vendidos", {})[simbolo] = {
                "id": simbolo, "ts": storage.ahora()}


def liberar_efectivo_seguro(estado, wallet, importe):
    """
    Vende parte del cubo seguro para conseguir efectivo.

    Vende de la posición más grande cada vez, no un trozo de cada una: repartir
    genera órdenes diminutas que el mínimo y el filtro de comisión bloquean, y
    además paga una comisión por cada activo en vez de una sola. De paso, tirar
    siempre de la mayor deja el cubo más equilibrado, no menos.

    Solo se usa para la reposición manual del cubo lotería. El bot nunca llama
    a esto por su cuenta.
    """
    datos = estado["wallets"][wallet]
    falta = importe - datos["efectivo"]["seguro"]
    if falta <= 0.01:
        return True

    if valor_invertido(estado, wallet, "seguro") < falta:
        return False

    minima = orden_minima(wallet)

    for _ in range(20):
        if falta <= 0.5:
            break
        posiciones = sorted(
            (p for p in datos["posiciones"] if p["cubo"] == "seguro"),
            key=lambda p: -valor_posicion(estado, p))
        if not posiciones:
            break

        posicion = posiciones[0]
        valor = valor_posicion(estado, posicion)
        # Se pide de más para cubrir la comisión, y nunca menos que la orden
        # mínima ni más de lo que vale la posición.
        pedir = min(max(falta + comision(wallet, falta), minima), valor)

        antes = datos["efectivo"]["seguro"]
        if not vender(estado, wallet, posicion["simbolo"], pedir,
                      "venta para reponer el cubo lotería (decisión manual)"):
            break
        conseguido = datos["efectivo"]["seguro"] - antes
        if conseguido <= 0:
            break
        falta -= conseguido

    return datos["efectivo"]["seguro"] >= importe - 0.5


# --- Cubo lotería: salidas --------------------------------------------
def revisar_salidas(estado, wallet):
    """
    Se revisa antes que nada. Aquí es donde se gana o se pierde de verdad:
    entrar es fácil, salir a tiempo es el problema.
    """
    reglas = ajustes(estado, wallet)
    datos = estado["wallets"][wallet]

    for posicion in list(datos["posiciones"]):
        if posicion["cubo"] != "loteria":
            continue
        precio = precio_de(estado, posicion["simbolo"])
        if not precio:
            continue

        # El máximo alcanzado se actualiza siempre, suba o baje.
        posicion["precio_maximo"] = max(posicion.get("precio_maximo", precio), precio)

        desde_entrada = (precio / posicion["precio_entrada"] - 1) * 100
        desde_maximo = (precio / posicion["precio_maximo"] - 1) * 100
        valor = posicion["cantidad"] * precio

        # 1. Stop de pérdida: se corta y no se discute.
        if desde_entrada <= reglas["stop_perdida"]:
            vender(estado, wallet, posicion["simbolo"], valor,
                   config.texto("motivo_stop_perdida", desde_entrada=desde_entrada))
            continue

        # 2. Desplome desde el máximo: subió y se dio la vuelta.
        if desde_maximo <= reglas["caida_desde_maximo"]:
            vender(estado, wallet, posicion["simbolo"], valor,
                   config.texto("motivo_desplome", desde_maximo=desde_maximo))
            continue

        # 3. Toma de beneficios: al doblar, se recoge la mitad.
        #    Recuperas lo puesto y el resto sigue corriendo sin riesgo propio.
        if not posicion.get("parcial_hecho") and \
           precio >= posicion["precio_entrada"] * reglas["objetivo_parcial"]:
            if vender(estado, wallet, posicion["simbolo"],
                      valor * reglas["fraccion_parcial"],
                      config.texto("motivo_toma_beneficios", objetivo=reglas["objetivo_parcial"])):
                posicion["parcial_hecho"] = True


# --- Cubo lotería: entradas -------------------------------------------
def en_cuarentena(estado, wallet):
    """Activos vetados ahora mismo. De paso limpia los que ya caducaron."""
    datos = estado["wallets"][wallet]
    cuarentena = datos.get("cuarentena", {})
    ahora = datetime.now(timezone.utc)
    vigentes = {}
    for simbolo, hasta in cuarentena.items():
        try:
            if datetime.fromisoformat(hasta) > ahora:
                vigentes[simbolo] = hasta
        except (TypeError, ValueError):
            continue
    datos["cuarentena"] = vigentes
    return set(vigentes)


def abrir_posiciones(estado, wallet, candidatos):
    """
    Abre apuestas nuevas usando SOLO el bolsillo del cubo lotería.
    Nunca toca el dinero del cubo seguro: si el bolsillo se vacía, el bot
    deja de apostar hasta que se reponga a mano.
    """
    if not candidatos:
        return

    datos = estado["wallets"][wallet]
    abiertas = [p for p in datos["posiciones"] if p["cubo"] == "loteria"]
    hueco = ajustes(estado, wallet)["max_posiciones"] - len(abiertas)
    if hueco <= 0:
        return

    disponible = datos["efectivo"]["loteria"]
    presupuesto = valor_cubo(estado, wallet, "loteria")
    tamano = min(presupuesto * ajustes(estado, wallet)["max_por_posicion"], disponible)
    if tamano < config.OPERACION_MINIMA:
        return

    ya_tengo = {p["simbolo"] for p in datos["posiciones"]}
    vetados = en_cuarentena(estado, wallet)

    for candidato in candidatos:
        if candidato["simbolo"] in vetados:
            continue
        if hueco <= 0 or datos["efectivo"]["loteria"] < config.OPERACION_MINIMA:
            break
        if candidato["simbolo"] in ya_tengo:
            continue

        estado["precios"][candidato["simbolo"]] = {
            "precio": candidato["precio"], "wallet": wallet, "ts": storage.ahora(),
        }
        importe = min(tamano, datos["efectivo"]["loteria"])
        motivo = config.texto("motivo_entrada", actividad=candidato["actividad"],
                              cambio=candidato["cambio"])
        if comprar(estado, wallet, candidato["simbolo"], "loteria",
                   importe, motivo, id_fuente=candidato.get("id")):
            ya_tengo.add(candidato["simbolo"])
            hueco -= 1


# --- Aportación periódica ---------------------------------------------
def aportacion_periodica(estado, wallet):
    """
    Mete dinero nuevo cada cierto tiempo, como un plan de inversión.
    Comprar una cantidad fija cada X días, sin intentar acertar el momento,
    es de lo poco con respaldo sólido en inversión pasiva.

    Va entera al cubo seguro. Si fuera al de lotería sería una reposición
    automática, y esa puerta se cerró a propósito.
    """
    a = ajustes(estado, wallet)
    importe = a.get("aportacion_importe", 0.0)
    if importe <= 0:
        return

    datos = estado["wallets"][wallet]
    ultima = datos.get("ultima_aportacion")
    ahora = datetime.now(timezone.utc)

    if ultima:
        transcurrido = (ahora - datetime.fromisoformat(ultima)).days
        if transcurrido < a.get("aportacion_dias", 30):
            return
    else:
        # La primera se programa, no se ejecuta al instante.
        datos["ultima_aportacion"] = ahora.isoformat(timespec="seconds")
        return

    datos["efectivo"]["seguro"] += importe
    datos["aportado"] += importe
    datos["ultima_aportacion"] = ahora.isoformat(timespec="seconds")
    storage.registrar_aportacion(wallet, importe)
    log.info("[%s] Aportación periódica de %.2f €.", wallet, importe)


# --- Interés sobre el efectivo parado ---------------------------------
def aplicar_interes(estado, wallet):
    """
    El efectivo sin invertir no está muerto: en una cuenta remunerada o en
    una stablecoin genera algo. Simularlo hace la curva más honesta,
    sobre todo cuando el escáner no encuentra nada y el dinero se queda quieto.
    """
    a = ajustes(estado, wallet)
    tasa = a.get("interes_anual", 0.0)
    if tasa <= 0:
        return

    datos = estado["wallets"][wallet]
    ahora = datetime.now(timezone.utc)
    ultimo = datos.get("ultimo_interes")
    if not ultimo:
        datos["ultimo_interes"] = ahora.isoformat(timespec="seconds")
        return

    segundos = (ahora - datetime.fromisoformat(ultimo)).total_seconds()
    if segundos <= 0:
        return

    proporcion = segundos / (365 * 24 * 3600)
    ganado = 0.0
    for cubo in ("seguro", "loteria"):
        interes = datos["efectivo"][cubo] * tasa * proporcion
        datos["efectivo"][cubo] += interes
        ganado += interes

    datos["intereses"] = datos.get("intereses", 0.0) + ganado
    datos["ultimo_interes"] = ahora.isoformat(timespec="seconds")


# --- Chequeo de viabilidad --------------------------------------------
def orden_minima(wallet):
    """
    Importe por debajo del cual el bot no operará nunca en esta wallet.
    Con comisión fija manda el filtro de coste; con porcentual, el mínimo.
    """
    reglas = config.COMISION[wallet]
    if reglas["tipo"] == "fijo":
        por_coste = reglas["valor"] / config.COSTE_MAXIMO_OPERACION
    else:
        por_coste = config.OPERACION_MINIMA
    return max(por_coste, config.OPERACION_MINIMA)


def diagnostico(estado, wallet):
    """
    Comprueba si la configuración actual puede funcionar con el capital que
    hay. Sin esto, una wallet mal dimensionada se queda inerte y parece
    estropeada en vez de mal configurada.
    """
    a = ajustes(estado, wallet)
    datos = estado["wallets"][wallet]
    total = valor_total(estado, wallet)
    minima = orden_minima(wallet)
    avisos = []

    if total <= 0:
        return avisos

    # ¿Puede comprar el cubo seguro?
    activos = config.activos_de(estado, wallet, "seguro")
    presupuesto = total * a["reparto"]["seguro"]
    if activos:
        pesos = sum(x.get("peso", 1) for x in activos)
        menor = presupuesto * (min(x.get("peso", 1) for x in activos) / pesos)
        if menor < minima:
            necesita = math.ceil(minima * pesos
                                 / min(x.get("peso", 1) for x in activos))
            avisos.append(config.texto("diag_seguro_no_compra",
                                       menor=menor, minima=minima, necesita=necesita))

    # ¿Puede rebalancear?
    trade = presupuesto * a["umbral_rebalanceo"]
    if presupuesto > 0 and trade < minima:
        # Se redondea hacia arriba: sugerir un margen que tampoco llega
        # sería peor que no sugerir nada.
        necesario = math.ceil(minima / presupuesto * 100)
        limite = config.LIMITES["umbral_rebalanceo"][1] * 100
        arreglo = (config.texto("diag_margen_subir", necesario=necesario)
                   if necesario <= limite else
                   config.texto("diag_margen_imposible", limite=limite))
        avisos.append(config.texto(
            "diag_rebalanceo_nunca", umbral=a["umbral_rebalanceo"] * 100,
            trade=trade, minima=minima, arreglo=arreglo))

    # ¿Puede apostar el cubo lotería?
    objetivo_lot = total * a["reparto"]["loteria"]
    if objetivo_lot > 0:
        apuesta = objetivo_lot * a["max_por_posicion"]
        if apuesta < minima:
            avisos.append(config.texto(
                "diag_loteria_no_abre", apuesta=apuesta, minima=minima,
                necesario=minima / a["max_por_posicion"]))
        elif valor_cubo(estado, wallet, "loteria") < minima:
            avisos.append(config.texto("diag_loteria_vacio"))

    return avisos


# --- Cartera de referencia: comprar y no tocar nada -------------------
def actualizar_referencia(estado, wallet):
    """
    Simula en paralelo qué habría pasado comprando los mismos activos al
    principio y no tocando nada más: sin rebalanceos, sin stops, sin escaneo.

    Es la única forma de responder a la pregunta que importa. Si dentro de
    unos meses las dos curvas van iguales, toda la maquinaria del bot es
    ruido caro y conviene saberlo. No opera: solo calcula.
    """
    datos = estado["wallets"][wallet]
    ref = datos.setdefault("referencia", {"posiciones": {}, "aportado": 0.0})

    activos = [a for a in config.activos_de(estado, wallet, "seguro")
               if precio_de(estado, a["simbolo"])]
    if not activos:
        return

    # Dinero pendiente de invertir en la referencia: el capital inicial la
    # primera vez, y luego cada aportación periódica que reciba la wallet.
    pendiente = datos["aportado"] - ref["aportado"]
    if pendiente > 0.01:
        pesos = sum(a.get("peso", 1) for a in activos)
        for activo in activos:
            parte = pendiente * (activo.get("peso", 1) / pesos)
            precio = precio_de(estado, activo["simbolo"])
            # Paga los mismos costes de entrada que el bot: si no, la
            # comparación estaría trucada a favor de la referencia.
            coste = comision(wallet, parte)
            neto = max(parte - coste, 0.0)
            precio_real = precio * (1 + deslizamiento(wallet, "seguro"))
            ref["posiciones"][activo["simbolo"]] = (
                ref["posiciones"].get(activo["simbolo"], 0.0) + neto / precio_real)
        ref["aportado"] = datos["aportado"]


def valor_referencia(estado, wallet):
    ref = estado["wallets"][wallet].get("referencia")
    if not ref:
        return None
    total = 0.0
    for simbolo, cantidad in ref["posiciones"].items():
        precio = precio_de(estado, simbolo)
        if precio:
            total += cantidad * precio
    return total if ref["posiciones"] else None


# --- Punto de entrada de la estrategia --------------------------------
def ejecutar(estado, wallet, candidatos=None):
    if not mercado_abierto(wallet):
        return
    if not any(precio_de(estado, a["simbolo"]) for a in config.activos_de(estado, wallet)):
        log.warning("[%s] Sin precios válidos, no se opera este ciclo.", wallet)
        return

    aplicar_interes(estado, wallet)      # el efectivo parado renta algo
    aportacion_periodica(estado, wallet) # dinero nuevo si toca
    actualizar_referencia(estado, wallet)  # cartera de comparación, no opera

    revisar_salidas(estado, wallet)      # primero cerrar lo que toque
    recortar_loteria(estado, wallet)     # recortar el exceso si lo hay
    ajustar_seguro(estado, wallet)       # mantener el ancla en su sitio
    abrir_posiciones(estado, wallet, candidatos or [])