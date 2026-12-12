"""Canalizacion de analisis: de bloques de muestras a ataques con nota.

Este modulo es puro: recibe arrays de numpy y devuelve objetos. No importa
sounddevice ni pygame, asi que las pruebas lo alimentan con señales
sintetizadas en el propio test y no hace falta microfono ni ventana.

La decision de diseño que no es obvia: onset y pitch viven en escalas de
tiempo distintas
------------------------------------------------------------------------
Un ataque se puede ubicar en el tiempo con una ventana corta (~23 ms), pero
para saber *que* nota es hace falta una ventana larga (~46 ms) y ademas que
esa ventana ya este llena con la nota nueva, no con la anterior. Si se usara
la misma ventana para las dos cosas habria que elegir entre un timestamp
impreciso o un pitch inestable.

La solucion es separarlas: cuando el flujo espectral marca un ataque se
anota el instante y se deja el evento "pendiente"; el pitch se mide unos
saltos despues, cuando la ventana de analisis ya solo contiene la nota nueva,
y el ataque se emite con el timestamp temprano y el pitch tardio. El retraso
entre el golpe real y la emision es de unos 70 ms, pero el timestamp que
recibe el juego no arrastra ese retraso, que es lo que importa para calificar
el ritmo.
"""

from dataclasses import dataclass, field

import numpy as np

from audio.croma import MARCO_ACORDE, MedidorArmonico
from audio.notas import Nota, hz_a_nota
from audio.onset import DetectorOnset
from audio.yin import FMAX, FMIN, yin

SR = 44100
MARCO = 2048            # ventana de analisis para YIN (~46 ms)
SALTO = 512             # avance entre ventanas (~11.6 ms)
UMBRAL_RUIDO = 0.003    # puerta de ruido sobre el RMS de la ventana
# Medido con el microfono integrado: la basura (notas imposibles, desviaciones
# de 40-50 cents) venia con confianza 0.53-0.61, mientras que el E2 legitimo
# -la cuerda que peor capta el micro- llega a 0.70 como minimo. 0.65 separa
# las dos poblaciones; subirlo mas empieza a costar cuerdas graves buenas.
CONF_MINIMA = 0.65      # confianza YIN por debajo de la cual se ignora la lectura
SALTOS_ESPERA = 3       # saltos a esperar tras el ataque antes de medir pitch
SALTOS_PITCH = 3        # lecturas de pitch a promediar (mediana)
SALTOS_VIDA = 9         # si en tantos saltos no hubo pitch valido, se descarta
# Saltos que hay que esperar para medir el acorde. La ventana armonica son
# 8192 muestras y tiene que arrancar en el ataque, asi que el ataque se emite
# recien cuando ya sonaron. Retrasa el aviso unos 70 ms respecto de tener solo
# el pitch, y es el precio de poder distinguir dos acordes vecinos.
SALTOS_ACORDE = MARCO_ACORDE // SALTO
# Con 0.08 s aparecian dobles disparos reales de la misma pulsacion separados
# 0.081 y 0.093 s. El techo lo pone la velocidad de ejecucion que hay que
# admitir: semicorcheas a 120 bpm son 0.125 s, y como el analisis avanza en
# saltos de 11.6 ms ese hueco se puede medir como 0.116 s, asi que 0.12 ya
# se come pulsaciones legitimas (lo detecta
# test_repique_de_la_misma_cuerda[0.125]).
REFRACTARIO_S = 0.11    # minimo entre dos ataques emitidos
# Corrimiento del timestamp del ataque: el flujo espectral cruza el umbral
# algo despues del golpe real porque la ventana de Hann atenua justo las
# muestras recien llegadas. Medido con pulsaciones sintetizadas (ver
# tests/test_analizador.py), el sesgo es de poco mas de un salto.
RETARDO_ONSET_S = 0.014
# YIN no mira lo que suena por debajo de esta frecuencia. Con la guitarra
# real, cada pulsacion de la primera cuerda (E4, 330 Hz) arranca con ~150 ms
# en los que domina la resonancia del aire de la caja, a ~110.8 Hz: la mezcla
# repite cada 1/110 s y YIN la leia como A2. Con una resonancia asi, B3 se lee
# B2 y G3 se lee G2. Las cuerdas graves no pierden nada: YIN mide la
# periodicidad de sus armonicos aunque falte el fundamental (ver audio/yin.py).
CORTE_GRAVES_HZ = 200.0


