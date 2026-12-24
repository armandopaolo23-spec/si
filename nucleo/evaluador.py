"""Evaluador: decide si una deteccion acierta un evento de la pista.

Es logica pura sobre numeros: no importa sounddevice ni pygame, y las
pruebas lo alimentan con detecciones inventadas.

Dos ventanas de tolerancia
--------------------------
Temporal: cuanto antes o despues del `t` esperado vale el golpe.
Afinacion: cuantos cents de desviacion se perdonan.

La desviacion se mide en cents contra la frecuencia exacta que se esperaba,
no comparando nombres de nota. Asi el limite se comporta bien en los bordes:
una nota 55 cents alta de E2 se detecta como F2 con -45 cents, y comparando
nombres parece estar a 45 cents de F2, cuando en realidad esta a 55 de lo
que se pedia. Lo que importa es la distancia a lo pedido.

Por que hay que esperar antes de dar una nota por perdida
--------------------------------------------------------
El motor de audio emite cada ataque bastante despues del golpe fisico: el
timestamp es temprano y correcto, pero el evento tarda en llegar porque el
pitch se mide unas ventanas mas tarde (ver audio/analizador.py). Si el
evaluador cerrara la ventana de un evento en el instante en que el reloj la
pasa, una deteccion legitima que todavia esta en camino llegaria tarde y la
nota contaria como fallo sin que nadie se equivocara.

Por eso la ventana se cierra recien cuando ya no puede llegar una deteccion
con timestamp dentro de ella. El margen se calcula desde las constantes del
analizador para que no puedan quedar desincronizados. La asimetria es
deliberada: cerrar tarde solo retrasa el aviso de fallo, cerrar temprano
inventa fallos, y eso ultimo es mucho peor.

Golpes de rasgueo
-----------------
En una pista con rasgueo cada acorde se juzga en su primer golpe hacia
abajo, por lo que suena. Los demas golpes se juzgan solo por el tiempo, y de forma suave:
uno perdido figura en el resumen, pero no es un fallo ni corta la racha. En
un rasgueo seguido el detector no alcanza a medir cada golpe tan bien como
un ataque aislado, y castigar eso como un acorde perdido seria injusto.
"""

import bisect
from dataclasses import dataclass, replace

from audio.analizador import (RETARDO_ONSET_S, SALTO, SALTOS_ACORDE,
                              SALTOS_VIDA, SR)
from audio.notas import cents_entre, midi_a_hz
from nucleo.acordes import ACORDES_ABIERTOS, reconocer

ACIERTO = "acierto"
FALLO = "fallo"
EXTRA = "extra"
# Solo en el modo espera: lo que suena con la pista detenida y no es lo
# pedido. No es una nota de mas: quien toca esta buscando el acorde, y
# seguir rasgueando a ritmo mientras tanto es lo natural (ver
# EvaluadorEspera). Lleva el mismo motivo que un EXTRA para poder avisar.
INTENTO = "intento"
# Lo que le pasa a un golpe de rasgueo, que se juzga aparte (ver arriba).
GOLPE_A_TIEMPO = "golpe_a_tiempo"
GOLPE_PERDIDO = "golpe_perdido"

# Por que una deteccion no acerto nada. Distinguirlos importa: "sono algo que
# no se pedia" y "sono lo que se pedia pero desafinado" se corrigen de formas
# distintas, y confundirlos hace parecer que el juego esta roto.
SIN_EVENTO = "sin_evento"
AFINACION = "afinacion"
ACORDE_INCOMPLETO = "acorde_incompleto"
# Hubo un golpe justo donde se pedia una nota, pero no sono con altura clara:
# cuerda mal pisada, traste que zumba, nota apagada. Distinguirlo de una nota
# ajena importa por lo mismo que AFINACION: se corrige de otra forma.
SIN_ALTURA = "sin_altura"

TOLERANCIA_TEMPORAL_S = 0.12
# Un rasgueo no es un instante sino un barrido: las seis cuerdas no suenan
# juntas. Con rasgueos sintetizados el onset llega a correrse 160 ms respecto
# del comienzo, asi que los acordes llevan una ventana mas ancha; con la de
# las notas sueltas se perderian rasgueos bien tocados.
TOLERANCIA_TEMPORAL_ACORDE_S = 0.25
TOLERANCIA_CENTS = 35.0
# Un golpe hacia arriba toca las cuerdas agudas y no llega a los bajos: si el
# acorde se verifica en uno, se le piden solo sus notas mas agudas.
CUERDAS_ARRIBA = 4

