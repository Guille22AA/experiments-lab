"""
¿Ha salido bien cada decisión del bot?

Mira cada compra y cada venta del historial y la compara con lo que ha hecho
el precio después. Solo lee: no opera ni cambia nada.
"""
from datetime import datetime, timedelta

import storage
from textos import TEXTOS

# Por debajo del 1 % del importe no se considera ni acierto ni fallo.
MARGEN_IGUAL = 0.01

# El primer reparto no es una decisión: el bot siempre lo compra. El motivo se
# guarda en el idioma que hubiera ese día, así que se miran los dos.
_REPARTO_INICIAL = {t["motivo_inversion_inicial"] for t in TEXTOS.values()}


def _precio_reciente(estado, simbolo):
    """
    Precio de ahora, o None si ese activo ya no se sigue: comparar con un
    precio de hace semanas daría un veredicto falso. "Ahora" es la última
    lectura del bot, no el reloj, por si el PC ha estado apagado.
    """
    dato = estado["precios"].get(simbolo)
    ultima = estado.get("ultima_consulta")
    if not dato or not dato["ts"] or not ultima:
        return None
    edad = datetime.fromisoformat(ultima) - datetime.fromisoformat(dato["ts"])
    return dato["precio"] if edad <= timedelta(days=1) else None


def evaluar(estado, wallet, limite=50):
    """
    Lista de decisiones, de la más reciente a la más antigua.

    Una compra sale bien si el precio sube; una venta, si baja: esa caída es
    la que se ha evitado. Si lo comprado ya se vendió entero, la compra se
    mide hasta esa venta, no hasta hoy. La comisión se resta siempre.
    """
    operaciones = sorted(storage.leer_operaciones(wallet, limite=1000),
                         key=lambda o: o["id"])
    filas = []
    cantidad = {}       # lo que quedaba de cada activo tras cada operación
    abiertas = {}       # compras de cada activo que aún no se han cerrado

    for o in operaciones:
        simbolo = o["simbolo"]
        compra = o["tipo"] == "compra"
        fila = {**{k: o[k] for k in ("ts", "tipo", "cubo", "simbolo", "importe", "motivo")},
                "precio": o["precio"], "comision": o["comision"],
                "precio_final": None, "cerrada": False}

        if compra:
            cantidad[simbolo] = cantidad.get(simbolo, 0.0) + o["cantidad"]
            abiertas.setdefault(simbolo, []).append(fila)
        else:
            antes = cantidad.get(simbolo, 0.0)
            cantidad[simbolo] = max(antes - o["cantidad"], 0.0)
            if cantidad[simbolo] <= antes * 0.001:      # vendido entero
                for anterior in abiertas.pop(simbolo, []):
                    anterior.update(precio_final=o["precio"], cerrada=True)

        if o["motivo"] not in _REPARTO_INICIAL:
            filas.append(fila)

    for fila in filas:
        final = fila.pop("precio_final") or _precio_reciente(estado, fila["simbolo"])
        comision, precio = fila.pop("comision"), fila.pop("precio")
        if final is None:
            fila.update(cambio_pct=None, resultado=None, veredicto=None)
            continue
        cambio = final / precio - 1
        a_favor = cambio if fila["tipo"] == "compra" else -cambio
        resultado = fila["importe"] * a_favor - comision
        if abs(resultado) < fila["importe"] * MARGEN_IGUAL:
            veredicto = "igual"
        else:
            veredicto = "bien" if resultado > 0 else "mal"
        fila.update(cambio_pct=cambio * 100, resultado=resultado, veredicto=veredicto)

    return filas[::-1][:limite]
