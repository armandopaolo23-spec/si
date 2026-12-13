"""Medida armonica del espectro: cuanta energia hay en cada semitono.

Es la entrada del detector de acordes. YIN no sirve para rasgueos porque mide
periodicidad y un acorde no es periodico: con una rasgueada sintetizada su
confianza se queda en 0.54-0.67, por debajo del minimo, y el ataque se
descarta. Hace falta mirar el espectro.

Lo que se mide aqui es la energia de cada nota de la guitarra, y de ese
vector salen despues las dos lecturas que hace nucleo/acordes.py -que notas
suenan y a que acorde se parece el conjunto- sin repetir el analisis
espectral.

Por que por picos
-----------------
A cada semitono le toca el pico del espectro que cae en el, con su
frecuencia afinada por interpolacion, y no el maximo de su banda. Con el
maximo de la banda, una nota fuerte se derramaba en la banda de al lado: en
la guitarra real, el La3 de un Am le daba al Sol#3 la mitad de su energia y
el Am pasaba por E, y el Do3 y el Do4 de un C se la daban a Si2 y Si3 y el C
pasaba por Em. Un semitono sin pico se queda con el minimo de su banda, que
es lo que hay de fondo ahi. Con rasgueos sinteticos de las 61 canciones de
canciones.json acepta el 96.9% de los acordes correctos (antes 94.5%) con
la misma tasa de equivocados.

Resonancias
-----------
La caja de una guitarra resuena en unas pocas frecuencias fijas, y un
rasgueo las excita aunque no sean notas del acorde. En la guitarra medida
caen en 115.5 y 216 Hz, pegadas a La2 y La3. Los picos que caen a menos de
MARGEN_RESONANCIA_CENTS de una resonancia conocida no cuentan como nota; el
semitono se queda con el minimo de su banda. Con esta ventana eso ayuda
poco: el lobulo de la resonancia cubre la banda vecina entera, y con los 76
rasgueos de la guitarra real paso de 42 a 44 aceptados y C dejo de pasar
por Am (2 a 0), que esta dentro de lo que cambia de un golpe a otro.
Restar la resonancia entera si la saca, pero se lleva el La2 y el La3
reales de un Am (de 16 a 2 aceptados): a 31 cents de distancia no se
separan en 186 ms. Las resonancias se miden en la pantalla de calibracion
(ver audio/calibracion.py).
"""

import math

import numpy as np

from audio.notas import hz_a_midi, midi_a_hz
from audio.yin import FMAX, FMIN

MARCO_ACORDE = 8192           # 186 ms a 44100 Hz
ANCHO_BANDA = 0.5             # semitonos a cada lado de la nota
MARGEN_RESONANCIA_CENTS = 50.0

# Mismo rango que acepta el validador de pistas, por el mismo motivo: se
# deriva de los limites del detector para que no puedan desincronizarse.
MIDI_MINIMO = math.ceil(hz_a_midi(FMIN))
MIDI_MAXIMO = math.floor(hz_a_midi(FMAX))
NOTAS = MIDI_MAXIMO - MIDI_MINIMO + 1


class MedidorArmonico:
    """Calcula la energia por semitono. Precalcula las bandas una sola vez.

    `resonancias` son las frecuencias de la caja, en Hz, que no cuentan como
    nota (ver arriba). Se puede cambiar en cualquier momento.
    """

    def __init__(self, sr, marco=MARCO_ACORDE, ancho_banda=ANCHO_BANDA,
                 resonancias=(), margen_cents=MARGEN_RESONANCIA_CENTS):
        self.sr = sr
        self.marco = marco
        self.resonancias = tuple(resonancias)
        self.margen_cents = margen_cents
        self._ventana = np.hanning(marco)
        frecuencias = np.fft.rfftfreq(marco, 1.0 / sr)
        self._bandas = []
        for midi in range(MIDI_MINIMO, MIDI_MAXIMO + 1):
            centro = midi_a_hz(midi)
            dentro = np.where(
                (frecuencias >= centro * 2.0 ** (-ancho_banda / 12.0))
                & (frecuencias <= centro * 2.0 ** (ancho_banda / 12.0)))[0]
            self._bandas.append(dentro)

    def picos(self, muestras):
        """Los picos del espectro de las ultimas `marco` muestras, en el rango
        de las notas: tuplas (hz, magnitud), de grave a agudo.

        La frecuencia y la magnitud se afinan con una parabola sobre el
        logaritmo de los tres puntos de la FFT alrededor del maximo: con
        5.4 Hz entre punto y punto, sin eso no se distinguiria una
        resonancia de 115.5 Hz de un La2 de 110.
        """
        if len(muestras) < self.marco:
            return ()
        marco = np.asarray(muestras[-self.marco:], dtype=np.float64)
        magnitud = np.abs(np.fft.rfft(marco * self._ventana))
        return _picos_de(magnitud, self.sr / self.marco)

    def energia_por_nota(self, muestras):
        """Vector de NOTAS valores: energia en cada semitono, de MIDI_MINIMO
        a MIDI_MAXIMO. Espera al menos `marco` muestras y usa las ultimas."""
        return self.medir(muestras)[0]

    def medir(self, muestras):
        """(energia por semitono, picos) de una sola FFT."""
        if len(muestras) < self.marco:
            return np.zeros(NOTAS), ()
        marco = np.asarray(muestras[-self.marco:], dtype=np.float64)
        magnitud = np.abs(np.fft.rfft(marco * self._ventana))
        picos = _picos_de(magnitud, self.sr / self.marco)
        energias = np.zeros(NOTAS)
        for hz, valor in picos:
            if self._es_resonancia(hz):
                continue
            indice = indice_de_midi(int(round(hz_a_midi(hz))))
            if indice is not None:
                energias[indice] = max(energias[indice], valor)
        for indice, banda in enumerate(self._bandas):
            if energias[indice] == 0.0 and len(banda):
                energias[indice] = magnitud[banda].min()
        return energias, picos

    def _es_resonancia(self, hz):
        return any(abs(1200.0 * math.log2(hz / resonancia)) < self.margen_cents
                   for resonancia in self.resonancias)


def _picos_de(magnitud, resolucion):
    """Maximos locales de la magnitud dentro del rango de las notas."""
    desde = max(1, int(midi_a_hz(MIDI_MINIMO - ANCHO_BANDA) / resolucion))
    hasta = min(len(magnitud) - 2,
                int(midi_a_hz(MIDI_MAXIMO + ANCHO_BANDA) / resolucion) + 1)
    centro = magnitud[desde:hasta + 1]
    izquierda = magnitud[desde - 1:hasta]
    derecha = magnitud[desde + 1:hasta + 2]
    picos = []
    for k in np.nonzero((centro > izquierda) & (centro >= derecha))[0] + desde:
        a, b, c = np.log(magnitud[k - 1:k + 2] + 1e-12)
        curvatura = a - 2.0 * b + c
        corrimiento = 0.5 * (a - c) / curvatura if curvatura else 0.0
        hz = (k + corrimiento) * resolucion
        picos.append((float(hz), float(np.exp(b - 0.25 * (a - c) * corrimiento))))
    return tuple(picos)


def indice_de_midi(midi):
    """Posicion de una nota en el vector de energias, o None si esta fuera."""
    if not MIDI_MINIMO <= midi <= MIDI_MAXIMO:
        return None
    return midi - MIDI_MINIMO
