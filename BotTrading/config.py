"""
Configuración central. Todo lo que se puede tocar sin entrar en el resto del código.
Paso 1: solo seguimiento de precios. Todavía no hay lógica de compra/venta.
"""
import sys
from pathlib import Path

import textos

# --- Rutas -------------------------------------------------------------
# Por defecto los datos van a una carpeta "data" dentro del proyecto.
#
# Empaquetado con PyInstaller (--onefile): __file__ apuntaría a la carpeta
# temporal donde se descomprime el .exe en cada arranque, que se borra al
# cerrar. data/ tiene que vivir junto al .exe de verdad para sobrevivir a un
# reinicio, de ahí mirar sys.executable cuando sys.frozen está activo.
if getattr(sys, "frozen", False):
    PROJECT_DIR = Path(sys.executable).resolve().parent
else:
    PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "data"

STATE_FILE = DATA_DIR / "estado.json"
BACKUP_DIR = DATA_DIR / "backups"
DB_FILE = DATA_DIR / "historial.sqlite"
LOG_DIR = DATA_DIR / "logs"
COINGECKO_KEY_FILE = DATA_DIR / "coingecko_key.txt"
LICENCIA_FILE = DATA_DIR / "licencia.txt"
LICENCIA_ESTADO_FILE = DATA_DIR / "licencia_estado.json"
IDIOMA_FILE = DATA_DIR / "idioma.txt"

# --- Idioma --------------------------------------------------------------
# "es" si no se dice lo contrario: así la copia personal no cambia nunca.
# Para preparar una copia vendible en inglés: escribir "en" en
# data/idioma.txt antes de empaquetar. No hay selector en el panel todavía
# a propósito — un ajuste más si algún día hace falta, no antes.
def idioma():
    try:
        # "utf-8-sig" y no "utf-8": el Bloc de notas y PowerShell
        # (Out-File -Encoding utf8) escriben con BOM por defecto en Windows,
        # y un BOM sin quitar hacía que "en" no coincidiera con nada y se
        # quedara siempre en español en silencio.
        valor = IDIOMA_FILE.read_text(encoding="utf-8-sig").strip().lower()
        return valor if valor in ("es", "en") else "es"
    except OSError:
        return "es"


def texto(clave, **kw):
    """Busca una plantilla de texto en textos.TEXTOS en el idioma activo."""
    plantilla = textos.TEXTOS[idioma()][clave]
    return plantilla.format(**kw) if kw else plantilla

# --- Moneda ------------------------------------------------------------
# Todo se normaliza a euros para poder sumar los dos lados.
MONEDA = "EUR"

# --- Clave de CoinGecko --------------------------------------------------
# CoinGecko empezó a exigir una clave "Demo" (gratis, sin tarjeta) incluso
# para el uso público: sin ella, bloquea las peticiones con un 403.
# Se saca de data/coingecko_key.txt para no tener que tocar el código ni
# subir la clave a ningún sitio. Si el archivo no existe, se sigue
# intentando sin clave (por si CoinGecko vuelve a permitirlo).
def coingecko_api_key():
    try:
        return COINGECKO_KEY_FILE.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def cabeceras_coingecko():
    """Cabeceras para cualquier petición a CoinGecko. Añade la clave si hay una guardada."""
    cabeceras = {"User-Agent": "BotTrading/0.1"}
    clave = coingecko_api_key()
    if clave:
        cabeceras["x-cg-demo-api-key"] = clave
    return cabeceras

# --- Licencia (opcional, solo para copias vendidas) ---------------------
# Vacío = desactivado: la copia de Guille, y cualquier clon sin esto
# configurado, arrancan igual que siempre, sin pedir nada. Para vender una
# copia: poner aquí la URL del servidor de licencias (proyecto aparte,
# "BotTrading-servidor-licencias") antes de empaquetarla, y que el comprador ponga su
# clave en data/licencia.txt. Ver licencias.py.
SERVIDOR_LICENCIAS = ""
# Si el servidor no responde (red caída, servidor de pago sin pagar ese mes…)
# se concede este margen desde la última comprobación válida, para no dejar
# tirado a un comprador legítimo por un corte puntual.
LICENCIA_GRACIA_DIAS = 7

