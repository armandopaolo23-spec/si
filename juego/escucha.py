"""Lo que el juego esta escuchando: el modelo de la pantalla de calibracion.

Sirve para ver, antes de tocar una pista, si el microfono oye bien la
guitarra: el nivel contra la puerta de ruido, la nota que suena como en un
afinador, la ultima lectura de cada cuerda al aire y a que acorde se parecio
el ultimo rasgueo. Tambien mide el ruido de la sala y sugiere una puerta,
igual que `detector_notas.py --calibrar`, y encuentra las resonancias de la
caja en unos rasgueos con las cuerdas apagadas.

Es logica pura: recibe los marcos y los ataques del analizador. La
aplicacion le pasa un marco por cuadro y no todos los que salen entre
cuadro y cuadro, que para mostrar y para sacar una mediana alcanza.
"""

import math
from dataclasses import dataclass

from audio.analizador import CONF_MINIMA
from audio.calibracion import (GOLPES_PARA_RESONANCIAS,
                               encontrar_resonancias, estadisticas,
                               sugerir_puerta)
from audio.notas import CUERDAS_ESTANDAR, hz_a_nota, nombre_midi
from juego.geometria import asignacion_de_acorde
from nucleo.acordes import nombrar, notas_presentes

# Escala del medidor de nivel, logaritmica: el ruido de una sala tranquila
# anda por 0.001 y un rasgueo fuerte cerca del microfono por 0.1.
NIVEL_MINIMO = 0.0003
NIVEL_MAXIMO = 0.3

# Medicion del ruido de sala: primero silencio, despues la guitarra. Al
# empezar cada etapa se tira un poco: el clic de la tecla y la mano que va
# a la guitarra no son ni ruido de sala ni guitarra.
SILENCIO = "silencio"
GUITARRA = "guitarra"
# Aparte: rasguear con las cuerdas apagadas, para las resonancias.
APAGADAS = "apagadas"
PREPARACION_S = 1.0
DURACION_S = {SILENCIO: 3.0, GUITARRA: 5.0, APAGADAS: 8.0}


@dataclass(frozen=True)
class Afinador:
    """La nota que suena ahora, como la muestra un afinador."""

    nombre: str
    cents: float
    f0: float
    cuerda: int          # la cuerda al aire que es, o None si no es ninguna


@dataclass(frozen=True)
class Lectura:
    """Lo ultimo que se oyo de una cuerda al aire."""

    cuerda: int          # 6 es la mas grave
    nombre: str
    cents: float         # None si todavia no sono
    sonando: bool


@dataclass(frozen=True)
class GolpeOido:
    """El ultimo ataque: una nota clara o un rasgueo."""

    nota: str            # nombre de la nota, o None si fue un rasgueo
    acorde: str          # acorde al que se parecio el rasgueo
    similitud: float
    faltan: tuple        # las que no se oyeron, "6a (E2)", de grave a aguda
    total: int           # notas que tiene ese acorde


@dataclass(frozen=True)
class Medicion:
    etapa: str           # SILENCIO, GUITARRA o APAGADAS
    restante: float      # segundos de medicion que le quedan a la etapa
    preparando: bool     # todavia no empezo a medir


def posicion_nivel(nivel):
    """Donde cae un nivel en el medidor, de 0 a 1, en escala logaritmica."""
    if nivel <= NIVEL_MINIMO:
        return 0.0
    rango = math.log(NIVEL_MAXIMO / NIVEL_MINIMO)
    return min(math.log(nivel / NIVEL_MINIMO) / rango, 1.0)


def cuerda_al_aire(midi):
    """Numero de la cuerda al aire que da esa nota, o None."""
    if midi in CUERDAS_ESTANDAR:
        return 6 - CUERDAS_ESTANDAR.index(midi)
    return None