# Cuanto espera el modo espera a que suene un evento antes de darlo por
# fallado y seguir. Sin limite, un acorde que el microfono no llega a
# reconocer dejaria la pista detenida para siempre.
ESPERA_S = 10.0

# Peor caso de retraso entre el golpe y la emision del ataque. El ataque se
# emite recien cuando la ventana armonica esta llena, porque hasta entonces no
# se puede saber si fue una nota o un rasgueo.
RETARDO_MOTOR_S = max(SALTOS_VIDA, SALTOS_ACORDE) * SALTO / SR + RETARDO_ONSET_S


@dataclass(frozen=True)
class Tolerancias:
    temporal_s: float = TOLERANCIA_TEMPORAL_S
    cents: float = TOLERANCIA_CENTS
    temporal_acorde_s: float = TOLERANCIA_TEMPORAL_ACORDE_S

    def ventana(self, evento):
        """Ventana temporal que le corresponde a un evento.

        A un golpe de rasgueo le toca la de los acordes como maximo: en un
        rasgueo seguido se achica (ver _ventanas_de).
        """
        return (self.temporal_s if evento.tipo == "nota"
                else self.temporal_acorde_s)


@dataclass(frozen=True)
class Compensacion:
    """Cuanto se corre cada deteccion antes de compararla, segun lo pedido.

    Positivo = quien toca se adelanta, asi que se empuja hacia adelante.
    Es una compensacion personal y va separada por tipo porque se midio
    distinta: con la guitarra real las notas sueltas salian 8-26 ms
    adelantadas y los rasgueos 109 ms. En un rasgueo el detector marca la
    primera cuerda del barrido, y si la intencion es que el golpe caiga en
    la caja, esa cuerda suena antes. Un desfase unico calibrado con acordes
    dejaria las notas sueltas 90 ms tarde.

    Se aplica segun el evento pedido y no segun la deteccion, porque es lo
    unico que se sabe con certeza: un rasgueo a veces trae pitch y una nota
    apagada a veces no.
    """

    nota_s: float = 0.0
    acorde_s: float = 0.0

    def para(self, evento):
        # Un golpe de rasgueo es un rasgueo aunque no se juzgue su altura.
        return self.nota_s if evento.tipo == "nota" else self.acorde_s


@dataclass(frozen=True)
class Deteccion:
    """Lo que entrega el motor de audio, reducido a lo que el evaluador usa.

    Se guarda la frecuencia y no el par (nota, cents) porque la frecuencia es
    el dato exacto y evita decidir a que nota redondear antes de comparar.

    `energias` es la energia por semitono que mide audio/croma.py, y es lo
    unico que sirve para juzgar un rasgueo: un acorde no tiene una frecuencia
    fundamental que YIN pueda medir, asi que ahi `f0` viene en None.
    """

    t: float
    f0: float = None
    energias: object = None


@dataclass(frozen=True)
class Resultado:
    tipo: str                  # ACIERTO, FALLO, EXTRA, INTENTO o de golpes
    indice: int = None         # evento de la pista
    deteccion: Deteccion = None
    error_s: float = None      # deteccion.t - evento.t; positivo = tarde
    error_cents: float = None  # positivo = mas agudo de lo pedido
    motivo: str = None         # solo en un EXTRA: por que no acerto
    faltantes: tuple = ()      # en un acorde, los midis que no sonaron
    nombre_oido: str = None    # en un acorde, a que acorde se parecio

    # En un EXTRA con motivo AFINACION, `indice` apunta al evento que estuvo
    # cerca en tiempo pero no se acepto por desviacion, y error_s y
    # error_cents dicen por cuanto. Ese evento igual produce su propio FALLO
    # cuando vence su ventana: son dos hechos distintos.