# --- Activos que vigila el bot ----------------------------------------
# "id" es lo que usa la fuente de precios. "simbolo" es lo que se ve en pantalla.
ACTIVOS = {
    # "peso" reparte el cubo seguro. Todas a 1 salvo la stablecoin, que lleva
    # el doble: las cinco criptos grandes se mueven casi a la vez, así que
    # tener cinco no es diversificar, es la misma apuesta cinco veces. USDC
    # es el único ancla real cuando todo cae a la vez.
    "crypto": [
        {"simbolo": "BTC",  "id": "bitcoin",     "nombre": "Bitcoin",  "cubo": "seguro", "peso": 1},
        {"simbolo": "ETH",  "id": "ethereum",    "nombre": "Ethereum", "cubo": "seguro", "peso": 1},
        {"simbolo": "SOL",  "id": "solana",      "nombre": "Solana",   "cubo": "seguro", "peso": 1},
        {"simbolo": "BNB",  "id": "binancecoin", "nombre": "BNB",      "cubo": "seguro", "peso": 1},
        {"simbolo": "XRP",  "id": "ripple",      "nombre": "XRP",      "cubo": "seguro", "peso": 1},
        {"simbolo": "USDC", "id": "usd-coin",    "nombre": "USDC (estable)", "cubo": "seguro", "peso": 2},
    ],
    "broker": [
        {"simbolo": "SP500", "id": "^GSPC",     "nombre": "S&P 500",     "cubo": "seguro", "peso": 1},
        {"simbolo": "ORO",   "id": "GC=F",      "nombre": "Oro",         "cubo": "seguro", "peso": 1},
        {"simbolo": "EUSTX", "id": "^STOXX50E", "nombre": "Europa 50",   "cubo": "seguro", "peso": 1, "rota": True},
        {"simbolo": "EMERG", "id": "EEM",       "nombre": "Emergentes",  "cubo": "seguro", "peso": 1, "rota": True},
        {"simbolo": "BONOS", "id": "AGG",       "nombre": "Renta fija",  "cubo": "seguro", "peso": 1},
    ],
}


def activos_de(estado, wallet, cubo=None):
    """
    La lista viva de activos de una wallet. Vive en estado, no aquí: el
    usuario puede añadir, quitar o repesar activos desde el panel. ACTIVOS de
    arriba se queda solo como valor de fábrica (estado nuevo y "restaurar
    por defecto").
    """
    activos = estado["wallets"][wallet]["activos"]
    if cubo is None:
        return activos
    return [a for a in activos if a["cubo"] == cubo]


def activos_en_juego(estado, wallet):
    """
    Los activos que el cubo seguro tiene que tener ahora mismo: la lista del
    usuario, con los marcados como "rota" cambiados por los elegidos en la
    última rotación (ver bot.actualizar_rotacion).

    La lista del usuario no se modifica nunca. Por eso, al apagar la rotación,
    vuelven solos los de siempre, y la cartera de referencia sigue siendo fija.
    """
    base = activos_de(estado, wallet, "seguro")
    datos = estado["wallets"][wallet]
    elegidos = datos.get("rotacion", {}).get("elegidos", [])
    if (datos["ajustes"].get("rotacion_meses", 0) <= 0
            or len(elegidos) != sum(1 for a in base if a.get("rota"))):
        return base
    turno = iter(elegidos)
    return [{**a, **next(turno)} if a.get("rota") else a for a in base]


