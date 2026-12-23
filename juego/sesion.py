"""Maquina de estados del juego: menu, jugando y resultados, y desde el
menu las pantallas de ajustes y de calibracion.

Es logica pura: no importa pygame ni sounddevice. El render consume el modelo
de vista que produce esta clase, asi que el juego se puede probar entero sin
ventana y sin microfono.

Sobre los dos relojes
---------------------
El motor de audio cuenta segundos de audio consumidos desde que se abrio el
stream; la pista cuenta segundos desde que empieza el ejercicio. La sesion
traduce entre los dos, y la resta se aplica tambien a los timestamps de las
detecciones: si se compararan contra el reloj equivocado, el evaluador veria
todo fuera de tiempo.

El ejercicio arranca con el reloj de pista en -ventana_vista_s, de modo que
la primera nota entra por arriba de la pantalla justo cuando empieza. Asi no
hace falta una cuenta regresiva aparte.

Los dos modos
-------------
En el modo ritmo la pista corre sola y lo que no se toca a tiempo es un
fallo. En el modo espera la pista se detiene en cada evento hasta que suena
bien, o hasta que se acaba el tiempo de espera: el tiempo que pasa detenida
se acumula en una pausa que se descuenta del reloj de pista, asi que al
seguir no salta hacia adelante.

Con rasgueo, el modo espera se detiene solo en los acordes: los demas golpes
pasan sin frenar y se juzgan por el tiempo. Por eso, al acertar el acorde,
la pista sigue desde el instante del golpe que lo resolvio y no desde que
llego la deteccion, unos 200 ms despues: si no, todos los golpes que vienen
detras quedarian adelantados respecto de quien los toca a ritmo.

La pausa
--------
P detiene todo, en los dos modos. Al seguir hay una cuenta regresiva, para
volver a poner las manos en la guitarra. Lo que dura se descuenta del reloj
de audio antes que nada, asi que el resto de la clase no se entera: ni la
espera corre ni las ventanas de tolerancia se vencen.
"""

from dataclasses import dataclass

from audio.notas import hz_a_nota
from juego.ajustes import FILAS, Ajustes, cambiar, con_valor
from juego import marcas as formato_marcas
from juego.escucha import Escucha
from juego.geometria import (MARGEN_SALIDA_S, VENTANA_VISTA_S,
                             asignacion_de_acorde, carril_de_nota,
                             carriles_de_evento, en_vista)
from nucleo.acordes import ACORDES_ABIERTOS
from nucleo.evaluador import (ACIERTO, ACORDE_INCOMPLETO, AFINACION, EXTRA,
                              FALLO, GOLPE_A_TIEMPO, GOLPE_PERDIDO,
                              SIN_ALTURA, Compensacion, Deteccion,
                              Evaluador, EvaluadorEspera)
from nucleo.facil import facilitar
from nucleo.pista import a_velocidad
from nucleo.puntaje import puntos_por_acierto
from nucleo.repaso import lo_que_mas_costo, recortar, tramo_dificil
from nucleo.sincronia import normal

MENU = "menu"
AJUSTES = "ajustes"
CALIBRACION = "calibracion"
JUGANDO = "jugando"
RESULTADOS = "resultados"

ESPERA = "espera"      # la pista se detiene hasta que suena bien
RITMO = "ritmo"        # la pista corre sola y califica el tiempo
MODOS = (ESPERA, RITMO)

PENDIENTE = "pendiente"
ACERTADA = "acertada"
FALLADA = "fallada"

REGRESO_PAUSA_S = 3.0        # cuenta regresiva al salir de la pausa
# En el modo espera, desde cuando un acorde cuenta como que costo: menos que
# esto es la reaccion normal de quien toca.
ESPERA_QUE_CUESTA_S = 0.5

DURACION_AVISO_S = 0.7      # cuanto queda en pantalla una devolucion

