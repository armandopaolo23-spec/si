"""Reconocimiento de acordes a partir de la energia por semitono.

Un acorde se acepta si pasa dos pruebas.

Presencia por nota: de las notas que el acorde pedia, cuantas suenan por
encima del piso del espectro. Tienen que ser al menos el 70%, y las que no
llegan son la devolucion util para quien esta aprendiendo ("falta la 3a").

Comparacion contra los otros acordes: ninguno puede explicar lo que sono tanto
o mejor que el pedido. Contra cada uno se miran solo las notas que los
distinguen (de Em contra Am: el si y el sol de Em contra el la y el do de Am),
y las del pedido tienen que sonar al menos MARGEN_PAR_DB mas. Si uno contiene
al otro (A y Amaj7), lo que decide es si las notas de mas suenan por encima
de lo tipico del espectro.

Por que asi
-----------
La presencia sola no alcanza. Con el microfono de una laptop y una guitarra
real casi todos los semitonos tienen algo de energia (ruido de las cuerdas,
eco, resonancias de la caja, que en la guitarra medida estan en La2-La#2 y
Sol#3-La3 y suenan casi tan fuerte como lo tocado), asi que tocando Em las
cinco notas de Am pasaban el piso. Y E2, a 82 Hz, no llega nunca.

Antes la comparacion era por croma: el vector plegado a 12 clases contra
una plantilla teorica de cada acorde. En rasgueos sinteticos andaba, pero
con la guitarra real el croma nunca nombro Em tocando Em (decia B7 o G): la
plantilla supone notas graves fuertes y pocos armonicos, y ese microfono da
lo contrario. Con 43 rasgueos reales de Em, Am, B7, C, G y D, juzgado cada
uno contra los seis, la regla por croma aceptaba 30 correctos y 14 de 215
equivocados (Em pasaba por Am); la de notas que distinguen acepta 29 y 1.
Con rasgueos sinteticos de las 61 canciones de canciones.json, comparando
contra los acordes de cada cancion, acepta el 94.0% de los correctos (antes
99.5%) y rechaza el 99.81% de los equivocados (antes 98.26%): es mas
estricta, que es lo que se eligio.

Casi todo lo que rechazaba de los correctos era un acorde contra otro que lo
contiene: G por Gmaj7, E por E9 o Emaj7. La nota de mas aparecia sola, como
tercer armonico o como derrame de una vecina, y desde _es_eco ya no cuenta.
Con otra medicion sintetica (cada acorde contra los de su cancion, tres
microfonos) los correctos pasaron del 96.1% al 99.5% y los equivocados
aceptados del 0.25% al 0.35%: lo que se paga es que tocar Gmaj7 cuando se
pide G ahora vale. Con los rasgueos reales no se acepta ninguno de mas.

Contra que acordes se compara: los abiertos basicos mas los de la pista, no
contra todos los conocidos. Contra los 156 de canciones.json siempre aparece
otro que comparte casi todas las notas (A y A/B, Am y Cmaj7).

El croma sigue sirviendo para nombrar lo que sono cuando ningun acorde le
gano al pedido pero tampoco paso la presencia.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from audio.croma import MIDI_MINIMO, NOTAS, indice_de_midi
from audio.notas import hz_a_midi, midi_a_hz

# Acordes abiertos basicos, con las notas que suenan en su posicion habitual.
ACORDES_ABIERTOS = {
    "Em": (40, 47, 52, 55, 59, 64),
    "E": (40, 47, 52, 56, 59, 64),
    "Am": (45, 52, 57, 60, 64),
    "A": (45, 52, 57, 61, 64),
    "C": (48, 52, 55, 60, 64),
    "G": (43, 47, 50, 55, 59, 67),
    "D": (50, 57, 62, 66),
}

ARMONICOS_PLANTILLA = 4       # cuantos armonicos modela cada nota
DECAIMIENTO_PLANTILLA = 0.6   # cuanto pesa cada armonico respecto al anterior

PERCENTIL_PISO = 25           # el ruido de fondo del propio espectro
FACTOR_PISO = 3.0             # cuanto hay que superarlo para contar como nota
FRACCION_MINIMA = 0.7         # notas del acorde que tienen que sonar

# Contra otro acorde, cuantos dB mas tienen que sonar las notas que solo
# tiene el pedido que las que solo tiene el otro.
MARGEN_PAR_DB = 2.0
# Si uno contiene al otro, cuantos dB sobre lo tipico del espectro tienen que
# sonar las notas de mas para contar.
MARGEN_EXTRA_DB = 4.0
# Semitonos del tercer armonico de una nota (una octava y una quinta).
TERCER_ARMONICO = 19
# Una nota de mas a un semitono de una pedida solo cuenta si suena a lo sumo
# estos dB menos que ella: con menos es la energia que derrama la pedida.
MARGEN_VECINA_DB = 9.0


@dataclass(frozen=True)
class Reconocimiento:
    acertado: bool
    fraccion: float          # proporcion de las notas pedidas que sonaron
    faltantes: tuple         # midis pedidos que no se oyeron
    nombre_oido: str         # a que acorde se parece lo que sono, o None


def croma(energias):
    """Pliega la energia por semitono a las 12 clases de nota, normalizada."""
    if energias is None:
        return np.zeros(12)
    vector = np.zeros(12)
    for indice, valor in enumerate(np.asarray(energias)):
        vector[(MIDI_MINIMO + indice) % 12] += valor
    norma = np.linalg.norm(vector)
    return vector / norma if norma else vector


def plantilla(midis, armonicos=ARMONICOS_PLANTILLA,
              decaimiento=DECAIMIENTO_PLANTILLA):
    """Croma que produciria ese conjunto de notas, con sus armonicos.

    Los armonicos importan: el tercero de una nota cae en su quinta, asi que
    una plantilla de clases puras no se parece a lo que mide el microfono.
    """
    vector = np.zeros(12)
    for midi in midis:
        for orden in range(1, armonicos + 1):
            clase = int(round(hz_a_midi(midi_a_hz(midi) * orden))) % 12
            vector[clase] += decaimiento ** (orden - 1)
    norma = np.linalg.norm(vector)
    return vector / norma if norma else vector


PLANTILLAS = {nombre: plantilla(midis)
              for nombre, midis in ACORDES_ABIERTOS.items()}


def similitud(croma_a, croma_b):
    """Coseno entre dos cromas ya normalizados."""
    return float(np.dot(croma_a, croma_b))


@lru_cache(maxsize=None)
def _plantilla_de(midis):
    """plantilla() con memoria: cada acorde de la pista se juzga muchas veces."""
    return plantilla(midis)


def nombrar(energias, acordes=ACORDES_ABIERTOS):
    """Acorde de `acordes` al que mas se parece lo que sono, y cuanto.

    `acordes` es {nombre: midis}: por defecto los abiertos basicos, y en el
    juego los de la pista que se esta tocando.
    """
    medido = croma(energias)
    if not medido.any():
        return None, 0.0
    plantillas = {nombre: _plantilla_de(tuple(midis))
                  for nombre, midis in acordes.items()}
    nombre = max(plantillas, key=lambda n: similitud(medido, plantillas[n]))
    return nombre, similitud(medido, plantillas[nombre])


def notas_presentes(energias, midis, percentil=PERCENTIL_PISO,
                    factor=FACTOR_PISO):
    """Para cada nota pedida, si suena por encima del ruido del espectro.

    El piso sale del percentil bajo de las energias medidas y no de un valor
    absoluto, asi que se adapta solo al nivel de entrada del microfono.
    """
    # energias puede venir en None: un ataque que se cerro antes de llenar la
    # ventana armonica no tiene con que juzgar un acorde, y decir que no suena
    # nada es la respuesta honesta.
    if energias is None:
        return tuple(False for _ in midis)
    energias = np.asarray(energias)
    if len(energias) != NOTAS or not energias.any():
        return tuple(False for _ in midis)
    piso = float(np.percentile(energias, percentil)) * factor
    presentes = []
    for midi in midis:
        indice = indice_de_midi(midi)
        # bool() y no el np.bool_ que sale de la comparacion: el resultado
        # viaja hasta el render y se compara con True y False a secas.
        presentes.append(bool(indice is not None and energias[indice] > piso))
    return tuple(presentes)


def _en_db(energias):
    """Energia por semitono en dB respecto de la mas fuerte.

    NaN donde no hubo medida: a las frecuencias mas graves algun semitono no
    tiene ningun punto de la FFT adentro y siempre da cero.
    """
    magnitudes = np.asarray(energias, dtype=float)
    db = np.full(len(magnitudes), np.nan)
    medidas = magnitudes > 0
    if medidas.any():
        db[medidas] = 20 * np.log10(magnitudes[medidas] / magnitudes.max())
    return db


def _nivel_db(db, midis):
    """Nivel medio de esas notas, o None si ninguna tiene medida."""
    valores = [db[indice] for indice in map(indice_de_midi, midis)
               if indice is not None and not np.isnan(db[indice])]
    return float(np.mean(valores)) if valores else None


def _es_eco(db, midi, propias):
    """Si lo que suena en `midi` lo pueden producir solas las notas pedidas.

    Pasa con su tercer armonico (el si2 de un G suena tambien en fa#4, que es
    lo que distingue a Gmaj7) y con la energia que derrama una vecina de un
    semitono, que en los graves la FFT no llega a separar.
    """
    if midi - TERCER_ARMONICO in propias:
        return True
    nivel = _nivel_db(db, (midi,))
    vecinas = _nivel_db(db, [m for m in propias if abs(m - midi) == 1])
    return (nivel is not None and vecinas is not None
            and nivel < vecinas - MARGEN_VECINA_DB)


def _ventaja(db, propias, otras):
    """Cuanto mas suena `otras` que `propias`, y si con eso gana.

    Se miran solo las notas que los distinguen: de Em contra G, los mi de Em
    contra el re de G. Si uno contiene al otro (A y Amaj7) no hay con que
    comparar de un lado, y lo que decide es si las notas de mas suenan por
    encima de lo tipico del espectro, sin contar las que producen solas las
    pedidas (ver _es_eco).
    """
    clases_propias = {midi % 12 for midi in propias}
    clases_otras = {midi % 12 for midi in otras}
    solo_propias = _nivel_db(
        db, [m for m in propias if m % 12 not in clases_otras])
    de_mas = [m for m in otras if m % 12 not in clases_propias]
    if de_mas and all(m - TERCER_ARMONICO in propias for m in de_mas):
        # G7 contra Gmaj7: el unico rastro del otro es un armonico del pedido.
        return 0.0, False
    if clases_propias < clases_otras:
        de_mas = [m for m in de_mas if not _es_eco(db, m, propias)]
        if not de_mas:
            return 0.0, False
    solo_otras = _nivel_db(db, de_mas)
    tipico = float(np.nanmedian(db))
    if solo_propias is not None and solo_otras is not None:
        ventaja = solo_otras - solo_propias
        return ventaja, ventaja >= -MARGEN_PAR_DB
    if solo_otras is not None:
        # El otro contiene al pedido y le suma notas.
        ventaja = solo_otras - tipico
        return ventaja, ventaja >= MARGEN_EXTRA_DB
    if solo_propias is not None:
        # El pedido contiene al otro: sus notas de mas tienen que sonar.
        ventaja = tipico - solo_propias
        return ventaja, ventaja >= -MARGEN_EXTRA_DB
    return 0.0, False


def _rival(energias, midis, nombre, acordes):
    """El acorde de `acordes` que explica lo que sono tanto o mejor que el
    pedido, o None. Si hay varios, el que mas le saca."""
    db = _en_db(energias)
    propias = {midi % 12 for midi in midis}
    mejor, mejor_ventaja = None, None
    for otro, notas in acordes.items():
        # El mismo nombre o las mismas notas con otro nombre (A# y Bb) no
        # compiten: son el acorde pedido.
        if otro == nombre or {midi % 12 for midi in notas} == propias:
            continue
        ventaja, gana = _ventaja(db, midis, notas)
        if gana and (mejor_ventaja is None or ventaja > mejor_ventaja):
            mejor, mejor_ventaja = otro, ventaja
    return mejor


def reconocer(energias, midis, fraccion_minima=FRACCION_MINIMA, nombre=None,
              acordes=ACORDES_ABIERTOS):
    """Decide si lo que sono es el acorde pedido.

    Se exige las dos cosas: que suene la mayoria de las notas pedidas y que
    ningun otro acorde de `acordes` explique lo que sono tanto o mejor (ver
    _rival). La primera sola acepta un La mayor cuando se pedia La menor,
    porque difieren en una sola nota y todas las demas estan; la segunda
    sola acepta una cuerda suelta o ruido, que no se parecen mas a ningun
    otro acorde.

    `acordes` es {nombre: midis}. En el juego son los de la pista, con el
    pedido incluido; sin `nombre` solo se mira la presencia.

    nombre_oido es el acorde que le gano al pedido, si lo hubo: es la razon
    del rechazo. Si no, el que nombra el croma.
    """
    presentes = notas_presentes(energias, midis)
    faltantes = tuple(midi for midi, suena in zip(midis, presentes)
                      if not suena)
    fraccion = sum(presentes) / len(presentes) if presentes else 0.0
    oido, _ = nombrar(energias, acordes)

    acertado = fraccion >= fraccion_minima
    if acertado and nombre is not None:
        rival = _rival(energias, midis, nombre, acordes)
        if rival is not None:
            acertado, oido = False, rival
    return Reconocimiento(acertado=acertado, fraccion=fraccion,
                          faltantes=faltantes, nombre_oido=oido)