# --- Rotación del bróker ----------------------------------------------
# Cada cuántos días se vuelve a mirar qué ha subido más.
ROTACION_CADA_DIAS = 30
# Con menos meses se persigue el ruido: con 3 salía peor que no rotar.
ROTACION_MESES_MINIMO = 3
# Entre qué se elige: ETF grandes de países, sectores, materias primas y renta
# fija. Todos cotizan en dólares. Faltan a propósito los que repiten lo que ya
# está fijo (S&P 500, oro y renta fija de EE. UU.).
UNIVERSO_ROTACION = {
    "QQQ": "Nasdaq 100", "IWM": "EE. UU. pequeñas", "MDY": "EE. UU. medianas",
    "FEZ": "Europa 50", "EFA": "Desarrollados sin EE. UU.", "EWJ": "Japón",
    "EWG": "Alemania", "EWU": "Reino Unido", "EEM": "Emergentes", "FXI": "China",
    "EWZ": "Brasil", "EWT": "Taiwán", "EWY": "Corea", "EWA": "Australia",
    "EWC": "Canadá", "SLV": "Plata", "DBC": "Materias primas", "USO": "Petróleo",
    "TLT": "Bonos EE. UU. largo plazo", "IEF": "Bonos EE. UU. medio plazo",
    "SHY": "Bonos EE. UU. corto plazo", "TIP": "Bonos ligados a la inflación",
    "LQD": "Bonos de empresas", "HYG": "Bonos de alto rendimiento",
    "VNQ": "Inmobiliario", "XLK": "Tecnología", "XLE": "Energía",
    "XLF": "Bancos y seguros", "XLV": "Salud", "XLI": "Industria",
    "XLP": "Consumo básico", "XLU": "Eléctricas y agua", "XLY": "Consumo y ocio",
    "XLB": "Materiales", "IBB": "Biotecnología", "SMH": "Semiconductores",
}
# El mismo activo con otro identificador: evita vender uno para comprar el otro.
ROTACION_EQUIVALE = {"FEZ": "^STOXX50E"}

# --- Capital simulado inicial -----------------------------------------
# Dinero ficticio. No tiene nada que ver con dinero real.
# Mínimos funcionales, no cifras arbitrarias: por debajo de esto el filtro de
# comisiones bloquea las operaciones y las wallets se quedan inertes.
CAPITAL_INICIAL = {
    "crypto": 300.0,
    "broker": 2500.0,
}

# --- Ajustes por defecto ----------------------------------------------
# Son solo el punto de partida. Los valores que manda el bot viven en
# data/estado.json y se cambian desde el engranaje de cada wallet.
# Si tocas algo aquí, solo afecta a wallets nuevas o tras borrar data/.
def ajustes_por_defecto(wallet):
    return {
        # El cubo lotería de cripto sale desactivado: con datos de 2019 a 2026
        # perdía dinero con 17 combinaciones distintas de entradas y salidas, y
        # elegir monedas al azar solía ir mejor. Se puede activar en el panel.
        "reparto": ({"seguro": 1.0, "loteria": 0.0} if wallet == "crypto"
                    else {"seguro": 0.85, "loteria": 0.15}),
        # Aportación periódica. En 0 está desactivada.
        # Va entera al cubo seguro: si fuera al de lotería, sería una
        # reposición automática, justo lo que el diseño evita.
        "aportacion_importe":  0.0,
        "aportacion_dias":      30,
        # Interés sobre el efectivo parado, al año.
        # Bróker: cuentas remuneradas tipo Trade Republic rondan el 3 %.
        # Cripto: una stablecoin en un protocolo grande, más conservador.
        "interes_anual": 0.0304 if wallet == "broker" else 0.02,
        # El bróker necesita un margen mayor: con comisión fija de 1 € y el
        # filtro del 1 %, una orden ha de superar los 100 €. Con umbral del
        # 5 % sobre 1.000 € saldrían órdenes de 50 € y no se ejecutaría ninguna.
        # El bróker necesita margen mayor: con 1 € fijo por orden y el filtro
        # del 1 %, una orden ha de superar los 100 €. Sobre un cubo seguro de
        # 2.125 € un desvío del 5 % son 106 €, que pasa por los pelos: si el
        # mercado cae, deja de pasar. Con el 8 % hay margen de sobra.
        "umbral_rebalanceo": 0.08 if wallet == "broker" else 0.05,
        # Días que un activo queda vetado tras cerrarse su posición. Sin esto,
        # un token que salta por stop puede recomprarse en el ciclo siguiente
        # y generar comisiones en bucle.
        "cuarentena_dias":       5,
        "stop_perdida":      -28.0,
        "objetivo_parcial":    2.0,
        "fraccion_parcial":    0.5,
        "caida_desde_maximo":-35.0,
        # Con 300 € en cripto el cubo lotería son 45 €: 4 apuestas de hasta
        # 13,50 € cada una. Por debajo de eso el mínimo de 5 € las bloquearía.
        "max_posiciones":        4,
        "max_por_posicion":   0.30,

        # Filtro de tendencia del cubo seguro, solo en cripto: cada moneda se
        # tiene únicamente mientras cotiza por encima de su media de estos
        # días; si no, su parte espera en efectivo. Sirve para recortar las
        # caídas grandes. 0 = desactivado. En bróker empeoraba, así que no está.
        #
        # 50 días y no 150 porque esta wallet va a por las subidas: la parte
        # tranquila ya es el bróker. Una media corta entra antes en los
        # rebotes y se equivoca más veces. Entre 30 y 70 días salía parecido.
        #
        # Con una segunda media, el dinero de cada moneda va en dos mitades,
        # una con cada una. 0 = sin segunda media.
        **({"tendencia_dias": 50, "tendencia_dias_rapida": 0}
           if wallet == "crypto" else {}),

        # Rotación, solo en bróker: los activos marcados como "rota" se cambian
        # una vez al mes por los que más han subido en estos meses. 0 = apagada.
        # Con datos desde 2006, entre 6 y 15 meses mejoraba a no rotar; 12 es
        # lo habitual en este tipo de estrategia. En cripto perdía siempre.
        **({"rotacion_meses": 12} if wallet == "broker" else {}),

        # Filtros de entrada del escáner. Antes vivían fijos en
        # FILTROS_LOTERIA; ahora son ajustes editables desde el panel, para
        # que se pueda ver y tocar exactamente qué hace que algo entre —
        # necesario para poder replicar la entrada a mano, con dinero real,
        # sabiendo el motivo. Descartan lo obviamente malo, no predicen nada.
        **({
            "filtro_mcap_minimo":      20_000_000.0,  # nada microscópico
            "filtro_mcap_maximo":   3_000_000_000.0,  # si ya es gigante, no queda recorrido
            "filtro_volumen_minimo":    1_000_000.0,  # que se pueda entrar y salir
            "filtro_ratio_vol_mcap":          0.05,   # actividad real, no volumen fantasma
            "filtro_subida_min":               3.0,   # algo se está moviendo
            "filtro_subida_max":              40.0,   # si ya voló, no se persigue
        } if wallet == "crypto" else {
            "filtro_volumen_minimo":      500_000.0,
            "filtro_ratio_vol_medio":         1.5,    # volumen por encima de su media
            "filtro_subida_min":              2.0,
            "filtro_subida_max":             20.0,
        }),
    }