# Cuando vale la pena sugerir un desfase. El detector ya tiene unos 20 ms de
# error propio en el timestamp y una pasada corta suma jitter de quien toca:
# con la guitarra real, dos pasadas de notas sueltas dieron 26 y 8 ms. Por
# debajo de esto la sugerencia seria ajustar ruido.
DESFASE_MINIMO_SUGERIBLE_MS = 40
ACIERTOS_MINIMOS_PARA_SUGERIR = 5
# Como se llama un acierto segun el tiempo, en proporcion a la tolerancia
# de su tipo: un rasgueo tiene una ventana mas ancha que una nota suelta, y
# un mismo numero de ms no significa lo mismo en los dos. Con las
# tolerancias de siempre, PERFECTO es hasta 30 ms en una nota y 62 en un
# acorde. Mas alla de BIEN es PRONTO o TARDE, que siguen siendo aciertos.
FRACCION_PERFECTO = 0.25
FRACCION_BIEN = 0.5
CENTS_PERFECTO = 12.0
# V en el menu baja la velocidad de a 10 % hasta 50 % y despues vuelve a
# 100 %. En los ajustes se elige de a 5 y hasta 40 %.
VELOCIDAD_PASO_MENU = 10
VELOCIDAD_MINIMA_MENU = 50


@dataclass(frozen=True)
class NotaEnVista:
    """Una nota que toca dibujar en este cuadro."""

    indice: int
    evento: object
    restante: float      # segundos hasta que hay que tocarla; negativo = pasada
    estado: str          # PENDIENTE, ACERTADA o FALLADA
    carriles: tuple


@dataclass(frozen=True)
class GolpeEnVista:
    """Un golpe de rasgueo que toca dibujar en la columna de flechas.

    Incluye el primer golpe de cada acorde, que tambien se toca a tiempo.
    """

    indice: int
    golpe: str           # codigo de FORMATO.md: D, U, D>, U>, Dx o X
    restante: float
    estado: str


@dataclass(frozen=True)
class Aviso:
    """Devolucion momentanea junto a la linea de golpe."""

    t_pista: float
    tipo: str            # ACIERTO, FALLO, EXTRA o INTENTO
    texto: str
    carril: int
    # Todos los carriles del evento, para que un acierto de acorde se vea
    # en todas sus cuerdas. Vacio si no hubo evento (una nota de mas).
    carriles: tuple = ()


