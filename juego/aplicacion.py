"""Bucle principal: une captura de audio, analisis, sesion y render.

Reparto de hilos, que es la parte delicada:

- El callback de sounddevice corre en un hilo de tiempo real y solo copia el
  bloque a una cola. No analiza nada.
- Este bucle, en el hilo principal, drena la cola una vez por cuadro, pasa
  las muestras al analizador y le entrega los ataques a la sesion. Drenar no
  bloquea: si no hay audio nuevo, el cuadro se dibuja igual.

El reloj del juego es el del audio (segundos de audio consumidos) y no el de
pared. Asi un tiron del render no adelanta las notas ni corre las ventanas de
tolerancia. La contra es que si el microfono deja de entregar audio el juego
se congela, asi que eso se detecta y se avisa en pantalla.

Los ajustes se guardan en cuanto cambian, y la puerta de ruido pasa al
analizador en el mismo cuadro: en la calibracion se ve el efecto en vivo.
"""

import sys
import time

import pygame

from audio.analizador import SR, Analizador
from audio.captura import BLOQUE, Captura
from juego import marcas as formato_marcas
from juego.ajustes import ARCHIVO, guardar
from juego.render import ALTO, ANCHO, ETIQUETA_DIGITACION, Renderizador
from juego.sesion import (AJUSTES, CALIBRACION, ESPERA, JUGANDO, MENU,
                          RESULTADOS, Sesion)

FPS = 60
ESPERA_AVISO_AUDIO_S = 1.0     # sin audio nuevo por mas de esto, se avisa


def _manejar_teclado(evento, sesion, analizador):
    """Devuelve False si hay que cerrar el juego."""
    if sesion.estado == MENU and sesion.busqueda is not None:
        _manejar_busqueda(evento, sesion, analizador)
        return True

    if evento.key == pygame.K_ESCAPE:
        # Desde los resultados Esc cierra, como antes: se vuelve con Enter.
        if sesion.estado in (MENU, RESULTADOS):
            return False
        sesion.al_menu()
        return True

    if sesion.estado == MENU:
        if evento.key == pygame.K_UP:
            sesion.mover_seleccion(-1)
        elif evento.key == pygame.K_DOWN:
            sesion.mover_seleccion(1)
        elif evento.key == pygame.K_LEFT:
            sesion.cambiar_grupo(-1)
        elif evento.key in (pygame.K_RIGHT, pygame.K_TAB):
            sesion.cambiar_grupo(1)
        elif evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            sesion.empezar(analizador.t_actual)
        elif evento.key == pygame.K_m:
            sesion.cambiar_modo()
        elif evento.key == pygame.K_f:
            sesion.cambiar_dificultad()
        elif evento.key == pygame.K_v:
            sesion.bajar_velocidad()
        elif evento.key == pygame.K_a:
            sesion.abrir_ajustes()
        elif evento.key == pygame.K_c:
            sesion.abrir_calibracion()
        elif evento.key == pygame.K_b:
            sesion.buscar("")
    elif sesion.estado == AJUSTES:
        if evento.key == pygame.K_UP:
            sesion.mover_seleccion(-1)
        elif evento.key == pygame.K_DOWN:
            sesion.mover_seleccion(1)
        elif evento.key == pygame.K_LEFT:
            sesion.cambiar_ajuste(-1)
        elif evento.key == pygame.K_RIGHT:
            sesion.cambiar_ajuste(1)
        elif evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            sesion.al_menu()
    elif sesion.estado == CALIBRACION:
        if evento.key == pygame.K_s:
            sesion.medir_ruido()
        elif evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            sesion.aplicar_puerta()
    elif sesion.estado == JUGANDO:
        if evento.key in (pygame.K_p, pygame.K_SPACE):
            sesion.pausar(analizador.t_actual)
        elif evento.key == pygame.K_r and sesion.pausada:
            sesion.reintentar(analizador.t_actual)
    elif sesion.estado == RESULTADOS:
        if evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            sesion.al_menu()
        elif evento.key == pygame.K_r:
            sesion.reintentar(analizador.t_actual)
        elif evento.key == pygame.K_t:
            sesion.repasar(analizador.t_actual)
        elif evento.key == pygame.K_d:
            sesion.aplicar_desfase()
    return True