# Margen del filtro de tendencia: el cierre tiene que pasar la media por este
# porcentaje, hacia arriba para entrar y hacia abajo para salir. Sin él, una
# moneda pegada a su media entraría y saldría cada día pagando comisiones.
TENDENCIA_BANDA = 0.03
# Con menos días, la media sigue tan de cerca al precio que no filtra nada.
TENDENCIA_DIAS_MINIMO = 20

# Límites de seguridad. Ningún ajuste puede salirse de aquí, ni escribiendo
# a mano en el JSON: un reparto del 90 % en lotería no es una preferencia,
# es un error que arruina el diseño entero.
LIMITES = {
    "reparto_loteria":     (0.0, 0.40),
    "umbral_rebalanceo":   (0.01, 0.30),
    "stop_perdida":        (-80.0, -5.0),
    "objetivo_parcial":    (1.2, 10.0),
    "fraccion_parcial":    (0.1, 1.0),
    "caida_desde_maximo":  (-90.0, -10.0),
    "max_posiciones":      (1, 20),
    "max_por_posicion":    (0.05, 1.0),
    "aportacion_importe":  (0.0, 100000.0),
    "aportacion_dias":     (1, 365),
    "interes_anual":       (0.0, 0.20),
    "cuarentena_dias":     (0, 90),
    # Tope de 200: solo hay un año de histórico gratis y hace falta margen.
    "tendencia_dias":      (0, 200),
    "tendencia_dias_rapida": (0, 200),
    "rotacion_meses":      (0, 18),
    "filtro_mcap_minimo":    (0.0, 1_000_000_000.0),
    "filtro_mcap_maximo":    (1_000_000.0, 100_000_000_000.0),
    "filtro_volumen_minimo": (0.0, 1_000_000_000.0),
    "filtro_ratio_vol_mcap": (0.0, 2.0),
    "filtro_ratio_vol_medio":(0.1, 10.0),
    "filtro_subida_min":     (0.0, 100.0),
    "filtro_subida_max":     (0.0, 300.0),
}