@dataclass(frozen=True)
class Ataque:
    """Un golpe detectado.

    `nota` y `f0` quedan en None cuando YIN no encontro un pitch claro, que es
    lo normal en un rasgueo: un acorde no es periodico. En ese caso lo que
    describe el golpe es `energias`, y quien lo interprete son las plantillas
    de nucleo/acordes.py.
    """

    t: float            # segundos desde el inicio del stream, instante del golpe
    nivel: float        # RMS de la ventana en el momento del ataque
    flujo: float        # flujo espectral que disparo el ataque
    umbral: float       # umbral que ese flujo tuvo que superar
    nota: Nota = None
    f0: float = None
    confianza: float = 0.0
    energias: object = None   # energia por semitono, o None si no alcanzo


@dataclass(frozen=True)
class MarcoAnalizado:
    """Estado de una sola ventana. Lo consume el modo afinador de la CLI."""

    t: float
    nivel: float
    f0: float
    confianza: float
    flujo: float
    umbral: float


@dataclass
class _Pendiente:
    """Ataque detectado al que todavia le falta decidir la nota."""

    t: float
    nivel: float
    flujo: float
    umbral: float
    espera: int
    vida: int = 0
    lecturas: list = field(default_factory=list)


class Analizador:
    """Alimentar con procesar(bloque); devuelve la lista de ataques nuevos.

    onset es el DetectorOnset a usar; sin el, uno con los valores de
    audio/onset.py. El diagnostico de rasgueo lo cambia para comparar ajustes.
    """

    def __init__(self, sr=SR, marco=MARCO, salto=SALTO,
                 umbral_ruido=UMBRAL_RUIDO, conf_minima=CONF_MINIMA,
                 saltos_espera=SALTOS_ESPERA, saltos_pitch=SALTOS_PITCH,
                 saltos_vida=SALTOS_VIDA, saltos_acorde=SALTOS_ACORDE,
                 refractario_s=REFRACTARIO_S, onset=None,
                 retardo_onset_s=RETARDO_ONSET_S, fmin=FMIN, fmax=FMAX):
        self.sr = sr
        self.marco = marco
        self.salto = salto
        self.umbral_ruido = umbral_ruido
        self.conf_minima = conf_minima
        self.saltos_espera = saltos_espera
        self.saltos_pitch = saltos_pitch
        self.saltos_vida = saltos_vida
        self.saltos_acorde = saltos_acorde
        self.refractario_s = refractario_s
        self.retardo_onset_s = retardo_onset_s
        self.fmin = fmin
        self.fmax = fmax

        self._onset = onset or DetectorOnset(sr)
        frecuencias = np.fft.rfftfreq(2 * marco, 1.0 / sr)
        rampa = np.clip((frecuencias - 0.75 * CORTE_GRAVES_HZ)
                        / (0.5 * CORTE_GRAVES_HZ), 0.0, 1.0)
        self._ganancia_sin_graves = 0.5 - 0.5 * np.cos(np.pi * rampa)
        self._medidor = MedidorArmonico(sr)
        self._buffer = np.zeros(marco, dtype=np.float64)
        # Buffer aparte y mas largo para el analisis armonico del acorde.
        self._buffer_acorde = np.zeros(self._medidor.marco, dtype=np.float64)
        self._cola = np.zeros(0, dtype=np.float64)
        self._muestras = 0
        self._pendiente = None
        self._t_ultimo_disparo = -1e9

        # Diagnostico, se muestra al salir de la CLI.
        self.ultimo_marco = None
        self.pico_nivel = 0.0
        self.descartados = 0

    # ------------------------------------------------------------------ API

    def procesar(self, bloque):
        """Consume un bloque de muestras mono y devuelve los ataques nuevos.

        El bloque puede tener cualquier longitud: se acumula y se analiza en
        saltos de tamaño fijo, de modo que el reloj del analizador es el conteo
        de muestras y no el reloj de pared. Asi un tiron del hilo de render no
        desplaza los timestamps.
        """
        ataques = []
        self._cola = np.concatenate((self._cola, np.asarray(bloque, dtype=np.float64)))
        while len(self._cola) >= self.salto:
            salto, self._cola = self._cola[: self.salto], self._cola[self.salto:]
            self._buffer = np.roll(self._buffer, -self.salto)
            self._buffer[-self.salto:] = salto
            self._buffer_acorde = np.roll(self._buffer_acorde, -self.salto)
            self._buffer_acorde[-self.salto:] = salto
            self._muestras += self.salto
            ataques.extend(self._analizar_ventana())
        return ataques

    @property
    def t_actual(self):
        """Segundos de audio consumidos."""
        return self._muestras / self.sr

    # -------------------------------------------------------------- interno

    def _analizar_ventana(self):
        ataques = []
        t_fin = self._muestras / self.sr
        nivel = float(np.sqrt(np.mean(self._buffer ** 2)))
        self.pico_nivel = max(self.pico_nivel, nivel)

        if nivel < self.umbral_ruido:
            # En silencio no se gasta CPU en YIN ni en la FFT del onset, pero
            # si queda un ataque pendiente hay que cerrarlo con lo que haya.
            ataques.extend(self._cerrar_pendiente())
            self.ultimo_marco = MarcoAnalizado(t_fin, nivel, 0.0, 0.0, 0.0, 0.0)
            return ataques

        flujo, supera_umbral, umbral = self._onset.procesar(self._buffer)
        # Un mismo golpe supera el umbral en dos o tres ventanas seguidas; el
        # refractario deja pasar solo la primera, que es la que tiene el
        # timestamp correcto.
        hubo_onset = (supera_umbral
                      and t_fin - self._t_ultimo_disparo >= self.refractario_s)
        f0, confianza = yin(self._sin_graves(self._buffer), self.sr,
                            self.fmin, self.fmax)
        valida = f0 is not None and confianza >= self.conf_minima
        self.ultimo_marco = MarcoAnalizado(t_fin, nivel, f0 or 0.0, confianza,
                                           flujo, umbral)

        if hubo_onset:
            # Un ataque nuevo cancela la espera del anterior: se emite ya con
            # las lecturas que alcanzo a juntar.
            ataques.extend(self._cerrar_pendiente())
            self._t_ultimo_disparo = t_fin
            self._pendiente = _Pendiente(
                t=max(0.0, t_fin - self.retardo_onset_s),
                nivel=nivel,
                flujo=flujo,
                umbral=umbral,
                espera=self.saltos_espera,
            )
        elif self._pendiente is not None:
            pendiente = self._pendiente
            pendiente.vida += 1
            if pendiente.espera > 0:
                pendiente.espera -= 1
            if pendiente.espera == 0 and valida:
                pendiente.lecturas.append((f0, confianza))
            # Se espera siempre a que la ventana armonica este llena: hasta
            # entonces no se puede saber si fue una nota o un rasgueo.
            if pendiente.vida >= self.saltos_acorde:
                ataques.extend(self._cerrar_pendiente())

        return ataques

    def _sin_graves(self, marco):
        """El marco sin lo que suena por debajo de CORTE_GRAVES_HZ.

        Se filtra en frecuencia, con el marco completado con ceros para que
        el final no se mezcle con el principio, y con una rampa de coseno
        entre 0.75 y 1.25 veces el corte para no dejar ecos en el tiempo.
        """
        largo = 2 * len(marco)
        espectro = np.fft.rfft(marco - marco.mean(), largo)
        return np.fft.irfft(espectro * self._ganancia_sin_graves,
                            largo)[:len(marco)]

    def _cerrar_pendiente(self):
        """Emite el ataque pendiente con lo que haya podido medir.

        Un golpe sirve si dio pitch -una nota suelta- o si alcanzo a llenar
        la ventana armonica -un rasgueo-. Solo se descarta cuando no dio
        ninguna de las dos cosas.
        """
        pendiente, self._pendiente = self._pendiente, None
        if pendiente is None:
            return []

        energias = None
        if pendiente.vida >= self.saltos_acorde:
            energias = self._medidor.energia_por_nota(self._buffer_acorde)

        f0 = confianza = nota = None
        if pendiente.lecturas:
            # Mediana y no promedio: un solo salto de octava en las lecturas
            # no mueve la mediana, pero si arruinaria el promedio.
            f0 = float(np.median([f for f, _ in pendiente.lecturas]))
            confianza = float(np.median([c for _, c in pendiente.lecturas]))
            nota = hz_a_nota(f0)

        if f0 is None and energias is None:
            self.descartados += 1
            # Lo que no se pudo medir no era un golpe, y no tiene por que
            # tapar al que venga detras: el corte seco de una nota dispara
            # un ataque falso que la puerta cierra enseguida, y sin esto el
            # refractario se comia la nota siguiente.
            self._t_ultimo_disparo = -1e9
            return []
        return [Ataque(t=pendiente.t, nivel=pendiente.nivel,
                       flujo=pendiente.flujo, umbral=pendiente.umbral,
                       nota=nota, f0=f0, confianza=confianza or 0.0,
                       energias=energias)]