def _manejar_busqueda(evento, sesion, analizador):
    """Mientras se busca, las letras se escriben en vez de ser atajos."""
    if evento.key == pygame.K_ESCAPE:
        sesion.buscar(None)
    elif evento.key == pygame.K_UP:
        sesion.mover_seleccion(-1)
    elif evento.key == pygame.K_DOWN:
        sesion.mover_seleccion(1)
    elif evento.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
        if sesion.indices_en_lista():
            sesion.buscar(None)
            sesion.empezar(analizador.t_actual)
    elif evento.key == pygame.K_BACKSPACE:
        sesion.buscar(sesion.busqueda[:-1])
    elif evento.unicode.isprintable():
        sesion.buscar(sesion.busqueda + evento.unicode)


def ejecutar(pistas, ajustes, ruta_ajustes=ARCHIVO, dispositivo=None, sr=SR,
             ventana_vista_s=None, etiquetas=ETIQUETA_DIGITACION, modo=ESPERA,
             marcas=None, ruta_marcas=formato_marcas.ARCHIVO):
    analizador = Analizador(sr=sr, umbral_ruido=ajustes.umbral_ruido)

    argumentos = {}
    if ventana_vista_s is not None:
        argumentos["ventana_vista_s"] = ventana_vista_s
    sesion = Sesion(pistas, ajustes=ajustes, modo=modo, marcas=marcas,
                    **argumentos)
    guardados = sesion.ajustes
    marcas_guardadas = sesion.marcas

    pygame.init()
    pantalla = pygame.display.set_mode((ANCHO, ALTO))
    pygame.display.set_caption("Tutor de guitarra")
    reloj = pygame.time.Clock()
    renderizador = Renderizador(pantalla, etiquetas=etiquetas)

    try:
        with Captura(sr=sr, bloque=BLOQUE, dispositivo=dispositivo) as captura:
            t_ultimo_audio = time.monotonic()
            t_audio_previo = -1.0
            corriendo = True
            while corriendo:
                for evento in pygame.event.get():
                    if evento.type == pygame.QUIT:
                        corriendo = False
                    elif evento.type == pygame.KEYDOWN:
                        corriendo = _manejar_teclado(evento, sesion, analizador)

                ataques = []
                for bloque in captura.drenar():
                    ataques.extend(analizador.procesar(bloque))
                sesion.avanzar(analizador.t_actual, ataques,
                               analizador.ultimo_marco)

                if sesion.ajustes != guardados:
                    guardados = sesion.ajustes
                    analizador.umbral_ruido = guardados.umbral_ruido
                    _guardar(guardar, guardados, ruta_ajustes)
                if sesion.marcas is not marcas_guardadas:
                    marcas_guardadas = sesion.marcas
                    _guardar(formato_marcas.guardar, marcas_guardadas,
                             ruta_marcas)

                if analizador.t_actual > t_audio_previo:
                    t_audio_previo = analizador.t_actual
                    t_ultimo_audio = time.monotonic()
                silencio = time.monotonic() - t_ultimo_audio
                renderizador.aviso_sistema = (
                    f"sin audio del microfono desde hace {silencio:.0f} s"
                    if silencio > ESPERA_AVISO_AUDIO_S else None)

                renderizador.dibujar(sesion)
                pygame.display.flip()
                reloj.tick(FPS)
    finally:
        pygame.quit()

    return analizador, sesion


def _guardar(guardar_en, datos, ruta):
    """Guarda ajustes o marcas; si no se puede, avisa y el juego sigue."""
    try:
        guardar_en(datos, ruta)
    except OSError as error:
        print(f"No se pudo guardar {ruta}: {error}", file=sys.stderr)