@dataclass(frozen=True)
class Resumen:
    total: int                     # acordes y notas que tiene la pista
    aciertos: int
    fallos: int
    extras: int
    racha: int
    racha_maxima: int
    error_temporal_medio_s: float  # positivo = se toca tarde de forma sistematica
    error_cents_medio: float       # positivo = se toca agudo de forma sistematica
    # Separados porque notas y rasgueos tienen sesgos distintos, ver
    # Compensacion. Cada promedio vale solo si su cantidad de aciertos alcanza.
    aciertos_notas: int = 0
    aciertos_acordes: int = 0
    error_temporal_notas_s: float = 0.0
    error_temporal_acordes_s: float = 0.0
    extras_por_motivo: dict = None
    # Aparte del total: un golpe perdido no es un fallo (ver arriba).
    golpes_total: int = 0
    golpes_a_tiempo: int = 0
    # Solo en el modo espera, y aparte de los extras (ver INTENTO).
    intentos: int = 0


class Evaluador:
    """Se alimenta con avanzar(t_actual, detecciones) y devuelve resultados.

    `t_actual` es el reloj del motor de audio (segundos de audio consumidos),
    no el reloj de pared, por el mismo motivo que en el analizador: asi un
    tiron del hilo de render no adelanta el cierre de las ventanas.
    """

    def __init__(self, pista, tolerancias=None, retardo_motor_s=RETARDO_MOTOR_S,
                 compensacion=None):
        self.pista = pista
        self.tolerancias = tolerancias or Tolerancias()
        self.retardo_motor_s = retardo_motor_s
        self.compensacion = compensacion or Compensacion()

        self._pendientes = list(range(len(pista.eventos)))
        self._ventanas = _ventanas_de(pista.eventos, self.tolerancias)
        # Contra que acordes se compara lo que suena: los abiertos basicos y
        # los de la pista, con la posicion de la pista si comparten nombre.
        # Ver nucleo/acordes.py: comparar contra todos los conocidos rechaza
        # acordes bien tocados.
        self._acordes = dict(ACORDES_ABIERTOS)
        self._acordes.update((evento.nombre, evento.notas)
                             for evento in pista.eventos
                             if evento.tipo == "acorde")
        self._aciertos = 0
        self._fallos = 0
        self._extras = 0
        self._racha = 0
        self._racha_maxima = 0
        self._errores_s = []
        self._errores_s_notas = []
        self._errores_s_acordes = []
        self._errores_cents = []
        self._extras_por_motivo = {}
        self._golpes_a_tiempo = 0
        self._intentos = 0

    # ------------------------------------------------------------------ API

    def avanzar(self, t_actual, detecciones=()):
        """Procesa detecciones nuevas y cierra las ventanas ya vencidas."""
        resultados = []
        # Las detecciones se ordenan por timestamp: el motor puede entregar
        # dos en el mismo bloque y el orden de emparejado cambia el resultado.
        for deteccion in sorted(detecciones, key=lambda d: d.t):
            resultados.append(self._emparejar(deteccion))
        resultados.extend(self._cerrar_vencidas(t_actual))
        return tuple(resultados)

    @property
    def terminado(self):
        """True cuando todos los eventos quedaron resueltos."""
        return not self._pendientes

    @property
    def resumen(self):
        golpes = sum(1 for evento in self.pista.eventos
                     if evento.tipo == "golpe")
        return Resumen(
            total=len(self.pista.eventos) - golpes,
            aciertos=self._aciertos,
            fallos=self._fallos,
            extras=self._extras,
            racha=self._racha,
            racha_maxima=self._racha_maxima,
            error_temporal_medio_s=_promedio(self._errores_s),
            error_cents_medio=_promedio(self._errores_cents),
            aciertos_notas=len(self._errores_s_notas),
            aciertos_acordes=len(self._errores_s_acordes),
            error_temporal_notas_s=_promedio(self._errores_s_notas),
            error_temporal_acordes_s=_promedio(self._errores_s_acordes),
            extras_por_motivo=dict(self._extras_por_motivo),
            golpes_total=golpes,
            golpes_a_tiempo=self._golpes_a_tiempo,
            intentos=self._intentos,
        )

    def eventos_pendientes(self):
        """Indices de los eventos todavia sin resolver, en orden."""
        return tuple(self._pendientes)

    # -------------------------------------------------------------- interno

    def _desviacion(self, deteccion, evento):
        """Cents entre lo detectado y el pitch pedido mas cercano del evento."""
        if not deteccion.f0:
            return None
        desviaciones = [cents_entre(deteccion.f0, midi_a_hz(midi))
                        for midi in evento.midis]
        return min(desviaciones, key=abs)

    def _juzgar_acorde(self, deteccion, evento):
        midis = evento.midis
        if evento.golpe is not None and evento.golpe.startswith("U"):
            midis = midis[-CUERDAS_ARRIBA:]
        return reconocer(deteccion.energias, midis,
                         nombre=evento.nombre, acordes=self._acordes)

    def _juzgar_nota(self, deteccion, evento):
        """(acepta, desviacion) para un evento de nota suelta."""
        desviacion = self._desviacion(deteccion, evento)
        if desviacion is None:
            return False, None
        return abs(desviacion) <= self.tolerancias.cents, desviacion

    def _t(self, deteccion, evento):
        """Instante de la deteccion ya compensado para ese tipo de evento."""
        return deteccion.t + self.compensacion.para(evento)

    def _en_ventana(self, deteccion, indice):
        evento = self.pista.eventos[indice]
        return (abs(self._t(deteccion, evento) - evento.t)
                <= self._ventanas[indice])

    def _emparejar(self, deteccion):
        cercano = None         # nota que fallo solo por afinacion
        acorde_fallado = None  # acorde que estaba ahi pero no sono completo
        sin_altura = None      # nota pedida justo donde sono algo sin altura
        for indice in self._pendientes:
            evento = self.pista.eventos[indice]
            # Los golpes van despues: lo que se juzga por como suena tiene
            # prioridad sobre lo que se juzga solo por el tiempo.
            if evento.tipo == "golpe" or not self._en_ventana(deteccion,
                                                              indice):
                continue

            if evento.tipo == "acorde":
                reconocimiento = self._juzgar_acorde(deteccion, evento)
                if reconocimiento.acertado:
                    # Los pendientes estan en orden temporal, asi que el
                    # primero que encaja es el mas antiguo.
                    return self._acertar(indice, deteccion, 0.0,
                                         reconocimiento)
                # Se guarda igual: saber que cuerdas faltaron es la
                # devolucion que sirve, y es justo cuando el acorde falla.
                if (acorde_fallado is None
                        or reconocimiento.fraccion > acorde_fallado[1].fraccion):
                    acorde_fallado = (indice, reconocimiento)
                continue

            acepta, desviacion = self._juzgar_nota(deteccion, evento)
            if desviacion is None:
                if sin_altura is None:
                    sin_altura = indice
                continue
            if acepta:
                return self._acertar(indice, deteccion, desviacion)
            if cercano is None or abs(desviacion) < abs(cercano[1]):
                cercano = (indice, desviacion)
        golpe = self._golpe_para(deteccion)
        if golpe is not None:
            return self._golpe_a_tiempo(golpe, deteccion)
        return self._extra(deteccion, cercano, acorde_fallado, sin_altura)

    def _golpe_para(self, deteccion):
        """El golpe pendiente en cuya ventana cae la deteccion, o None.

        Las ventanas de los golpes no se pisan entre si (ver ventanas), asi
        que a lo sumo hay uno.
        """
        for indice in self._pendientes:
            if (self.pista.eventos[indice].tipo == "golpe"
                    and self._en_ventana(deteccion, indice)):
                return indice
        return None

    def _golpe_a_tiempo(self, indice, deteccion):
        self._pendientes.remove(indice)
        self._golpes_a_tiempo += 1
        evento = self.pista.eventos[indice]
        return Resultado(tipo=GOLPE_A_TIEMPO, indice=indice, deteccion=deteccion,
                         error_s=self._t(deteccion, evento) - evento.t)

    def _acertar(self, indice, deteccion, desviacion, reconocimiento=None,
                 error_s=None):
        self._pendientes.remove(indice)
        evento = self.pista.eventos[indice]
        if error_s is None:
            error_s = self._t(deteccion, evento) - evento.t
        self._aciertos += 1
        self._racha += 1
        self._racha_maxima = max(self._racha_maxima, self._racha)
        self._errores_s.append(error_s)
        if evento.tipo == "acorde":
            self._errores_s_acordes.append(error_s)
        else:
            self._errores_s_notas.append(error_s)
        # Un acorde no tiene una desviacion de afinacion que promediar: se
        # juzga por que notas suenan, no por cuanto se desvia una sola.
        if reconocimiento is None:
            self._errores_cents.append(desviacion)
        return Resultado(
            tipo=ACIERTO, indice=indice, deteccion=deteccion,
            error_s=error_s, error_cents=desviacion,
            faltantes=reconocimiento.faltantes if reconocimiento else (),
            nombre_oido=reconocimiento.nombre_oido if reconocimiento else None)

    def _extra(self, deteccion, cercano=None, acorde_fallado=None,
               sin_altura=None):
        # Un extra no corta la racha. Con microfono integrado algunos falsos
        # positivos son inevitables, y castigarlos haria sentir el juego roto
        # cuando en realidad se toco bien.
        self._extras += 1
        resultado = self._resultado_extra(deteccion, cercano, acorde_fallado,
                                          sin_altura)
        self._extras_por_motivo[resultado.motivo] = (
            self._extras_por_motivo.get(resultado.motivo, 0) + 1)
        return resultado

    def _resultado_extra(self, deteccion, cercano, acorde_fallado, sin_altura):
        """Arma el EXTRA con el motivo mas especifico que se pueda decir."""
        if acorde_fallado is not None:
            indice, reconocimiento = acorde_fallado
            evento = self.pista.eventos[indice]
            return Resultado(tipo=EXTRA, indice=indice, deteccion=deteccion,
                             motivo=ACORDE_INCOMPLETO,
                             error_s=self._t(deteccion, evento) - evento.t,
                             faltantes=reconocimiento.faltantes,
                             nombre_oido=reconocimiento.nombre_oido)
        if cercano is not None:
            indice, desviacion = cercano
            evento = self.pista.eventos[indice]
            return Resultado(tipo=EXTRA, indice=indice, deteccion=deteccion,
                             error_s=self._t(deteccion, evento) - evento.t,
                             error_cents=desviacion, motivo=AFINACION)
        if sin_altura is not None:
            evento = self.pista.eventos[sin_altura]
            return Resultado(tipo=EXTRA, indice=sin_altura, deteccion=deteccion,
                             error_s=self._t(deteccion, evento) - evento.t,
                             motivo=SIN_ALTURA)
        return Resultado(tipo=EXTRA, deteccion=deteccion, motivo=SIN_EVENTO)

    def _cerrar_vencidas(self, t_actual, solo_golpes=False):
        resultados = []
        for indice in list(self._pendientes):
            evento = self.pista.eventos[indice]
            if solo_golpes and evento.tipo != "golpe":
                continue
            # Con compensacion negativa (quien toca se atrasa) una deteccion
            # puede caer dentro de la ventana despues de compensada pero
            # llegar despues de lo que el retardo del motor solo cubre: hay
            # que esperarla tambien.
            espera = self.retardo_motor_s + max(0.0, -self.compensacion.para(evento))
            if t_actual - espera <= evento.t + self._ventanas[indice]:
                continue
            resultados.append(self._fallar(indice))
        return resultados

    def _fallar(self, indice):
        self._pendientes.remove(indice)
        if self.pista.eventos[indice].tipo == "golpe":
            return Resultado(tipo=GOLPE_PERDIDO, indice=indice)
        self._fallos += 1
        self._racha = 0
        return Resultado(tipo=FALLO, indice=indice)