# --- Deslizamiento (slippage) -----------------------------------------
# Nunca se compra al precio exacto que se ve: hay horquilla entre compra y
# venta, y en activos pequeños la propia orden mueve el precio. Sin esto la
# simulación es optimista, justo en el cubo que peor información da.
DESLIZAMIENTO = {
    "crypto": {"seguro": 0.0010, "loteria": 0.0150},
    "broker": {"seguro": 0.0005, "loteria": 0.0030},
}

# --- Frecuencia del escaneo -------------------------------------------
# Los filtros de entrada miran el cambio de 24 h, un dato que apenas se
# mueve en cinco minutos. Escanear más a menudo no aporta información,
# solo da más ocasiones de entrar.
ESCANEO_CADA_SEGUNDOS = 3600

# Días que se sigue mirando el precio de una apuesta ya vendida, solo para
# poder decir en el panel si venderla fue buena idea.
DIAS_SEGUIR_VENDIDOS = 90

# --- Fiscalidad (informativo) -----------------------------------------
# Tramos del ahorro en España. Solo se muestra una estimación: el impuesto
# no se descuenta de la simulación porque se paga aparte, en la declaración.
TRAMOS_AHORRO = [(6000, 0.19), (50000, 0.21), (200000, 0.23),
                 (300000, 0.27), (float("inf"), 0.30)]

# --- Reglas de rebalanceo ---------------------------------------------
# Cuánto se tiene que desviar algo de su objetivo antes de que el bot actúe.
# 0.05 = 5 puntos porcentuales sobre el total de la wallet.
# Sin este margen, el bot rebalancearía a diario y se lo comerían las comisiones.
UMBRAL_REBALANCEO = 0.05

# Nunca operar por menos de esto: una orden pequeña se la come la comisión.
OPERACION_MINIMA = 5.0

# Y, sobre todo, no operar si la comisión se lleva más de este porcentaje del
# importe. Es el filtro que de verdad importa con comisiones fijas: un euro
# sobre 37 € es un 2,7 % de entrada, y un 5,4 % contando la salida.
# Excepción: cerrar una posición entera siempre se permite, o una que se
# hunda quedaría atrapada para siempre.
COSTE_MAXIMO_OPERACION = 0.01

# Comisiones simuladas. Se restan de verdad, para que la curva no mienta.
# Los exchanges cobran un porcentaje; los brókers europeos modernos, una
# cantidad fija por orden. La diferencia importa: con comisión fija, una
# compra de 30 € se lleva un 3,3 % de entrada solo en costes.
COMISION = {
    "crypto": {"tipo": "porcentaje", "valor": 0.0025, "minimo": 0.0},
    "broker": {"tipo": "fijo",       "valor": 1.0,    "minimo": 0.0},
}

# El bróker solo opera de lunes a viernes. La cripto, todos los días.
SOLO_DIAS_HABILES = {"crypto": False, "broker": True}

