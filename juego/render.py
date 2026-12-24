"""Dibujo con pygame. Es la unica parte del juego que sabe de pantallas.

No decide nada: toma el modelo de vista que produce juego/sesion.py y lo
dibuja. Por eso la logica del juego se puede probar sin abrir ventana.
"""

import math

import pygame

from audio.notas import nombre_midi
from juego.ajustes import FILAS, POR_DEFECTO
from juego.escucha import GUITARRA, posicion_nivel
from juego.geometria import (MARGEN_SALIDA_S, digitacion_de_acorde,
                             digitacion_de_nota, indice_carril,
                             posicion_relativa, tablatura)
from juego.sesion import (ACERTADA, AJUSTES, CALIBRACION, ESPERA, FALLADA,
                          JUGANDO, MENU, RESULTADOS, RITMO)
from nucleo.evaluador import (ACIERTO, ACORDE_INCOMPLETO, AFINACION, EXTRA,
                              FALLO, INTENTO, SIN_ALTURA, SIN_EVENTO)
from nucleo.letra import momento
from nucleo.pista import CUERDAS, GOLPES_APAGADOS

ANCHO, ALTO = 960, 640
FONDO = (18, 20, 28)
PANEL = (26, 29, 40)
TEXTO = (222, 226, 236)
TEXTO_TENUE = (128, 134, 150)
LINEA_GOLPE = (238, 240, 248)
ACENTO = (96, 186, 255)

VERDE = (90, 208, 132)
ROJO = (232, 94, 104)
AMBAR = (238, 186, 84)

# Un color por cuerda, de la 6a a la 1a. Sirve para leer el highway de un
# vistazo sin tener que mirar el nombre de la nota.
COLORES_CUERDA = [
    (208, 108, 96), (214, 152, 88), (206, 200, 96),
    (122, 198, 122), (110, 168, 226), (176, 132, 224),
]
# Los acordes llevan un color neutro, fuera de la escala de colores de las
# cuerdas: con el color prestado de una de sus cuerdas, un acorde y una nota
# suelta de esa cuerda se veian practicamente iguales. Un tono claro y sin
# matiz lee bien como "todas las cuerdas".
COLOR_ACORDE = (216, 216, 228)
COLOR_MASTIL = (23, 26, 36)     # apenas mas claro que el fondo
COLOR_PULSO = (36, 40, 54)
DURACION_ONDA_S = 0.35          # la onda de un acierto

MARGEN_LATERAL = 150
ALTURA_LINEA = 0.80        # fraccion de la pantalla donde esta la linea
ALTO_NOTA = 26
Y_LETRA = 64                # el karaoke, entre los avisos y la barra de avance
CABECERA = 96
# La caja de acierto tiene la altura de una nota mas un pelo de margen: una
# nota la llena justo en el instante en que hay que tocarla. Sin ella solo
# habia una linea, y el borde de abajo de la nota la tocaba 94 ms antes que
# el centro, asi que no se sabia si el objetivo era el borde o el centro.
MARGEN_CAJA = 4
ALTO_CAJA = ALTO_NOTA + 2 * MARGEN_CAJA

ALTO_FILA_MENU = 62

# Columna de golpes de rasgueo, en el margen izquierdo del highway: flechas
# que bajan junto con los acordes hasta su propia caja de acierto.
X_GOLPES = (MARGEN_LATERAL - 30) / 2
ANCHO_CAJA_GOLPES = 48
MEDIO_FLECHA = 9
MEDIO_FLECHA_ACENTO = 14     # un golpe acentuado se dibuja mas grande

# Diagrama de acorde del costado derecho, en el hueco que deja el highway.
DIAGRAMA_CUERDAS = 6
DIAGRAMA_FILAS = 4            # trastes visibles en la grilla
DIAGRAMA_PASO = 21            # separacion entre cuerdas
DIAGRAMA_ALTO_FILA = 25
DIAGRAMA_Y = 190
DIAGRAMA_RADIO = 8

ALTO_FILA_AJUSTE = 44

# Afinador de la calibracion: escala de +-50 cents, y hasta cuanto una
# cuerda se ve afinada. Para el juego alcanza con la tolerancia de
# afinacion, pero para afinar conviene apuntar mas fino.
ANCHO_AFINADOR = 420
CENTS_AFINADA = 5


# Como se presenta cada modo en el menu.
TEXTO_MODO = {
    ESPERA: "Modo espera: la pista se detiene hasta que suene bien",
    RITMO: "Modo ritmo: la pista sigue sola y califica el tiempo",
}

TEXTO_DIFICULTAD = {False: "Dificultad normal",
                    True: "Facil: acordes cortos, solo golpes abajo"}

# Menu: lista de pistas a la izquierda y ficha de la elegida a la derecha.
MENU_X = 40
MENU_Y = 136
FICHA_X = 560

# Que se escribe sobre cada nota que baja.
ETIQUETA_DIGITACION = "digitacion"   # "6a 0": cuerda y traste
ETIQUETA_NOTAS = "notas"             # "E2": nombre de la nota
ETIQUETAS = (ETIQUETA_DIGITACION, ETIQUETA_NOTAS)