class Sesion:
    def __init__(self, pistas, ajustes=None, ventana_vista_s=VENTANA_VISTA_S,
                 modo=RITMO, marcas=None):
        if not pistas:
            raise ValueError("la sesion necesita al menos una pista")
        if modo not in MODOS:
            raise ValueError(f"modo desconocido: {modo!r}")
        self.pistas = tuple(pistas)
        self.modo = modo
        # Lo que se cambia en la pantalla de ajustes. La puerta de ruido va
        # aca aunque la use el analizador: la aplicacion se la pasa.
        self.ajustes = ajustes or Ajustes()
        self.ventana_vista_s = ventana_vista_s

        self.estado = MENU
        self.seleccion = 0
        self.busqueda = None     # lo escrito al buscar; None si no se busca
        self.fila_ajuste = 0
        # La calibracion reconoce los acordes abiertos y los de las pistas.
        acordes = dict(ACORDES_ABIERTOS)
        acordes.update((evento.nombre, evento.notas) for pista in self.pistas
                       for evento in pista.eventos if evento.tipo == "acorde")
        self.escucha = Escucha(acordes)
        self._preparadas = {}
        self._tramo = None       # (primero, ultimo) si se repasa una parte
        # Ver juego/marcas.py. Se reemplaza entero al mejorar una: asi la
        # aplicacion se da cuenta de que hay que guardarlo.
        self.marcas = marcas or {}
        self.nueva_marca = False
        self._ultima_de = {}     # pestana -> ultima pista elegida en ella
        self.t_pista = 0.0
        self.puntaje = 0
        self.avisos = []

        self._evaluador = None
        self._compensacion = None
        self.desfase_aplicado = False
        self._t_inicio = 0.0
        self._estados = {}
        # Modo espera: segundos que la pista estuvo detenida, cuantos de esos
        # son anteriores a la detencion actual, y desde cuando (reloj de
        # audio) esta detenida en el evento actual.
        self._pausa = 0.0
        self._pausa_previa = 0.0
        self._detenida_desde = None
        self.esperado_s = 0.0
        # Por cada evento que costo, cuanto (ver nucleo/repaso.py), y los
        # segundos que la pista estuvo detenida en total.
        self._costos = {}
        self._tramo_dificil = None
        self.espera_total_s = 0.0
        self._reiniciar_pausa()

    # -------------------------------------------------------------- ajustes

    @property
    def tolerancias(self):
        return self.ajustes.tolerancias

    @property
    def espera_s(self):
        return self.ajustes.espera_s

    # Compensacion personal, separada para notas y acordes (ver
    # nucleo.evaluador.Compensacion). Es distinta de retardo_onset_s del
    # analizador: ese corrige un sesgo de medicion del detector y se calibra
    # contra señales con instante conocido; esta corrige como se sincroniza
    # una persona con lo que ve, y es distinta para cada una.
    @property
    def desfase_s(self):
        return self.ajustes.desfase_notas_ms / 1000.0

    @property
    def desfase_acorde_s(self):
        return self.ajustes.desfase_acordes_ms / 1000.0

    # ------------------------------------------------------------------ menu

    @property
    def facil(self):
        return bool(self.ajustes.facil)

    @property
    def pista_actual(self):
        """La pista elegida con la dificultad y la velocidad de los ajustes."""
        clave = (self.seleccion, self.facil, self.ajustes.velocidad,
                 self._tramo)
        # Se calcula una vez: pista_actual se pide varias veces por cuadro.
        if clave not in self._preparadas:
            pista = self.pistas[self.seleccion]
            if self.facil:
                pista = facilitar(pista)
            pista = a_velocidad(pista, self.ajustes.velocidad / 100.0)
            if self._tramo:
                pista = recortar(pista, *self._tramo)
            self._preparadas[clave] = pista
        return self._preparadas[clave]

    @property
    def grupos(self):
        """Las pestanas del menu, en el orden en que aparecen las pistas."""
        return tuple(dict.fromkeys(pista.grupo for pista in self.pistas))

    @property
    def grupo(self):
        return self.pistas[self.seleccion].grupo

    def indices_del_grupo(self, grupo=None):
        grupo = grupo or self.grupo
        return [i for i, pista in enumerate(self.pistas) if pista.grupo == grupo]

    def indices_en_lista(self):
        """Las pistas que muestra el menu: las de la pestana o, al buscar,
        las de todas las pestanas con lo escrito en el titulo."""
        if not self.busqueda:
            return self.indices_del_grupo()
        buscado = normal(self.busqueda)
        return [i for i, pista in enumerate(self.pistas)
                if buscado in normal(pista.titulo)]

    def buscar(self, texto):
        """Cambia lo que se busca; con None se deja de buscar.

        No importan las tildes, las mayusculas ni los espacios. Si la pista
        elegida no esta entre las que quedan, pasa a la primera.
        """
        if self.estado != MENU:
            return
        self.busqueda = texto
        indices = self.indices_en_lista()
        if indices and self.seleccion not in indices:
            self.seleccion = indices[0]

    def mover_seleccion(self, delta):
        """En el menu elige pista; en los ajustes, que ajuste cambiar."""
        if self.estado == MENU:
            indices = self.indices_en_lista()
            if indices:
                posicion = (indices.index(self.seleccion) + delta) % len(indices)
                self.seleccion = indices[posicion]
        elif self.estado == AJUSTES:
            self.fila_ajuste = (self.fila_ajuste + delta) % len(FILAS)

    def cambiar_grupo(self, delta):
        """Pasa a la pestana de al lado, donde se habia quedado en ella."""
        if self.estado != MENU or len(self.grupos) < 2:
            return
        self._ultima_de[self.grupo] = self.seleccion
        grupos = self.grupos
        siguiente = grupos[(grupos.index(self.grupo) + delta) % len(grupos)]
        self.seleccion = self._ultima_de.get(
            siguiente, self.indices_del_grupo(siguiente)[0])

    def cambiar_modo(self):
        """Alterna entre espera y ritmo. Solo desde el menu."""
        if self.estado == MENU:
            self.modo = MODOS[(MODOS.index(self.modo) + 1) % len(MODOS)]

    def cambiar_dificultad(self):
        """Alterna entre normal y facil. Solo desde el menu."""
        if self.estado == MENU:
            self.ajustes = con_valor(self.ajustes, "facil", 1 - self.facil)

    def bajar_velocidad(self):
        """De 100 % baja de a 10 hasta 50 % y vuelve a 100. Solo en el menu."""
        if self.estado == MENU:
            velocidad = self.ajustes.velocidad - VELOCIDAD_PASO_MENU
            if velocidad < VELOCIDAD_MINIMA_MENU - 1e-9:
                velocidad = 100
            self.ajustes = con_valor(self.ajustes, "velocidad", velocidad)

    def abrir_ajustes(self):
        if self.estado == MENU:
            self.estado = AJUSTES

    def cambiar_ajuste(self, pasos):
        """Sube o baja el ajuste elegido. Los cambios valen desde ya."""
        if self.estado == AJUSTES:
            self.ajustes = cambiar(self.ajustes,
                                   FILAS[self.fila_ajuste].campo, pasos)

    def abrir_calibracion(self):
        if self.estado == MENU:
            self.estado = CALIBRACION
            self.escucha.reiniciar()

    def medir_ruido(self):
        if self.estado == CALIBRACION:
            self.escucha.medir()

    def aplicar_puerta(self):
        """Usa la puerta de ruido que sugirio la medicion, si la hay."""
        if self.estado == CALIBRACION and self.escucha.puerta is not None:
            self.ajustes = self._con_puerta_sugerida()

    @property
    def puerta_aplicada(self):
        """Si la puerta en uso ya es la que sugirio la medicion."""
        return (self.escucha.puerta is not None
                and self._con_puerta_sugerida() == self.ajustes)

    def _con_puerta_sugerida(self):
        return con_valor(self.ajustes, "umbral_ruido",
                         self.escucha.puerta.umbral)

    # --------------------------------------------------------------- jugando

    def empezar(self, t_audio):
        """Arranca el ejercicio elegido. t_audio es el reloj del motor."""
        self.estado = JUGANDO
        self.puntaje = 0
        self.avisos = []
        self._estados = {}
        self._pausa = 0.0
        self._pausa_previa = 0.0
        self._detenida_desde = None
        self.esperado_s = 0.0
        self.desfase_aplicado = False
        self.nueva_marca = False
        self._costos = {}
        self._tramo_dificil = None
        self.espera_total_s = 0.0
        self._reiniciar_pausa()
        # La sugerencia de desfase se calcula contra la compensacion con que
        # se toco, aunque despues se cambie en los ajustes.
        self._compensacion = Compensacion(nota_s=self.desfase_s,
                                          acorde_s=self.desfase_acorde_s)
        if self.modo == ESPERA:
            self._evaluador = EvaluadorEspera(
                self.pista_actual, tolerancias=self.tolerancias,
                espera_s=self.espera_s)
        else:
            self._evaluador = Evaluador(
                self.pista_actual, tolerancias=self.tolerancias,
                compensacion=self._compensacion)
        # El reloj de pista empieza en negativo para que la primera nota
        # entre por arriba justo ahora.
        self._t_inicio = t_audio + self.ventana_vista_s
        self.t_pista = -self.ventana_vista_s

    def avanzar(self, t_audio, ataques=(), marco=None):
        """Adelanta el reloj, evalua los ataques nuevos y devuelve resultados.

        `marco` es el ultimo MarcoAnalizado del analizador: solo lo usa la
        pantalla de calibracion.
        """
        if self.estado == CALIBRACION:
            self.escucha.oir(marco, ataques, self.ajustes.umbral_ruido)
            return ()
        if self.estado != JUGANDO:
            return ()

        t_juego = self._sin_pausas(t_audio)
        self.t_pista = self._reloj(t_juego)
        detecciones, sono_en = [], {}
        for ataque in ataques:
            t_ataque = self._ataque_sin_pausas(ataque.t)
            if t_ataque is None:
                continue
            t = self._en_reloj_de_pista(t_ataque)
            # Lo que suena durante la entrada, antes de la primera nota, no
            # se evalua: seria afinar o acomodarse, no tocar la pista.
            if t >= -self.tolerancias.temporal_s:
                deteccion = Deteccion(t=t, f0=ataque.f0,
                                      energias=ataque.energias)
                detecciones.append(deteccion)
                sono_en[id(deteccion)] = t_ataque

        detenida = self._detenida_desde is not None
        if self.modo == ESPERA:
            resultados = self._evaluador.avanzar(self.t_pista, detecciones,
                                                 self.esperado_s)
        else:
            resultados = self._evaluador.avanzar(self.t_pista, detecciones)
        for resultado in resultados:
            if detenida and resultado.tipo == ACIERTO:
                sono = sono_en[id(resultado.deteccion)]
                self._anotar_espera(resultado.indice,
                                    max(sono - self._detenida_desde, 0.0))
                self._seguir_desde(sono)
            elif resultado.tipo == FALLO:
                if self.modo == ESPERA:
                    self._anotar_espera(resultado.indice, self.esperado_s)
                else:
                    self._costos[resultado.indice] = 1
            self._registrar(resultado)
        self._podar_avisos()

        if self._evaluador.terminado and self.t_pista > self.pista_actual.duracion:
            self.estado = RESULTADOS
            if not self.repasando:
                self._tramo_dificil = tramo_dificil(self.pista_actual,
                                                    self._costos)
                self._anotar_marca()
        return resultados

    # ----------------------------------------------------------------- pausa

    @property
    def pausada(self):
        return self._pausada_desde is not None

    def pausar(self, t_audio):
        """Detiene la pista, o la reanuda con una cuenta regresiva.

        Apretar de nuevo durante la cuenta vuelve a la pausa.
        """
        if self.estado != JUGANDO:
            return
        if not self.pausada:
            self._pausada_desde = t_audio
        elif self._reanuda_en is None:
            self._reanuda_en = t_audio + REGRESO_PAUSA_S
            self.regreso_s = REGRESO_PAUSA_S
        else:
            self._reanuda_en = self.regreso_s = None

    def _reiniciar_pausa(self):
        # Todo en segundos de audio: desde cuando esta en pausa, cuando
        # termina la cuenta regresiva, cuanto suman las pausas ya terminadas
        # y cuando termino la ultima. regreso_s es lo que falta de la cuenta.
        self._pausada_desde = None
        self._reanuda_en = None
        self._en_pausas = 0.0
        self._fin_pausa = None
        self.regreso_s = None

    def _sin_pausas(self, t_audio):
        """El reloj de audio sin lo que duraron las pausas."""
        if self._reanuda_en is not None:
            self.regreso_s = self._reanuda_en - t_audio
            if self.regreso_s <= 0:
                self._en_pausas += self._reanuda_en - self._pausada_desde
                self._fin_pausa = self._reanuda_en
                self._pausada_desde = self._reanuda_en = self.regreso_s = None
        if self.pausada:
            t_audio = self._pausada_desde
        return t_audio - self._en_pausas

    def _ataque_sin_pausas(self, t_ataque):
        """Lo mismo para un ataque, o None si sono durante una pausa.

        Lo que sono justo antes de pausar llega con la pausa ya puesta y se
        evalua igual: el reloj esta quieto, pero su instante es de antes.
        """
        if self.pausada:
            if t_ataque >= self._pausada_desde:
                return None
        elif self._fin_pausa is not None and t_ataque < self._fin_pausa:
            return None
        return t_ataque - self._en_pausas

    # ---------------------------------------------------------------- repaso

    def _anotar_espera(self, indice, segundos):
        self.espera_total_s += segundos
        if segundos >= ESPERA_QUE_CUESTA_S:
            self._costos[indice] = segundos

    @property
    def repasando(self):
        """Si lo que se toca es el tramo dificil y no la pista entera."""
        return self._tramo is not None

    @property
    def lo_que_mas_costo(self):
        return lo_que_mas_costo(self.pista_actual, self._costos)

    @property
    def tramo_para_repasar(self):
        """El tramo mas dificil de lo que se acaba de tocar, o None."""
        return self._tramo_dificil if self.estado == RESULTADOS else None

    def repasar(self, t_audio):
        """Desde los resultados, toca solo la parte que mas costo."""
        tramo = self.tramo_para_repasar
        if tramo is not None:
            self._tramo = tramo
            self.empezar(t_audio)

    # ---------------------------------------------------------------- marcas

    @property
    def _clave_marca(self):
        return formato_marcas.clave(self.modo, self.facil,
                                    self.ajustes.velocidad)

    @property
    def marca(self):
        """La mejor marca de esta pista tocada asi, o None."""
        titulo = self.pistas[self.seleccion].titulo
        return self.marcas.get(titulo, {}).get(self._clave_marca)

    def _anotar_marca(self):
        resumen = self.resumen
        if not resumen.aciertos:
            return
        if self.modo == ESPERA:
            valor = round(self.espera_total_s, 1)
            mejora = self.marca is None or valor < self.marca
        else:
            valor = round(100.0 * resumen.aciertos / resumen.total, 1)
            mejora = self.marca is None or valor > self.marca
        if mejora:
            titulo = self.pistas[self.seleccion].titulo
            de_pista = {**self.marcas.get(titulo, {}), self._clave_marca: valor}
            self.marcas = {**self.marcas, titulo: de_pista}
            self.nueva_marca = True

    # --------------------------------------------------------------- relojes

    def _reloj(self, t_audio):
        """Reloj de pista. En el modo espera se queda quieto en el evento."""
        t = t_audio - self._t_inicio - self._pausa
        limite = (self._evaluador.t_detencion if self.modo == ESPERA
                  else None)
        # Un cuadro sin audio nuevo trae el mismo t_audio y da t == limite:
        # si el evento sigue pendiente, la pista sigue detenida. Sin esto, la
        # espera volvia a contar desde cero.
        sigue_detenida = (self._detenida_desde is not None
                          and limite == self.t_pista)
        if limite is None or (t <= limite and not sigue_detenida):
            self._detenida_desde = None
            self.esperado_s = 0.0
            return t
        if self._detenida_desde is None:
            self._detenida_desde = t_audio - (t - limite)
            self._pausa_previa = self._pausa
        self._pausa += t - limite
        self.esperado_s = t_audio - self._detenida_desde
        return limite

    def _seguir_desde(self, t_ataque):
        """Retoma el reloj detenido desde el golpe que resolvio el evento.

        Si el golpe sono antes de que la pista se detuviera, la detencion
        no cuenta: el reloj sigue como si no hubiera frenado.
        """
        sono = max(t_ataque, self._detenida_desde)
        self._pausa = sono - self._t_inicio - self.t_pista

    def _en_reloj_de_pista(self, t_audio):
        """Instante de pista en que sono un ataque.

        El ataque llega unos 200 ms despues de sonar, asi que no alcanza con
        restar la pausa de ahora: si sono con la pista detenida, sono en el
        evento que se esperaba. Restando la pausa entera, un golpe tocado
        esperando el primer acorde caeria antes de t=0 y se descartaria como
        si fuera de la entrada.
        """
        if self._detenida_desde is not None:
            if t_audio >= self._detenida_desde:
                return self.t_pista
            return t_audio - self._t_inicio - self._pausa_previa
        return t_audio - self._t_inicio - self._pausa

    def al_menu(self):
        self.estado = MENU
        self._tramo = None

    def aplicar_desfase(self):
        """Pone en los ajustes el desfase que sugieren los resultados.

        Solo en el modo ritmo: en el modo espera el tiempo no se califica.
        """
        if self.estado != RESULTADOS or self.modo == ESPERA:
            return
        for campo, sugerido in (
                ("desfase_notas_ms", self.desfase_sugerido_notas_ms),
                ("desfase_acordes_ms", self.desfase_sugerido_acordes_ms)):
            if sugerido is not None:
                self.ajustes = con_valor(self.ajustes, campo, sugerido)
                self.desfase_aplicado = True

    def reintentar(self, t_audio):
        self.empezar(t_audio)

    # ---------------------------------------------------------- modelo vista

    def notas_en_vista(self):
        afinacion = self.pista_actual.afinacion
        vistas = []
        for indice, evento in enumerate(self.pista_actual.eventos):
            # Los golpes no tienen altura ni carril: van en su columna.
            if evento.tipo == "golpe":
                continue
            restante = evento.t - self.t_pista
            if not en_vista(restante, self.ventana_vista_s, MARGEN_SALIDA_S):
                continue
            vistas.append(NotaEnVista(
                indice=indice,
                evento=evento,
                restante=restante,
                estado=self._estados.get(indice, PENDIENTE),
                carriles=carriles_de_evento(evento, afinacion),
            ))
        return tuple(vistas)

    def golpes_en_vista(self):
        vistas = []
        for indice, evento in enumerate(self.pista_actual.eventos):
            # Los golpes y los acordes que se verifican en un golpe.
            if getattr(evento, "golpe", None) is None:
                continue
            restante = evento.t - self.t_pista
            if not en_vista(restante, self.ventana_vista_s, MARGEN_SALIDA_S):
                continue
            vistas.append(GolpeEnVista(
                indice=indice, golpe=evento.golpe, restante=restante,
                estado=self._estados.get(indice, PENDIENTE)))
        return tuple(vistas)

    def acorde_a_la_vista(self):
        """Acorde que conviene mostrar en el diagrama lateral, o None.

        Es el primero que todavia no quedo atras: mientras se acerca sirve
        para armar la mano, y un rato despues de tocarlo sigue visible para
        comprobar la posicion. Una pista de solo punteo no devuelve ninguno
        y el diagrama no se dibuja.
        """
        limite = self.t_pista - MARGEN_SALIDA_S
        for evento in self.pista_actual.eventos:
            if evento.tipo == "acorde" and evento.t >= limite:
                return evento
        return None

    def acorde_siguiente(self):
        """El acorde que viene despues del que muestra el diagrama, o None."""
        actual = self.acorde_a_la_vista()
        if actual is None:
            return None
        eventos = self.pista_actual.eventos
        posterior = False
        for evento in eventos:
            if posterior and evento.tipo == "acorde":
                return evento
            posterior = posterior or evento is actual
        return None

    @property
    def esperando(self):
        """El evento por el que la pista esta detenida, o None."""
        if self.estado != JUGANDO or self.modo != ESPERA:
            return None
        limite = self._evaluador.t_detencion
        if limite is None or self.t_pista < limite:
            return None
        return self.pista_actual.eventos[self._evaluador.indice_detencion]

    def avisos_vigentes(self):
        return tuple(self.avisos)

    @property
    def resumen(self):
        return self._evaluador.resumen if self._evaluador else None

    @property
    def desfase_sugerido_notas_ms(self):
        """Desfase de las notas que las centraria, o None si no hace falta."""
        resumen = self.resumen
        if resumen is None:
            return None
        return _sugerir(self._compensacion.nota_s,
                        resumen.error_temporal_notas_s, resumen.aciertos_notas)

    @property
    def desfase_sugerido_acordes_ms(self):
        """Desfase de los acordes que los centraria, o None."""
        resumen = self.resumen
        if resumen is None:
            return None
        return _sugerir(self._compensacion.acorde_s,
                        resumen.error_temporal_acordes_s,
                        resumen.aciertos_acordes)

    @property
    def progreso(self):
        """Fraccion de la pista ya recorrida, entre 0 y 1."""
        duracion = self.pista_actual.duracion
        if duracion <= 0:
            return 1.0
        return min(max(self.t_pista / duracion, 0.0), 1.0)

    # -------------------------------------------------------------- interno

    def _registrar(self, resultado):
        if resultado.tipo == ACIERTO:
            self._estados[resultado.indice] = ACERTADA
            self.puntaje += puntos_por_acierto(self._evaluador.resumen.racha)
            self._avisar(resultado, self._texto_acierto(resultado))
        elif resultado.tipo == FALLO:
            self._estados[resultado.indice] = FALLADA
            self._avisar(resultado, "FALLO")
        elif resultado.tipo == GOLPE_A_TIEMPO:
            # Sin puntos ni aviso: con dos o tres golpes por segundo, un
            # cartel por golpe taparia todo. Lo dice el color de la flecha.
            self._estados[resultado.indice] = ACERTADA
        elif resultado.tipo == GOLPE_PERDIDO:
            self._estados[resultado.indice] = FALLADA
        else:
            self._avisar(resultado, self._texto_extra(resultado))

    def _cuerdas_faltantes(self, resultado):
        """Nombres de las cuerdas que no sonaron en un acorde, de grave a aguda."""
        if resultado.indice is None or not resultado.faltantes:
            return ()
        evento = self.pista_actual.eventos[resultado.indice]
        if evento.tipo != "acorde":
            return ()
        asignacion = asignacion_de_acorde(evento.notas,
                                          self.pista_actual.afinacion)
        cuerdas = sorted(asignacion[midi][0] for midi in resultado.faltantes
                         if midi in asignacion)
        return tuple(f"{cuerda}a" for cuerda in reversed(cuerdas))

    def _texto_acierto(self, resultado):
        faltantes = self._cuerdas_faltantes(resultado)
        falta = "falta " + " ".join(faltantes) if faltantes else None
        cents = resultado.error_cents
        afinada = cents is None or abs(cents) <= CENTS_PERFECTO
        # En el modo espera el tiempo no se califica: no hay pronto ni tarde.
        if self.modo == ESPERA:
            if falta:
                return falta
            return "BIEN" if afinada else f"{cents:+.0f} cents"
        tiempo = self._texto_tiempo(resultado, afinada)
        # Las cuerdas que faltaron no tapan el tiempo: en Em casi siempre
        # falta la 6a, que el microfono de la laptop casi no oye.
        return f"{tiempo}, {falta}" if falta else tiempo

    def _texto_tiempo(self, resultado, afinada):
        cents = resultado.error_cents
        evento = self.pista_actual.eventos[resultado.indice]
        ventana = self.tolerancias.ventana(evento)
        if resultado.error_s < -FRACCION_BIEN * ventana:
            return "PRONTO"
        if resultado.error_s > FRACCION_BIEN * ventana:
            return "TARDE"
        if not afinada:
            return f"{cents:+.0f} cents"
        if abs(resultado.error_s) <= FRACCION_PERFECTO * ventana:
            return "PERFECTO"
        return "BIEN"

    def _texto_extra(self, resultado):
        if resultado.motivo == SIN_ALTURA:
            return "no sono clara"
        if resultado.motivo == ACORDE_INCOMPLETO:
            faltantes = self._cuerdas_faltantes(resultado)
            if faltantes:
                return "falta " + " ".join(faltantes)
            return (f"sono {resultado.nombre_oido}"
                    if resultado.nombre_oido else "acorde incompleto")
        if resultado.motivo == AFINACION:
            direccion = "ALTO" if resultado.error_cents > 0 else "BAJO"
            return f"{abs(resultado.error_cents):.0f}c {direccion}"
        if not resultado.deteccion.f0:
            return "rasgueo de mas"
        return f"{hz_a_nota(resultado.deteccion.f0).nombre} de mas"

    def _carril_de_resultado(self, resultado):
        afinacion = self.pista_actual.afinacion
        if resultado.indice is not None:
            carriles = carriles_de_evento(
                self.pista_actual.eventos[resultado.indice], afinacion)
            if carriles:
                return carriles[0]
        if resultado.deteccion is not None and resultado.deteccion.f0:
            # Una nota de mas se muestra en el carril de la cuerda que la
            # habria producido: dice de paso que cuerda cree que se toco.
            carril = carril_de_nota(hz_a_nota(resultado.deteccion.f0).midi,
                                    afinacion)
            if carril is not None:
                return carril
        return 1

    def _avisar(self, resultado, texto):
        carriles = ()
        if resultado.indice is not None:
            carriles = tuple(carriles_de_evento(
                self.pista_actual.eventos[resultado.indice],
                self.pista_actual.afinacion))
        self.avisos.append(Aviso(t_pista=self.t_pista, tipo=resultado.tipo,
                                 texto=texto,
                                 carril=self._carril_de_resultado(resultado),
                                 carriles=carriles))

    def _podar_avisos(self):
        limite = self.t_pista - DURACION_AVISO_S
        self.avisos = [a for a in self.avisos if a.t_pista > limite]


def _sugerir(desfase_s, error_medio_s, aciertos):
    """Desfase total que centraria el sesgo, en ms, o None si no vale la pena.

    Es acumulativo: el error medido ya viene con la compensacion aplicada,
    asi que el valor sirve tal cual y encadenando pasadas converge en vez de
    oscilar. Se decide sobre el error residual y no sobre el total: si la
    compensacion actual ya lo centra, no hay nada que sugerir.
    """
    if aciertos < ACIERTOS_MINIMOS_PARA_SUGERIR:
        return None
    if abs(1000 * error_medio_s) < DESFASE_MINIMO_SUGERIBLE_MS:
        return None
    return round(1000 * (desfase_s - error_medio_s))