class Escucha:
    def __init__(self, acordes):
        self.acordes = acordes
        self.reiniciar()

    def reiniciar(self):
        self.nivel = 0.0
        self.silencio = True
        self.afinador = None
        self.golpe = None
        self.puerta = None           # la Puerta sugerida por la medicion
        # Las resonancias que encontro la ultima medicion con las cuerdas
        # apagadas, y con cuantos golpes. resonancias queda en None si no
        # se midio o si no hubo golpes suficientes para decir nada:
        # entonces no hay nada que aplicar.
        self.resonancias = None
        self.golpes_apagados = None
        self._picos = []
        self._cents = {}             # midi de la cuerda -> ultimos cents
        self._t = None
        self._etapa = None
        self._etapa_desde = None
        self._niveles = {}

    def oir(self, marco, ataques=(), umbral_ruido=0.0):
        for ataque in ataques:
            self._oir_golpe(ataque)
            if self._etapa == APAGADAS and self._midiendo(ataque.t) and ataque.picos:
                self._picos.append(ataque.picos)
        # Sin audio nuevo la aplicacion vuelve a pasar el mismo marco.
        if marco is None or (self._t is not None and marco.t <= self._t):
            return
        self._t = marco.t
        self.nivel = marco.nivel
        self.silencio = marco.nivel < umbral_ruido
        self.afinador = None
        # Bajo la puerta el analizador no mide altura: f0 viene en 0.
        if marco.f0 > 0 and marco.confianza >= CONF_MINIMA:
            nota = hz_a_nota(marco.f0)
            cuerda = cuerda_al_aire(nota.midi)
            self.afinador = Afinador(nota.nombre, nota.cents, marco.f0, cuerda)
            if cuerda is not None:
                self._cents[nota.midi] = nota.cents
        self._medir(marco)

    @property
    def cuerdas(self):
        """Las seis cuerdas al aire, de la 6a a la 1a."""
        sonando = self.afinador.cuerda if self.afinador else None
        return tuple(
            Lectura(cuerda=6 - indice, nombre=nombre_midi(midi),
                    cents=self._cents.get(midi),
                    sonando=sonando == 6 - indice)
            for indice, midi in enumerate(CUERDAS_ESTANDAR))

    # ------------------------------------------------------------- medicion

    def medir(self):
        """Empieza a medir el ruido de sala; la guitarra va despues."""
        self.puerta = None
        self._niveles = {SILENCIO: [], GUITARRA: []}
        self._etapa = SILENCIO
        self._etapa_desde = None     # la fija el proximo marco

    def medir_resonancias(self):
        """Empieza a juntar rasgueos con las cuerdas apagadas."""
        self.resonancias = None
        self.golpes_apagados = None
        self._picos = []
        self._etapa = APAGADAS
        self._etapa_desde = None

    def _midiendo(self, t):
        """Si un instante cae dentro de la etapa, pasada la preparacion."""
        return (self._etapa_desde is not None
                and t >= self._etapa_desde + PREPARACION_S)

    @property
    def medicion(self):
        """Por donde va la medicion, o None si no se esta midiendo."""
        if self._etapa is None:
            return None
        transcurrido = (0.0 if self._etapa_desde is None
                        else self._t - self._etapa_desde)
        duracion = DURACION_S[self._etapa]
        return Medicion(
            etapa=self._etapa,
            restante=min(duracion, PREPARACION_S + duracion - transcurrido),
            preparando=transcurrido < PREPARACION_S)

    def _medir(self, marco):
        if self._etapa is None:
            return
        if self._etapa_desde is None:
            self._etapa_desde = marco.t
        transcurrido = marco.t - self._etapa_desde
        if transcurrido < PREPARACION_S:
            return
        if transcurrido < PREPARACION_S + DURACION_S[self._etapa]:
            # El nivel se mide antes de la puerta, asi que la puerta que se
            # esta usando no cambia lo que se mide. Con las cuerdas apagadas
            # no se mide el nivel: lo que se junta son los golpes, en oir().
            if self._etapa in self._niveles:
                self._niveles[self._etapa].append(marco.nivel)
            return
        if self._etapa == SILENCIO:
            self._etapa, self._etapa_desde = GUITARRA, marco.t
            return
        if self._etapa == APAGADAS:
            self._etapa = None
            self.golpes_apagados = len(self._picos)
            if self.golpes_apagados >= GOLPES_PARA_RESONANCIAS:
                self.resonancias = encontrar_resonancias(self._picos)
            return
        self._etapa = None
        self.puerta = sugerir_puerta(estadisticas(self._niveles[SILENCIO]),
                                     estadisticas(self._niveles[GUITARRA]))

    # --------------------------------------------------------------- golpes

    def _oir_golpe(self, ataque):
        if ataque.f0:
            self.golpe = GolpeOido(nota=hz_a_nota(ataque.f0).nombre,
                                   acorde=None, similitud=0.0, faltan=(),
                                   total=0)
            return
        # Un rasgueo sin ventana armonica completa no dice nada del acorde.
        if ataque.energias is None:
            return
        nombre, similitud = nombrar(ataque.energias, self.acordes)
        if nombre is None:
            return
        midis = tuple(sorted(self.acordes[nombre]))
        presentes = notas_presentes(ataque.energias, midis)
        cuerdas = asignacion_de_acorde(midis, CUERDAS_ESTANDAR)
        self.golpe = GolpeOido(
            nota=None, acorde=nombre, similitud=similitud,
            faltan=tuple(_cuerda_y_nota(midi, cuerdas) for midi, suena
                         in zip(midis, presentes) if not suena),
            total=len(midis))


def _cuerda_y_nota(midi, cuerdas):
    """"6a (E2)", o solo la nota si el acorde no tiene digitacion."""
    if midi in cuerdas:
        return f"{cuerdas[midi][0]}a ({nombre_midi(midi)})"
    return nombre_midi(midi)