class Renderizador:
    def __init__(self, pantalla, etiquetas=ETIQUETA_DIGITACION):
        self.etiquetas = etiquetas
        self.pantalla = pantalla
        self.ancho, self.alto = pantalla.get_size()
        self.fuente_titulo = pygame.font.Font(None, 44)
        self.fuente = pygame.font.Font(None, 28)
        self.fuente_chica = pygame.font.Font(None, 22)
        self.fuente_nota = pygame.font.Font(None, 20)
        self.fuente_traste = pygame.font.Font(None, 28)
        self.fuente_cuerda = pygame.font.Font(None, 18)
        # Lo pone la aplicacion cuando hay algo que contar del sistema, por
        # ejemplo que el microfono dejo de entregar audio.
        self.aviso_sistema = None

    # ------------------------------------------------------------ geometria

    @property
    def y_linea(self):
        return int(self.alto * ALTURA_LINEA)

    @property
    def ancho_carril(self):
        return (self.ancho - 2 * MARGEN_LATERAL) / CUERDAS

    def x_carril(self, carril):
        """Centro horizontal de un carril. La 6a cuerda va a la izquierda."""
        return MARGEN_LATERAL + self.ancho_carril * (indice_carril(carril) + 0.5)

    def y_de(self, restante, ventana_vista):
        alto_util = self.y_linea - CABECERA
        return CABECERA + alto_util * posicion_relativa(restante, ventana_vista)

    # --------------------------------------------------------------- estados

    def dibujar(self, sesion):
        self.pantalla.fill(FONDO)
        if sesion.estado == MENU:
            self._menu(sesion)
        elif sesion.estado == AJUSTES:
            self._ajustes(sesion)
        elif sesion.estado == CALIBRACION:
            self._calibracion(sesion)
        elif sesion.estado == JUGANDO:
            self._juego(sesion)
        elif sesion.estado == RESULTADOS:
            self._resultados(sesion)
        if self.aviso_sistema:
            self._centrado(self.aviso_sistema, self.ancho // 2,
                           self.alto - 54, self.fuente_chica, AMBAR)

    def _menu(self, sesion):
        self._texto("Tutor de guitarra", (MENU_X, 30), self.fuente_titulo)
        self._derecha(TEXTO_MODO[sesion.modo], self.ancho - MENU_X, 30,
                      self.fuente_chica, ACENTO)
        self._derecha(f"{TEXTO_DIFICULTAD[sesion.facil]}    velocidad "
                      f"{sesion.ajustes.velocidad:.0f} %",
                      self.ancho - MENU_X, 52, self.fuente_chica, ACENTO)

        if sesion.busqueda is None:
            self._pestanas(sesion)
            ayuda = ("Flechas eligen y cambian pestana   Enter toca   "
                     "B busca   M modo   F facil   V velocidad   A ajustes   "
                     "C calibracion")
        else:
            self._texto(f"Buscar: {sesion.busqueda}_", (MENU_X, 86),
                        self.fuente, ACENTO)
            ayuda = "Escribe parte del titulo   Flechas eligen   " \
                    "Enter toca   Esc deja de buscar"

        self._lista_del_menu(sesion)
        if sesion.indices_en_lista():
            self._ficha(sesion)
        self._centrado(ayuda,
                       self.ancho // 2, self.alto - 30, self.fuente_chica,
                       TEXTO_TENUE)

    def _pestanas(self, sesion):
        """Una por grupo de pistas, con cuantas tiene."""
        x = MENU_X
        for grupo in sesion.grupos:
            texto = f"{grupo}  {len(sesion.indices_del_grupo(grupo))}"
            superficie = self.fuente.render(
                texto, True, FONDO if grupo == sesion.grupo else TEXTO_TENUE)
            pestana = pygame.Rect(x, 80, superficie.get_width() + 28, 34)
            pygame.draw.rect(self.pantalla,
                             ACENTO if grupo == sesion.grupo else PANEL,
                             pestana, border_radius=17)
            self.pantalla.blit(superficie,
                               superficie.get_rect(center=pestana.center))
            x = pestana.right + 10

    def _lista_del_menu(self, sesion):
        indices = sesion.indices_en_lista()
        if not indices:
            self._texto("Ninguna pista tiene eso en el titulo.",
                        (MENU_X + 16, MENU_Y + 8), self.fuente, TEXTO_TENUE)
            return
        visibles = self._pistas_visibles()
        primero, ultimo = _ventana_menu(len(indices),
                                        indices.index(sesion.seleccion),
                                        visibles)
        ancho = FICHA_X - MENU_X - 24
        y = MENU_Y
        for indice in indices[primero:ultimo]:
            pista = sesion.pistas[indice]
            elegida = indice == sesion.seleccion
            fila = pygame.Rect(MENU_X, y, ancho, ALTO_FILA_MENU - 8)
            if elegida:
                pygame.draw.rect(self.pantalla, PANEL, fila, border_radius=10)
                pygame.draw.rect(self.pantalla, ACENTO, fila, width=2,
                                 border_radius=10)
            nombre, autor = _nombre_y_autor(pista.titulo)
            self._texto(_recortar(nombre, self.fuente, ancho - 90),
                        (fila.x + 16, fila.y + 8), self.fuente,
                        TEXTO if elegida else _oscurecer(TEXTO, 0.75))
            # Lo que dura a la velocidad elegida, igual que en la ficha.
            duracion = pista.duracion * 100.0 / sesion.ajustes.velocidad
            detalle = "   ".join(p for p in (
                autor, f"{duracion / 60:.0f} min" if duracion >= 90
                else f"{duracion:.0f} s") if p)
            self._texto(_recortar(detalle, self.fuente_chica, ancho - 90),
                        (fila.x + 16, fila.y + 32), self.fuente_chica,
                        TEXTO_TENUE)
            if pista.letra:
                self._insignia("karaoke", fila.right - 12, fila.centery,
                               ACENTO if elegida else TEXTO_TENUE)
            y += ALTO_FILA_MENU
        if primero > 0:
            self._derecha(f"{primero} mas arriba", FICHA_X - 24, MENU_Y - 18,
                          self.fuente_chica, TEXTO_TENUE)
        if ultimo < len(indices):
            self._derecha(f"{len(indices) - ultimo} mas abajo", FICHA_X - 24,
                          y - 4, self.fuente_chica, TEXTO_TENUE)

    def _insignia(self, texto, derecha, centro_y, color):
        superficie = self.fuente_cuerda.render(texto, True, color)
        caja = pygame.Rect(0, 0, superficie.get_width() + 14, 20)
        caja.midright = (derecha, centro_y)
        pygame.draw.rect(self.pantalla, color, caja, width=1, border_radius=10)
        self.pantalla.blit(superficie, superficie.get_rect(center=caja.center))

    def _ficha(self, sesion):
        """Lo que trae la pista elegida, en el panel de la derecha."""
        pista = sesion.pista_actual
        caja = pygame.Rect(FICHA_X, MENU_Y, self.ancho - MENU_X - FICHA_X,
                           self.alto - MENU_Y - 60)
        pygame.draw.rect(self.pantalla, PANEL, caja, border_radius=12)
        x, y, ancho = caja.x + 20, caja.y + 18, caja.width - 40
        nombre, autor = _nombre_y_autor(pista.titulo)
        for renglon in _envolver(nombre, self.fuente_titulo, ancho)[:2]:
            self._texto(renglon, (x, y), self.fuente_titulo)
            y += 38
        if autor:
            self._texto(_recortar(autor, self.fuente, ancho), (x, y),
                        self.fuente, TEXTO_TENUE)
            y += 30
        y += 10

        acordes = list(dict.fromkeys(e.nombre for e in pista.eventos
                                     if e.tipo == "acorde"))
        notas = sum(1 for e in pista.eventos if e.tipo == "nota")
        if acordes:
            self._texto("Acordes", (x, y), self.fuente_chica, TEXTO_TENUE)
            y += 22
            x_chip = x
            for nombre in acordes:
                superficie = self.fuente.render(nombre, True, TEXTO)
                chip = pygame.Rect(x_chip, y, superficie.get_width() + 18, 28)
                if chip.right > caja.right - 20:
                    x_chip, y = x, y + 34
                    chip.topleft = (x_chip, y)
                if y > caja.bottom - 110:
                    break
                pygame.draw.rect(self.pantalla, _oscurecer(COLOR_ACORDE, 0.22),
                                 chip, border_radius=8)
                self.pantalla.blit(superficie,
                                   superficie.get_rect(center=chip.center))
                x_chip = chip.right + 8
            y += 44
        partes = [f"{pista.bpm:.0f} bpm", _duracion(pista.duracion)]
        if notas:
            partes.insert(0, _plural(notas, "nota"))
        if acordes:
            cambios = sum(1 for e in pista.eventos if e.tipo == "acorde")
            partes.insert(0, _plural(cambios, "acorde"))
        self._texto("   ".join(partes), (x, y), self.fuente_chica, TEXTO)
        y += 26
        if pista.grupo == "Canciones":
            self._texto("Karaoke: si" if pista.letra else
                        "Sin letra: python3 bajar_letras.py", (x, y),
                        self.fuente_chica, VERDE if pista.letra else TEXTO_TENUE)
        if sesion.marca is not None:
            self._centrado(f"Tu mejor marca asi: {_texto_marca(sesion)}",
                           caja.centerx, caja.bottom - 60, self.fuente_chica,
                           VERDE)
        self._centrado("Enter para tocar", caja.centerx, caja.bottom - 34,
                       self.fuente, ACENTO)

    def _ajustes(self, sesion):
        self._texto("Ajustes", (MARGEN_LATERAL, 50), self.fuente_titulo)
        self._texto("Arriba y abajo eligen, izquierda y derecha cambian. Se "
                    "guardan solos. Esc vuelve al menu.",
                    (MARGEN_LATERAL, 98), self.fuente_chica, TEXTO_TENUE)
        y = 140
        derecha = self.ancho - MARGEN_LATERAL
        for indice, fila in enumerate(FILAS):
            elegida = indice == sesion.fila_ajuste
            valor = fila.texto(getattr(sesion.ajustes, fila.campo))
            if elegida:
                rect = pygame.Rect(MARGEN_LATERAL - 20, y - 9,
                                   self.ancho - 2 * MARGEN_LATERAL + 40, 36)
                pygame.draw.rect(self.pantalla, PANEL, rect, border_radius=8)
                pygame.draw.rect(self.pantalla, ACENTO, rect, width=2,
                                 border_radius=8)
                valor = f"<   {valor}   >"
            self._texto(fila.titulo, (MARGEN_LATERAL, y), self.fuente,
                        TEXTO if elegida else TEXTO_TENUE)
            self._derecha(valor, derecha, y, self.fuente,
                          ACENTO if elegida else TEXTO)
            y += ALTO_FILA_AJUSTE

        fila = FILAS[sesion.fila_ajuste]
        y += 6
        for linea in _envolver(fila.ayuda, self.fuente_chica,
                               derecha - MARGEN_LATERAL):
            self._texto(linea, (MARGEN_LATERAL, y), self.fuente_chica)
            y += 22
        por_defecto = fila.texto(getattr(POR_DEFECTO, fila.campo))
        self._texto(f"Por defecto: {por_defecto}", (MARGEN_LATERAL, y + 4),
                    self.fuente_chica, TEXTO_TENUE)

    def _calibracion(self, sesion):
        escucha = sesion.escucha
        self._texto("Calibracion", (MARGEN_LATERAL, 50), self.fuente_titulo)
        self._texto("Toca y mira que escucha. S mide el ruido de la sala, "
                    "Esc vuelve al menu.",
                    (MARGEN_LATERAL, 98), self.fuente_chica, TEXTO_TENUE)
        self._medidor(escucha, sesion.ajustes.umbral_ruido, 132)
        self._afinador(escucha, sesion.ajustes.tolerancia_cents, 200)
        self._cuerdas_al_aire(escucha, sesion.ajustes.tolerancia_cents, 300)
        self._golpe_oido(escucha, 392)
        self._medicion(sesion, 456)

    def _medidor(self, escucha, umbral, y):
        """Nivel de entrada en vivo, con la puerta de ruido marcada."""
        izquierda = MARGEN_LATERAL
        ancho = self.ancho - 2 * MARGEN_LATERAL
        self._texto("Nivel del microfono", (izquierda, y), self.fuente_chica,
                    TEXTO_TENUE)
        self._derecha(f"{escucha.nivel:.4f}   puerta {umbral:.4f}",
                      izquierda + ancho, y, self.fuente_chica, TEXTO_TENUE)
        barra = pygame.Rect(izquierda, y + 24, ancho, 18)
        pygame.draw.rect(self.pantalla, PANEL, barra, border_radius=4)
        lleno = int(ancho * posicion_nivel(escucha.nivel))
        if lleno:
            pygame.draw.rect(self.pantalla,
                             TEXTO_TENUE if escucha.silencio else VERDE,
                             pygame.Rect(izquierda, y + 24, lleno, 18),
                             border_radius=4)
        x_puerta = izquierda + ancho * posicion_nivel(umbral)
        pygame.draw.line(self.pantalla, AMBAR, (x_puerta, y + 18),
                         (x_puerta, y + 48), 3)

    def _afinador(self, escucha, tolerancia_cents, y):
        izquierda = MARGEN_LATERAL
        afinador = escucha.afinador
        if afinador is None:
            texto = ("silencio: el nivel no pasa la puerta" if escucha.silencio
                     else "suena algo, pero sin una nota clara")
            self._texto(texto, (izquierda, y + 20), self.fuente, TEXTO_TENUE)
            return
        color = _color_afinacion(afinador.cents, tolerancia_cents)
        self._texto(afinador.nombre, (izquierda, y + 6), self.fuente_titulo,
                    color)
        detalle = f"{afinador.cents:+.0f} cents   {afinador.f0:.1f} Hz"
        if afinador.cuerda is not None:
            detalle += f"   {afinador.cuerda}a al aire"
        self._texto(detalle, (izquierda, y + 52), self.fuente_chica,
                    TEXTO_TENUE)
        # Escala de +-50 cents con la aguja en lo que suena.
        centro = self.ancho - MARGEN_LATERAL - ANCHO_AFINADOR / 2
        medio = ANCHO_AFINADOR / 2
        pygame.draw.line(self.pantalla, PANEL, (centro - medio, y + 30),
                         (centro + medio, y + 30), 6)
        pygame.draw.line(self.pantalla, TEXTO_TENUE, (centro, y + 14),
                         (centro, y + 46), 2)
        x = centro + medio * max(-1.0, min(afinador.cents / 50.0, 1.0))
        pygame.draw.circle(self.pantalla, color, (int(x), y + 30), 9)
        self._centrado("-50", centro - medio, y + 46, self.fuente_cuerda,
                       TEXTO_TENUE)
        self._centrado("+50", centro + medio, y + 46, self.fuente_cuerda,
                       TEXTO_TENUE)

    def _cuerdas_al_aire(self, escucha, tolerancia_cents, y):
        """La ultima lectura de cada cuerda al aire, de la 6a a la 1a."""
        self._texto("Cuerdas al aire: toca cada una y mira si la reconoce",
                    (MARGEN_LATERAL, y), self.fuente_chica, TEXTO_TENUE)
        ancho = (self.ancho - 2 * MARGEN_LATERAL) / len(escucha.cuerdas)
        for indice, lectura in enumerate(escucha.cuerdas):
            x = MARGEN_LATERAL + ancho * indice
            caja = pygame.Rect(x + 4, y + 26, ancho - 8, 54)
            pygame.draw.rect(self.pantalla, PANEL, caja, border_radius=6)
            if lectura.sonando:
                pygame.draw.rect(self.pantalla, ACENTO, caja, width=2,
                                 border_radius=6)
            centro = caja.centerx
            self._centrado(f"{lectura.cuerda}a  {lectura.nombre}", centro,
                           y + 32, self.fuente_chica, TEXTO)
            if lectura.cents is None:
                self._centrado("--", centro, y + 54, self.fuente_chica,
                               TEXTO_TENUE)
            else:
                self._centrado(f"{lectura.cents:+.0f} c", centro, y + 54,
                               self.fuente_chica,
                               _color_afinacion(lectura.cents,
                                                tolerancia_cents))

    def _golpe_oido(self, escucha, y):
        golpe = escucha.golpe
        if golpe is None:
            texto, detalle = "Todavia no se oyo ningun golpe", None
        elif golpe.nota is not None:
            texto, detalle = f"Ultimo golpe: la nota {golpe.nota}", None
        else:
            texto = (f"Ultimo rasgueo: se parece a {golpe.acorde}   "
                     f"(similitud {golpe.similitud:.2f})")
            suenan = golpe.total - len(golpe.faltan)
            detalle = (f"suenan las {golpe.total} notas" if not golpe.faltan
                       else f"suenan {suenan} de {golpe.total}, falta "
                            + ", ".join(golpe.faltan))
        self._texto(texto, (MARGEN_LATERAL, y), self.fuente,
                    TEXTO if golpe else TEXTO_TENUE)
        if detalle:
            self._texto(detalle, (MARGEN_LATERAL, y + 28), self.fuente_chica,
                        TEXTO_TENUE)

    def _medicion(self, sesion, y):
        """La medicion del ruido de sala: como va, o lo que sugirio."""
        escucha = sesion.escucha
        medicion = escucha.medicion
        if medicion is not None:
            if medicion.etapa == GUITARRA:
                texto = "Ahora toca cuerdas al aire, una tras otra"
            else:
                texto = "Silencio: apoya la guitarra y no toques nada"
            self._texto(f"{texto}   {math.ceil(max(medicion.restante, 0))} s",
                        (MARGEN_LATERAL, y), self.fuente, AMBAR)
            return
        puerta = escucha.puerta
        if puerta is None:
            self._texto("S mide la sala: 3 s de silencio y 5 s tocando, y "
                        "sugiere una puerta de ruido.",
                        (MARGEN_LATERAL, y), self.fuente_chica, TEXTO_TENUE)
            return
        estado = ("Ya es la que se usa." if sesion.puerta_aplicada
                  else "Enter la usa y la guarda.")
        self._texto(f"Puerta sugerida {puerta.umbral:.4f}: la guitarra sube "
                    f"{puerta.separacion_nivel:.1f}x sobre el ruido. {estado}",
                    (MARGEN_LATERAL, y), self.fuente_chica,
                    TEXTO if sesion.puerta_aplicada else ACENTO)
        y += 26
        for aviso in puerta.avisos:
            for linea in _envolver(aviso, self.fuente_chica,
                                   self.ancho - 2 * MARGEN_LATERAL):
                self._texto(linea, (MARGEN_LATERAL, y), self.fuente_chica,
                            AMBAR)
                y += 22

    def _pistas_visibles(self):
        """Cuantas filas del menu entran, dejando lugar para el aviso de abajo."""
        return max(1, (self.alto - MENU_Y - 60) // ALTO_FILA_MENU)

    def _juego(self, sesion):
        pista = sesion.pista_actual
        self._carriles(sesion)
        self._linea_de_golpe()
        self._golpes(sesion)
        self._notas(sesion)
        self._avisos(sesion)
        self._cabecera(sesion)
        self._diagrama(sesion)
        self._espera(sesion)
        self._letra(sesion)
        self._pie(sesion)
        if sesion.pausada:
            self._pausa(sesion)

    def _pausa(self, sesion):
        """Cartel sobre el mastil: en pausa, o la cuenta para seguir."""
        caja = pygame.Rect(0, 0, 440, 120)
        caja.center = (self.ancho // 2, (CABECERA + self.y_linea) // 2)
        pygame.draw.rect(self.pantalla, PANEL, caja, border_radius=12)
        pygame.draw.rect(self.pantalla, ACENTO, caja, width=2, border_radius=12)
        if sesion.regreso_s is None:
            titulo, ayuda = "Pausa", "P sigue   R empieza de nuevo   Esc menu"
        else:
            titulo = f"Sigue en {math.ceil(sesion.regreso_s)}"
            ayuda = "Pon las manos en la guitarra"
        self._centrado(titulo, caja.centerx, caja.y + 24, self.fuente_titulo)
        self._centrado(ayuda, caja.centerx, caja.y + 76, self.fuente_chica,
                       TEXTO_TENUE)

    def _carriles(self, sesion):
        """La pista por donde bajan las notas: un mastil visto de frente.

        Cada carril es una cuerda, mas gruesa la 6a que la 1a, y las lineas
        de pulso cruzan el mastil para que se vea venir el ritmo.
        """
        pista = sesion.pista_actual
        izquierda = MARGEN_LATERAL - 30
        mastil = pygame.Rect(izquierda, CABECERA, self.ancho - 2 * izquierda,
                             self.y_linea - CABECERA)
        pygame.draw.rect(self.pantalla, COLOR_MASTIL, mastil)

        por_pulso = 60.0 / pista.bpm
        desde = max(0, math.ceil(sesion.t_pista / por_pulso))
        hasta = math.floor((sesion.t_pista + sesion.ventana_vista_s) / por_pulso)
        for pulso in range(desde, hasta + 1):
            y = self.y_de(pulso * por_pulso - sesion.t_pista,
                          sesion.ventana_vista_s)
            pygame.draw.line(self.pantalla, COLOR_PULSO, (mastil.left, y),
                             (mastil.right, y), 1)

        for carril in range(1, CUERDAS + 1):
            x = self.x_carril(carril)
            color = COLORES_CUERDA[indice_carril(carril)]
            pygame.draw.line(self.pantalla, _oscurecer(color, 0.6),
                             (x, CABECERA), (x, self.y_linea),
                             1 + (carril > 2) + (carril > 4))
            etiqueta = f"{carril}a  {nombre_midi(pista.afinacion[CUERDAS - carril])}"
            self._centrado(etiqueta, x, self.y_linea + 22, self.fuente_chica,
                           _oscurecer(color, 0.75))

    def _etiqueta(self, evento, afinacion):
        """Que decir sobre la nota que baja.

        Por defecto la digitacion y no el nombre: para quien recien empieza,
        "6a 0" es una instruccion y "E2" no dice que hacer con las manos.
        """
        if evento.tipo == "acorde":
            # Solo el nombre: como se arma la mano lo cuenta el diagrama del
            # costado, que se lee mucho mejor que "x02210" sobre una barra
            # que esta bajando.
            return evento.nombre
        if self.etiquetas == ETIQUETA_NOTAS:
            return nombre_midi(evento.midi)
        digitacion = digitacion_de_nota(evento.midi, afinacion, evento.cuerda,
                                        evento.traste)
        if digitacion is None:
            return nombre_midi(evento.midi)
        cuerda, traste = digitacion
        return f"{cuerda}a  {traste}"

    def _notas(self, sesion):
        afinacion = sesion.pista_actual.afinacion
        for vista in sesion.notas_en_vista():
            if not vista.carriles:
                continue
            y = self.y_de(vista.restante, sesion.ventana_vista_s)
            izquierda = self.x_carril(max(vista.carriles)) - self.ancho_carril * 0.38
            derecha = self.x_carril(min(vista.carriles)) + self.ancho_carril * 0.38
            rect = pygame.Rect(izquierda, y - ALTO_NOTA / 2,
                               derecha - izquierda, ALTO_NOTA)

            base = (COLOR_ACORDE if vista.evento.tipo == "acorde"
                    else COLORES_CUERDA[indice_carril(vista.carriles[0])])
            if vista.estado == ACERTADA:
                relleno, borde = _oscurecer(VERDE, 0.45), VERDE
            elif vista.estado == FALLADA:
                relleno, borde = _oscurecer(ROJO, 0.4), ROJO
            else:
                relleno, borde = _oscurecer(base, 0.55), base

            pygame.draw.rect(self.pantalla, relleno, rect, border_radius=6)
            pygame.draw.rect(self.pantalla, borde, rect, width=2,
                             border_radius=6)
            digitacion = (None if vista.evento.tipo == "acorde"
                          or self.etiquetas == ETIQUETA_NOTAS
                          else digitacion_de_nota(vista.evento.midi, afinacion,
                                                  vista.evento.cuerda,
                                                  vista.evento.traste))
            if digitacion is None:
                self._en_el_centro(self._etiqueta(vista.evento, afinacion),
                                   rect.center, self.fuente_nota)
            else:
                self._digitacion(rect, *digitacion)

    def _digitacion(self, rect, cuerda, traste):
        """Escribe la cuerda chica y el traste grande, centrados en la nota.

        El traste va destacado porque es la instruccion: en que carril esta
        la nota ya dice la cuerda, pero el traste no se deduce de nada.
        """
        texto_cuerda = self.fuente_cuerda.render(f"{cuerda}a", True, TEXTO_TENUE)
        texto_traste = self.fuente_traste.render(str(traste), True, TEXTO)
        separacion = 5
        total = texto_cuerda.get_width() + separacion + texto_traste.get_width()
        x = rect.centerx - total / 2
        self.pantalla.blit(
            texto_cuerda,
            texto_cuerda.get_rect(midleft=(x, rect.centery + 1)))
        self.pantalla.blit(
            texto_traste,
            texto_traste.get_rect(
                midleft=(x + texto_cuerda.get_width() + separacion,
                         rect.centery)))

    def _linea_de_golpe(self):
        """Caja de acierto: la nota la llena justo cuando hay que tocarla.

        Sobre cada cuerda va un aro de su color, donde cae la nota.
        """
        y = self.y_linea
        izquierda = MARGEN_LATERAL - 30
        ancho = self.ancho - 2 * izquierda
        caja = pygame.Rect(izquierda, y - ALTO_CAJA / 2, ancho, ALTO_CAJA)
        pygame.draw.rect(self.pantalla, _oscurecer(LINEA_GOLPE, 0.10), caja,
                         border_radius=8)
        pygame.draw.rect(self.pantalla, _oscurecer(LINEA_GOLPE, 0.7), caja,
                         width=2, border_radius=8)
        for carril in range(1, CUERDAS + 1):
            color = COLORES_CUERDA[indice_carril(carril)]
            pygame.draw.circle(self.pantalla, _oscurecer(color, 0.7),
                               (int(self.x_carril(carril)), y), 9, width=2)

    def _golpes(self, sesion):
        """Columna del rasgueo: flechas abajo y arriba, acentos y apagados.

        Las marcas de pulso dejan ver las pausas: un pulso o medio pulso sin
        flecha es un "-" del rasgueo, donde no hay que rasguear.
        """
        pista = sesion.pista_actual
        if not any(getattr(e, "golpe", None) for e in pista.eventos):
            return
        x = X_GOLPES
        caja = pygame.Rect(x - ANCHO_CAJA_GOLPES / 2, self.y_linea - ALTO_CAJA / 2,
                           ANCHO_CAJA_GOLPES, ALTO_CAJA)
        pygame.draw.rect(self.pantalla, _oscurecer(LINEA_GOLPE, 0.12), caja,
                         border_radius=8)
        pygame.draw.rect(self.pantalla, LINEA_GOLPE, caja, width=2,
                         border_radius=8)

        por_pulso = 60.0 / pista.bpm
        desde = max(0, math.ceil((sesion.t_pista - MARGEN_SALIDA_S) / por_pulso))
        hasta = math.floor((sesion.t_pista + sesion.ventana_vista_s) / por_pulso)
        for pulso in range(desde, hasta + 1):
            if pulso * por_pulso > pista.duracion:
                break
            y = self.y_de(pulso * por_pulso - sesion.t_pista,
                          sesion.ventana_vista_s)
            pygame.draw.line(self.pantalla, _oscurecer(TEXTO_TENUE, 0.6),
                             (x - 18, y), (x + 18, y), 1)

        for vista in sesion.golpes_en_vista():
            if vista.estado == ACERTADA:
                color = VERDE
            elif vista.estado == FALLADA:
                # Apagado y no rojo pleno: un golpe perdido no es un fallo.
                color = _oscurecer(ROJO, 0.6)
            else:
                color = TEXTO
            self._flecha(vista.golpe, x,
                         self.y_de(vista.restante, sesion.ventana_vista_s),
                         color)

    def _flecha(self, golpe, x, y, color):
        """Un golpe centrado en (x, y): flecha abajo o arriba, o una x."""
        medio = MEDIO_FLECHA_ACENTO if golpe.endswith(">") else MEDIO_FLECHA
        if golpe in GOLPES_APAGADOS:
            pygame.draw.line(self.pantalla, color, (x - medio, y - medio),
                             (x + medio, y + medio), 3)
            pygame.draw.line(self.pantalla, color, (x - medio, y + medio),
                             (x + medio, y - medio), 3)
            return
        sentido = -1 if golpe.startswith("U") else 1     # 1 = hacia abajo
        pygame.draw.line(self.pantalla, color, (x, y - sentido * medio),
                         (x, y), 4)
        pygame.draw.polygon(self.pantalla, color, [
            (x - medio, y), (x + medio, y), (x, y + sentido * medio)])

    def _avisos(self, sesion):
        colores = {ACIERTO: VERDE, FALLO: ROJO, EXTRA: AMBAR, INTENTO: AMBAR}
        # Uno por carril, el mas nuevo: dos textos en el mismo lugar se
        # pisan y no se lee ninguno.
        ultimos = {aviso.carril: aviso for aviso in sesion.avisos_vigentes()}
        for aviso in ultimos.values():
            color = colores.get(aviso.tipo, TEXTO)
            x = self.x_carril(aviso.carril)
            self._centrado(aviso.texto, x, self.y_linea + 48,
                           self.fuente_chica, color)
            # Un acierto deja una onda en cada cuerda que sono.
            edad = sesion.t_pista - aviso.t_pista
            if aviso.tipo == ACIERTO and 0 <= edad < DURACION_ONDA_S:
                avance = edad / DURACION_ONDA_S
                for carril in aviso.carriles or (aviso.carril,):
                    pygame.draw.circle(self.pantalla,
                                       _oscurecer(VERDE, 1.0 - avance),
                                       (int(self.x_carril(carril)),
                                        self.y_linea),
                                       int(10 + 26 * avance), width=3)

    def _cabecera(self, sesion):
        pista = sesion.pista_actual
        resumen = sesion.resumen
        # El titulo se recorta para no pisar el marcador de pulso del centro.
        ancho_titulo = self.ancho // 2 - (MARGEN_LATERAL - 30) - 70
        self._texto(_recortar(pista.titulo, self.fuente, ancho_titulo),
                    (MARGEN_LATERAL - 30, 24), self.fuente)
        self._texto(f"{sesion.puntaje}", (MARGEN_LATERAL - 30, 54),
                    self.fuente_titulo, ACENTO)

        derecha = self.ancho - MARGEN_LATERAL + 30
        self._derecha(f"racha {resumen.racha}   maxima {resumen.racha_maxima}",
                      derecha, 30, self.fuente_chica, TEXTO_TENUE)
        self._derecha(f"{resumen.aciertos} de {resumen.total}",
                      derecha, 54, self.fuente, TEXTO)
        if resumen.fallos or resumen.extras:
            self._derecha(f"{_plural(resumen.fallos, 'fallo')}   "
                          f"{resumen.extras} de mas",
                          derecha, 78, self.fuente_chica, TEXTO_TENUE)

        # Marcador de pulso: late con el compas para orientar el ritmo. Es
        # visual y no sonoro a proposito: un clic por los parlantes lo
        # captaria el microfono y el detector lo contaria como notas.
        pulso = pista.pulso(max(sesion.t_pista, 0.0))
        fraccion = pulso - int(pulso)
        radio = 9 if fraccion < 0.2 else 5
        color = ACENTO if fraccion < 0.2 else _oscurecer(ACENTO, 0.4)
        pygame.draw.circle(self.pantalla, color, (self.ancho // 2, 40), radio)
        self._centrado(f"pulso {int(pulso) + 1}", self.ancho // 2, 56,
                       self.fuente_chica, TEXTO_TENUE)

    def _diagrama(self, sesion):
        """Diagrama del acorde que viene, en el hueco de la derecha.

        Para rasguear, una grilla con los dedos se lee de un golpe; un texto
        como "x02210" sobre la barra que baja hay que descifrarlo. Las notas
        sueltas no lo necesitan: ya traen cuerda y traste encima.

        Si la pista trae la posicion (las de canciones.json) se dibuja esa,
        con los dedos y la cejilla; si no, la que calcula la geometria.
        """
        evento = sesion.acorde_a_la_vista()
        if evento is None:
            return

        pista = sesion.pista_actual
        if evento.forma is not None:
            trastes = evento.forma.trastes
            dedos = evento.forma.dedos
            cejillas = evento.forma.cejillas
        else:
            trastes = digitacion_de_acorde(evento.notas, pista.afinacion)
            dedos, cejillas = (None,) * CUERDAS, ()
        if all(traste is None for traste in trastes):
            # Sin digitacion posible es mejor no dibujar nada que dibujar una
            # grilla vacia, que se leeria como "no se toca ninguna cuerda".
            return
        ancho = DIAGRAMA_PASO * (DIAGRAMA_CUERDAS - 1)
        x0 = self.ancho - MARGEN_LATERAL + (MARGEN_LATERAL - ancho) / 2
        y0 = DIAGRAMA_Y

        # Si el acorde no es de posicion abierta, la grilla arranca en el
        # traste mas bajo que se pisa y se indica cual es.
        pisados = [t for t in trastes if t]
        primero = 1
        if pisados and max(pisados) > DIAGRAMA_FILAS:
            primero = min(pisados)

        self._centrado(evento.nombre, x0 + ancho / 2, y0 - 54, self.fuente)

        # Cuerdas al aire y silenciadas, arriba de la grilla.
        for indice, traste in enumerate(trastes):
            if traste is None:
                marca, color = "x", TEXTO_TENUE
            elif traste == 0:
                marca, color = "o", TEXTO
            else:
                continue
            self._centrado(marca, x0 + indice * DIAGRAMA_PASO, y0 - 22,
                           self.fuente_chica, color)

        alto = DIAGRAMA_ALTO_FILA * DIAGRAMA_FILAS
        for indice in range(DIAGRAMA_CUERDAS):
            x = x0 + indice * DIAGRAMA_PASO
            pygame.draw.line(self.pantalla, TEXTO_TENUE, (x, y0),
                             (x, y0 + alto), 1)
        for fila in range(DIAGRAMA_FILAS + 1):
            y = y0 + fila * DIAGRAMA_ALTO_FILA
            # La cejuela es gruesa y solo existe en posicion abierta. Con
            # capo, esa linea es el capo: los trastes se cuentan desde ahi.
            grosor = 4 if (fila == 0 and primero == 1) else 1
            pygame.draw.line(self.pantalla, TEXTO if grosor > 1 else TEXTO_TENUE,
                             (x0, y), (x0 + ancho, y), grosor)
        if primero > 1:
            self._texto(f"{primero}fr", (x0 + ancho + 6, y0 - 6),
                        self.fuente_chica, TEXTO_TENUE)

        def centro_de(indice, traste):
            return (int(x0 + indice * DIAGRAMA_PASO),
                    int(y0 + (traste - primero + 0.5) * DIAGRAMA_ALTO_FILA))

        # La cejilla es una barra sobre las cuerdas que cubre; las cuerdas que
        # pisa solo ella no llevan punto propio.
        cubiertas = set()
        for cejilla in cejillas:
            if not 0 <= cejilla.traste - primero < DIAGRAMA_FILAS:
                continue
            izquierda = centro_de(CUERDAS - cejilla.hasta, cejilla.traste)
            derecha = centro_de(CUERDAS - cejilla.desde, cejilla.traste)
            barra = pygame.Rect(izquierda[0] - DIAGRAMA_RADIO,
                                izquierda[1] - DIAGRAMA_RADIO,
                                derecha[0] - izquierda[0] + 2 * DIAGRAMA_RADIO,
                                2 * DIAGRAMA_RADIO)
            pygame.draw.rect(self.pantalla, ACENTO, barra,
                             border_radius=DIAGRAMA_RADIO)
            if cejilla.dedo:
                self._en_el_centro(str(cejilla.dedo), izquierda,
                                   self.fuente_cuerda, FONDO)
            for cuerda in range(cejilla.desde, cejilla.hasta + 1):
                cubiertas.add((CUERDAS - cuerda, cejilla.traste))

        for indice, traste in enumerate(trastes):
            if not traste or not 0 <= traste - primero < DIAGRAMA_FILAS:
                continue
            if (indice, traste) in cubiertas and not dedos[indice]:
                continue
            centro = centro_de(indice, traste)
            pygame.draw.circle(self.pantalla, ACENTO, centro, DIAGRAMA_RADIO)
            if dedos[indice]:
                self._en_el_centro(str(dedos[indice]), centro,
                                   self.fuente_cuerda, FONDO)

        y = y0 + alto + 12
        self._centrado(tablatura(trastes), x0 + ancho / 2, y,
                       self.fuente_chica, TEXTO_TENUE)
        if pista.capo:
            y += 22
            self._centrado(f"capo en el {pista.capo}", x0 + ancho / 2, y,
                           self.fuente_chica, AMBAR)

        siguiente = sesion.acorde_siguiente()
        if siguiente is not None:
            y += 34
            self._centrado("sigue", x0 + ancho / 2, y, self.fuente_chica,
                           TEXTO_TENUE)
            self._centrado(siguiente.nombre, x0 + ancho / 2, y + 18,
                           self.fuente)

    def _espera(self, sesion):
        """En el modo espera, que es lo que la pista esta esperando."""
        evento = sesion.esperando
        if evento is None:
            return
        texto = "Toca " + self._etiqueta(evento, sesion.pista_actual.afinacion)
        self._centrado(texto, self.ancho // 2, self.y_linea - 64,
                       self.fuente, AMBAR)
        if sesion.espera_s:
            restante = max(sesion.espera_s - sesion.esperado_s, 0.0)
            self._centrado(f"se salta en {restante:.0f} s", self.ancho // 2,
                           self.y_linea - 38, self.fuente_chica, TEXTO_TENUE)

    def _letra(self, sesion):
        """Karaoke: la linea que se canta y, debajo, la que viene."""
        letra = sesion.pista_actual.letra
        if not letra:
            return
        actual, cantados, siguiente = momento(letra, sesion.t_pista)
        y = self.y_linea + Y_LETRA
        if actual is not None:
            cantado = self.fuente.render(actual.texto[:cantados], True, ACENTO)
            resto = self.fuente.render(actual.texto[cantados:], True, TEXTO)
            x = (self.ancho - cantado.get_width() - resto.get_width()) / 2
            self.pantalla.blit(cantado, (x, y))
            self.pantalla.blit(resto, (x + cantado.get_width(), y))
        if siguiente is not None:
            self._centrado(siguiente.texto, self.ancho // 2, y + 20,
                           self.fuente_nota, TEXTO_TENUE)

    def _pie(self, sesion):
        y = self.alto - 26
        ancho_barra = self.ancho - 2 * (MARGEN_LATERAL - 30)
        fondo = pygame.Rect(MARGEN_LATERAL - 30, y, ancho_barra, 6)
        pygame.draw.rect(self.pantalla, PANEL, fondo, border_radius=3)
        avance = pygame.Rect(fondo.left, y, ancho_barra * sesion.progreso, 6)
        pygame.draw.rect(self.pantalla, ACENTO, avance, border_radius=3)
        if sesion.t_pista < 0:
            self._centrado(f"empieza en {-sesion.t_pista:.1f} s",
                           self.ancho // 2, self.y_linea - 60, self.fuente,
                           TEXTO_TENUE)
            self._centrado("P pausa   Esc menu", self.ancho // 2,
                           self.y_linea - 36, self.fuente_chica, TEXTO_TENUE)

    def _resultados(self, sesion):
        resumen = sesion.resumen
        self._texto("Resultados", (MARGEN_LATERAL, 50), self.fuente_titulo)
        parte = ", solo la parte dificil" if sesion.repasando else ""
        self._texto(f"{sesion.pista_actual.titulo}   (modo {sesion.modo}{parte})",
                    (MARGEN_LATERAL, 98), self.fuente_chica, TEXTO_TENUE)
        if sesion.nueva_marca:
            self._derecha("Nueva marca", self.ancho - MARGEN_LATERAL, 58,
                          self.fuente, VERDE)
        elif sesion.marca is not None and not sesion.repasando:
            self._derecha(f"Tu marca: {_texto_marca(sesion)}",
                          self.ancho - MARGEN_LATERAL, 58, self.fuente_chica,
                          TEXTO_TENUE)
        costo = sesion.lo_que_mas_costo
        if costo:
            self._texto("Lo que mas costo: " + ",  ".join(
                f"{nombre} ({_texto_costo(sesion, valor)})"
                for nombre, valor in costo),
                (MARGEN_LATERAL, 124), self.fuente_chica, AMBAR)

        precision = (100.0 * resumen.aciertos / resumen.total
                     if resumen.total else 0.0)
        filas = [
            ("Puntaje", f"{sesion.puntaje}"),
            ("Aciertos", f"{resumen.aciertos} de {resumen.total}"
                         f"   ({precision:.0f}%)"),
        ]
        if resumen.golpes_total:
            # Aparte de los aciertos: un golpe se juzga solo por el tiempo, y
            # perderlo no es un fallo.
            filas.append(("Golpes a tiempo",
                          f"{resumen.golpes_a_tiempo} de {resumen.golpes_total}"))
        filas += [
            ("Fallos", f"{resumen.fallos}"),
            ("Notas de mas", _texto_extras(resumen)),
        ]
        if resumen.intentos:
            # Aparte de las de mas: es lo que sono con la pista detenida
            # mientras se buscaba el acorde, y no es un error (ver INTENTO).
            filas.append(("Intentos esperando", f"{resumen.intentos}"))
        filas += [
            ("Racha maxima", f"{resumen.racha_maxima}"),
        ]
        if sesion.modo == ESPERA:
            filas.append(("Tiempo de espera", f"{sesion.espera_total_s:.1f} s"))
        # Notas y rasgueos tienen sesgos distintos y se compensan por
        # separado, asi que se informan por separado. En el modo espera el
        # tiempo no se califica y no hay nada que informar.
        ritmo = sesion.modo != ESPERA
        if ritmo and resumen.aciertos_notas:
            filas.append(("Notas, en promedio",
                          _texto_tiempo(resumen.error_temporal_notas_s)))
        if ritmo and resumen.aciertos_acordes:
            filas.append(("Acordes, en promedio",
                          _texto_tiempo(resumen.error_temporal_acordes_s)))
        if resumen.aciertos_notas:
            filas.append(("Afinacion",
                          ("afinado" if abs(resumen.error_cents_medio) < 3 else
                           f"{abs(resumen.error_cents_medio):.0f} cents "
                           f"{'agudo' if resumen.error_cents_medio > 0 else 'grave'}")))

        y = 156
        for etiqueta, valor in filas:
            self._texto(etiqueta, (MARGEN_LATERAL, y), self.fuente_chica,
                        TEXTO_TENUE)
            self._texto(valor, (MARGEN_LATERAL + 220, y - 2), self.fuente)
            y += 38

        partes = []
        notas = sesion.desfase_sugerido_notas_ms if ritmo else None
        acordes = sesion.desfase_sugerido_acordes_ms if ritmo else None
        if notas is not None:
            partes.append(f"notas {notas:+d} ms")
        if acordes is not None:
            partes.append(f"acordes {acordes:+d} ms")
        if partes:
            self._texto("Hay un desfase sistematico. Para compensarlo: "
                        + ", ".join(partes),
                        (MARGEN_LATERAL, y + 12), self.fuente_chica, AMBAR)
            self._texto("Desfase puesto en los ajustes." if sesion.desfase_aplicado
                        else "D lo pone en los ajustes.",
                        (MARGEN_LATERAL, y + 36), self.fuente_chica, TEXTO)
            y += 48

        repaso = (", T para repasar la parte que mas costo"
                  if sesion.tramo_para_repasar else "")
        self._texto(f"Enter para volver al menu, R para repetir{repaso}",
                    (MARGEN_LATERAL, y + 20), self.fuente_chica, TEXTO_TENUE)

    # ---------------------------------------------------------------- texto

    def _texto(self, cadena, posicion, fuente, color=TEXTO):
        self.pantalla.blit(fuente.render(cadena, True, color), posicion)

    def _centrado(self, cadena, x, y, fuente, color=TEXTO):
        superficie = fuente.render(cadena, True, color)
        self.pantalla.blit(superficie, (x - superficie.get_width() / 2, y))

    def _derecha(self, cadena, x, y, fuente, color=TEXTO):
        superficie = fuente.render(cadena, True, color)
        self.pantalla.blit(superficie, (x - superficie.get_width(), y))

    def _en_el_centro(self, cadena, centro, fuente, color=TEXTO):
        """Centra en los dos ejes, sin ajustes a ojo."""
        superficie = fuente.render(cadena, True, color)
        rect = superficie.get_rect(center=centro)
        self.pantalla.blit(superficie, rect)


# Como se cuenta cada motivo de nota de mas: (singular, plural).
NOMBRES_MOTIVO = {
    SIN_ALTURA: ("no sono clara", "no sonaron claras"),
    AFINACION: ("desafinada", "desafinadas"),
    ACORDE_INCOMPLETO: ("acorde incompleto", "acordes incompletos"),
    SIN_EVENTO: ("fuera de lugar", "fuera de lugar"),
}


def _texto_extras(resumen):
    """'5  (3 no sonaron claras, 2 desafinadas)'.

    Sin el desglose el numero no dice que corregir: una nota apagada se
    arregla pisando mas fuerte y una desafinada afinando o soltando presion.
    """
    if not resumen.extras:
        return "0"
    detalle = sorted((resumen.extras_por_motivo or {}).items(),
                     key=lambda par: -par[1])
    partes = []
    for motivo, cantidad in detalle:
        singular, plural = NOMBRES_MOTIVO.get(motivo, (motivo, motivo))
        partes.append(f"{cantidad} {singular if cantidad == 1 else plural}")
    return f"{resumen.extras}   ({', '.join(partes)})"


def _texto_marca(sesion):
    """La marca con su unidad: aciertos en ritmo, espera en espera."""
    if sesion.modo == ESPERA:
        return f"{sesion.marca:.1f} s de espera"
    return f"{sesion.marca:.0f} % de aciertos"


def _texto_costo(sesion, valor):
    if sesion.modo == ESPERA:
        return f"{valor:.1f} s"
    return _plural(valor, "fallo")


def _texto_tiempo(error_s):
    ms = 1000 * error_s
    if abs(ms) < 5:
        return "clavado en tiempo"
    return f"{abs(ms):.0f} ms {'tarde' if ms > 0 else 'temprano'}"


def _nombre_y_autor(titulo):
    """("Beso", "Josean Log") de "Beso, de Josean Log"; sin autor, ""."""
    nombre, separador, autor = titulo.partition(", de ")
    return (nombre, autor) if separador else (titulo, "")


def _duracion(segundos):
    return f"{int(segundos // 60)}:{int(segundos % 60):02d}"


def _ventana_menu(total, seleccion, visibles):
    """(primero, ultimo) de las pistas a mostrar, con la elegida adentro.

    Mantiene la seleccion centrada cuando se puede y no deja huecos al final.
    """
    if total <= visibles:
        return 0, total
    primero = min(max(seleccion - visibles // 2, 0), total - visibles)
    return primero, primero + visibles


def _color_afinacion(cents, tolerancia_cents):
    """Verde afinada, ambar alcanza para el juego, rojo no alcanza."""
    if abs(cents) <= CENTS_AFINADA:
        return VERDE
    return AMBAR if abs(cents) <= tolerancia_cents else ROJO


def _envolver(cadena, fuente, ancho_maximo):
    """Parte un texto en renglones que entran en el ancho dado."""
    renglones, actual = [], ""
    for palabra in cadena.split():
        candidato = f"{actual} {palabra}".strip()
        if actual and fuente.size(candidato)[0] > ancho_maximo:
            renglones.append(actual)
            actual = palabra
        else:
            actual = candidato
    if actual:
        renglones.append(actual)
    return renglones


def _plural(cantidad, singular):
    return f"{cantidad} {singular}" + ("" if cantidad == 1 else "s")


def _recortar(cadena, fuente, ancho_maximo):
    """Acorta con puntos suspensivos si no entra en el ancho dado."""
    if fuente.size(cadena)[0] <= ancho_maximo:
        return cadena
    recortada = cadena
    while recortada and fuente.size(recortada + "...")[0] > ancho_maximo:
        recortada = recortada[:-1]
    return recortada.rstrip() + "..."


def _oscurecer(color, factor):
    """Mezcla un color con el fondo. factor 1.0 lo deja igual."""
    return tuple(int(FONDO[i] + (color[i] - FONDO[i]) * factor)
                 for i in range(3))