class EvaluadorEspera(Evaluador):
    """Modo espera: la pista se detiene en cada evento hasta que suene bien.

    Sirve para aprender las posiciones y los cambios sin la presion del
    ritmo. Por eso no se califica el tiempo: un acierto cuenta igual llegue
    cuando llegue, y los promedios de tiempo quedan en cero.

    El reloj lo lleva la sesion; este evaluador le dice donde frenar
    (`t_detencion`) y ella le cuenta cuanto lleva esperando. Se juzga solo
    el primer acorde o nota pendiente: lo que suene mientras se lo espera es
    un intento, y si no es lo pedido se cuenta como INTENTO, con su motivo,
    sin resolver el evento. No como nota de mas: con la guitarra real quien
    toca sigue rasgueando a ritmo mientras busca el acorde, los golpes hacia
    arriba no tocan las cuerdas graves, y cada uno sumaba un "acorde
    incompleto" que no era un error. Antes de llegar, vale tocarlo dentro de
    la misma ventana que en el modo ritmo, y si falla ahi si es de mas.

    Los golpes de rasgueo no detienen la pista: pasan y se juzgan por el
    tiempo como en el modo ritmo. Frenar en cada uno haria imposible llevar
    el ritmo, que es lo que se practica con ellos.
    """

    def __init__(self, pista, tolerancias=None, espera_s=ESPERA_S):
        super().__init__(pista, tolerancias=tolerancias)
        self.espera_s = espera_s    # 0 o None: espera sin limite

    @property
    def indice_detencion(self):
        """El acorde o nota donde se va a detener la pista, o None."""
        return next((indice for indice in self._pendientes
                     if self.pista.eventos[indice].tipo != "golpe"), None)

    @property
    def t_detencion(self):
        """Instante de pista donde el reloj se queda quieto, o None si no hay."""
        indice = self.indice_detencion
        return None if indice is None else self.pista.eventos[indice].t

    def avanzar(self, t_actual, detecciones=(), esperado_s=0.0):
        """`esperado_s` es cuanto lleva la pista detenida en el evento actual."""
        resultados = [self._intento(deteccion, t_actual)
                      for deteccion in sorted(detecciones, key=lambda d: d.t)]
        resultados.extend(self._cerrar_vencidas(t_actual, solo_golpes=True))
        indice = self.indice_detencion
        if (indice is not None and self.espera_s
                and t_actual >= self.pista.eventos[indice].t
                and esperado_s >= self.espera_s):
            resultados.append(self._fallar(indice))
        return tuple(resultados)

    def _intento(self, deteccion, t_actual):
        motivo = {}
        indice = self.indice_detencion
        if indice is not None:
            evento = self.pista.eventos[indice]
            # Mientras se espera no se mira el timestamp: con la pista
            # detenida, lo que llega se toco esperando este evento. Salvo un
            # golpe de antes de la detencion que el motor entrega tarde: no
            # suena al acorde pedido y se lo reconoce despues por su tiempo.
            esperando = t_actual >= evento.t
            if esperando or (abs(deteccion.t - evento.t)
                             <= self._ventanas[indice]):
                aceptado, motivo = self._juzgar_detencion(deteccion, indice)
                if aceptado is not None:
                    return aceptado
        golpe = self._golpe_para(deteccion)
        if golpe is not None:
            return self._golpe_a_tiempo(golpe, deteccion)
        if indice is not None and esperando and deteccion.t >= evento.t:
            self._intentos += 1
            return replace(self._resultado_extra(deteccion, **_motivo(motivo)),
                           tipo=INTENTO)
        return self._extra(deteccion, **motivo)

    def _juzgar_detencion(self, deteccion, indice):
        """(acierto o None, motivo del extra si no se acepto)."""
        evento = self.pista.eventos[indice]
        if evento.tipo == "acorde":
            reconocimiento = self._juzgar_acorde(deteccion, evento)
            if reconocimiento.acertado:
                return self._acertar(indice, deteccion, 0.0, reconocimiento,
                                     error_s=0.0), {}
            return None, {"acorde_fallado": (indice, reconocimiento)}
        acepta, desviacion = self._juzgar_nota(deteccion, evento)
        if desviacion is None:
            return None, {"sin_altura": indice}
        if acepta:
            return self._acertar(indice, deteccion, desviacion,
                                 error_s=0.0), {}
        return None, {"cercano": (indice, desviacion)}