# --- Cubo lotería: de dónde salen los candidatos -----------------------
# Cripto: escaneo abierto sobre las monedas con más volumen del mercado.
#         No hay lista fija, el bot mira lo que hay cada vez.
# Bróker: no existe un escáner gratuito de toda la bolsa, así que se vigila
#         un universo amplio de valores conocidos por moverse mucho.
UNIVERSO_LOTERIA = {
    "crypto": {"tipo": "escaneo", "cuantas": 250},
    # No existe un escáner gratuito de toda la bolsa, así que se vigila un
    # universo amplio de valores conocidos por moverse mucho. Ampliarlo da más
    # candidatos sin relajar los filtros, que es lo único que no conviene tocar:
    # con 24 tickers era normal que ningún valor cumpliera las tres condiciones
    # a la vez en un día tranquilo y el cubo se quedara con una sola posición.
    # KEEL es la antigua BITF (Bitfarms) y XYZ la antigua SQ (Block).
    "broker": {"tipo": "universo", "tickers": [
        # Tecnología y semiconductores
        "TSLA", "NVDA", "AMD", "SMCI", "MU", "INTC", "AVGO", "QCOM",
        "ARM", "MRVL", "ON", "WOLF", "ASML", "TSM",
        # Software y plataformas
        "PLTR", "SNOW", "CRWD", "NET", "DDOG", "MDB", "ZS", "PANW",
        "U", "RBLX", "SHOP", "SPOT", "SNAP", "PINS", "TTD",
        # Cripto y fintech
        "COIN", "MSTR", "RIOT", "MARA", "CLSK", "HUT", "KEEL",
        "SOFI", "AFRM", "UPST", "HOOD", "PYPL", "XYZ", "NU",
        # Vehículos eléctricos y movilidad
        "RIVN", "LCID", "NIO", "XPEV", "LI", "CHPT", "PLUG", "QS",
        # Consumo y ocio
        "DKNG", "CVNA", "GME", "AMC", "CHWY", "ETSY", "ABNB", "UBER",
        "LYFT", "DASH", "W", "PTON",
        # Biotecnología
        "MRNA", "NVAX", "BNTX", "SRPT", "VKTX", "IONQ",
        # Energía y materias primas
        "OXY", "DVN", "FSLR", "ENPH", "RUN", "UEC", "CCJ",
        # ETFs volátiles y apalancados
        "ARKK", "ARKG", "SOXL", "TQQQ", "TNA", "LABU", "XBI", "KWEB",
        "GDXJ", "URA", "JETS", "IBIT",
    ]},
}

# Los filtros de entrada en sí (mcap, volumen, subida mínima/máxima...) ya
# no están aquí fijos: son ajustes editables por wallet, ver
# ajustes_por_defecto() más arriba y config.LIMITES para sus rangos.

# --- Reglas de salida del cubo lotería ---------------------------------
# Aquí es donde se gana o se pierde de verdad. Valores fijos a propósito:
# un sistema que se recalibra solo va siempre un paso por detrás.
SALIDA_LOTERIA = {
    "stop_perdida":        -28.0,   # % desde el precio de entrada
    "objetivo_parcial":      2.0,   # al doblar...
    "fraccion_parcial":      0.5,   # ...vender la mitad y dejar correr el resto
    "caida_desde_maximo":  -35.0,   # si se desploma desde su máximo, fuera
}

# Cuánto puede pesar una sola apuesta dentro del cubo lotería.
MAX_POR_POSICION_LOTERIA = 0.25
MAX_POSICIONES_LOTERIA = 5

# --- Deslizamiento -----------------------------------------------------
# Nunca compras al precio exacto que ves: hay horquilla, y una orden mueve
# algo el precio. Sin esto la simulación es optimista, que es justo el
# error peligroso antes de plantearse dinero real.
DESLIZAMIENTO = {
    "crypto": {"seguro": 0.001, "loteria": 0.015},   # 0,1 % y 1,5 %
    "broker": {"seguro": 0.0005, "loteria": 0.003},
}

# --- Cuarentena --------------------------------------------------------
# Tras cerrar una apuesta, no se vuelve a entrar en ese activo durante unos
# días. Sin esto, un token que salta por stop y sigue pasando los filtros se
# recompra al ciclo siguiente: una máquina de generar comisiones.
CUARENTENA_DIAS = 5

# --- Impuestos (informativo) -------------------------------------------
# Tramos del ahorro en España. Solo se estima sobre ganancias realizadas,
# para que se vea el arrastre fiscal de operar mucho. No es asesoramiento.
TRAMOS_IRPF_AHORRO = [
    (6000, 0.19), (50000, 0.21), (200000, 0.23), (300000, 0.27), (float("inf"), 0.28),
]

# --- Tiempos -----------------------------------------------------------
INTERVALO_SEGUNDOS = 300      # cada cuánto consulta precios (5 min)
# El escaneo va aparte: los filtros de entrada usan el cambio de 24 h, que no
# se mueve en cinco minutos. Escanear más a menudo no aporta información,
# solo da más ocasiones de entrar y rotar.
INTERVALO_ESCANEO = 3600      # una vez por hora
DIAS_GUARDAR_LOGS = 30        # los logs más viejos se borran solos

# --- Servidor web ------------------------------------------------------
HOST = "127.0.0.1"            # solo localhost, no accesible desde fuera
PUERTO = 5000