def _motivo(motivo):
    """Completa los argumentos de _resultado_extra que el motivo no trae."""
    return {"cercano": None, "acorde_fallado": None, "sin_altura": None,
            **motivo}


def _ventanas_de(eventos, tolerancias):
    """Ventana temporal de cada evento, en el orden de la pista.

    La de un golpe de rasgueo llega como mucho a la mitad del camino hasta
    el golpe vecino: sin altura que los distinga, es lo que impide que un
    mismo golpe tocado cuente por dos, y que rasguear en una pausa del
    rasgueo pase por un golpe pedido. Los acordes que se tocan en un golpe
    cuentan como vecinos.
    """
    rasgueados = sorted(evento.t for evento in eventos
                        if evento.tipo == "golpe"
                        or (evento.tipo == "acorde" and evento.golpe is not None))
    resultado = []
    for evento in eventos:
        ventana = tolerancias.ventana(evento)
        if evento.tipo == "golpe":
            propio = bisect.bisect_left(rasgueados, evento.t)
            huecos = [abs(rasgueados[vecino] - evento.t)
                      for vecino in (propio - 1, propio + 1)
                      if 0 <= vecino < len(rasgueados)]
            if huecos:
                ventana = min(ventana, min(huecos) / 2)
        resultado.append(ventana)
    return resultado


def _promedio(valores):
    return sum(valores) / len(valores) if valores else 0.0
