"""El bucle de la aplicacion con una captura falsa y teclas inyectadas.

Cubre lo que no se ve en la sesion: que un ajuste cambiado se guarde en el
archivo y que la puerta de ruido llegue al analizador. Corre sin microfono:
la captura entrega silencio, y sin pantalla, con el driver dummy de SDL.
"""

import json
import os
from dataclasses import replace

import numpy as np
import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

pygame = pytest.importorskip("pygame")

import juego.aplicacion as aplicacion          # noqa: E402
from juego.ajustes import FILAS, Ajustes, leer  # noqa: E402
from audio.analizador import Analizador        # noqa: E402
from juego.sesion import JUGANDO, MENU, Sesion  # noqa: E402
from nucleo.compases import cargar             # noqa: E402


class CapturaFalsa:
    """Un bloque de silencio por cuadro, como un microfono en una sala muda."""

    def __init__(self, sr, bloque, dispositivo=None):
        self.bloque = bloque

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def drenar(self):
        return [np.zeros(self.bloque, dtype=np.float32)]


def tecla(codigo, letra=""):
    return pygame.event.Event(pygame.KEYDOWN, key=codigo, mod=0,
                              unicode=letra, scancode=0)


def jugar(teclas, ajustes, ruta, monkeypatch):
    """Corre el juego con esas teclas en la cola y lo cierra."""
    monkeypatch.setattr(aplicacion, "Captura", CapturaFalsa)
    pistas = [cargar("pistas/ejercicios/01_cuerdas_al_aire.json")]
    pygame.init()
    pygame.display.set_mode((1, 1))
    pygame.event.clear()
    for codigo in teclas:
        pygame.event.post(tecla(codigo))
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    return aplicacion.ejecutar(pistas, ajustes, ruta_ajustes=ruta)


def fila(campo):
    return [f.campo for f in FILAS].index(campo)


def test_la_puerta_cambiada_llega_al_analizador_y_se_guarda(tmp_path,
                                                            monkeypatch):
    ruta = tmp_path / "ajustes.json"
    abajo = [pygame.K_DOWN] * fila("umbral_ruido")
    analizador, sesion = jugar(
        [pygame.K_a, *abajo, pygame.K_RIGHT, pygame.K_ESCAPE],
        Ajustes(umbral_ruido=0.004), ruta, monkeypatch)
    assert sesion.estado == MENU
    assert sesion.ajustes.umbral_ruido == pytest.approx(0.005)
    assert analizador.umbral_ruido == sesion.ajustes.umbral_ruido
    assert leer(ruta) == (sesion.ajustes, ())


def test_sin_cambios_no_se_escribe_el_archivo(tmp_path, monkeypatch):
    """Una opcion de tocar.py sola no pisa lo guardado."""
    ruta = tmp_path / "ajustes.json"
    analizador, _ = jugar([pygame.K_a, pygame.K_ESCAPE],
                          Ajustes(umbral_ruido=0.004), ruta, monkeypatch)
    assert not ruta.exists()
    assert analizador.umbral_ruido == 0.004


def test_la_calibracion_se_abre_y_escucha(tmp_path, monkeypatch):
    analizador, sesion = jugar([pygame.K_c], Ajustes(), tmp_path / "a.json",
                               monkeypatch)
    # El silencio de la captura falsa llego hasta la pantalla.
    assert sesion.escucha.silencio
    assert sesion.escucha.nivel == 0.0
    assert analizador.t_actual > 0


def test_desde_los_resultados_d_guarda_el_desfase(tmp_path, monkeypatch):
    ruta = tmp_path / "ajustes.json"
    monkeypatch.setattr(aplicacion, "Captura", CapturaFalsa)
    pistas = [cargar("pistas/ejercicios/01_cuerdas_al_aire.json")]
    # Una sesion que ya termino con un desfase que sugerir, como si se
    # hubiera tocado: se arma aparte y se mete en el bucle.
    def sesion_con_resultados(*argumentos, **opciones):
        from tests.test_sesion import tocar_notas_corridas
        sesion = tocar_notas_corridas(0.073)
        sesion.ajustes = opciones["ajustes"]
        return sesion

    monkeypatch.setattr(aplicacion, "Sesion", sesion_con_resultados)
    pygame.init()
    pygame.display.set_mode((1, 1))
    pygame.event.clear()
    pygame.event.post(tecla(pygame.K_d))
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    _, sesion = aplicacion.ejecutar(pistas, Ajustes(), ruta_ajustes=ruta)
    assert sesion.ajustes.desfase_notas_ms == 73
    assert json.loads(ruta.read_text())["desfase_notas_ms"] == 73


def test_una_marca_nueva_se_guarda(tmp_path, monkeypatch):
    """Una pasada que termina adentro del bucle deja su marca en el archivo."""
    from juego import marcas as formato_marcas
    ruta = tmp_path / "marcas.json"
    monkeypatch.setattr(aplicacion, "Captura", CapturaFalsa)
    pistas = [cargar("pistas/ejercicios/01_cuerdas_al_aire.json")]

    def sesion_por_terminar(*argumentos, **opciones):
        sesion = aplicacion_sesion(*argumentos, **opciones)
        original = sesion.avanzar

        def avanzar(*args):
            sesion.marcas = {"x": {"ritmo normal 100": 50.0}}
            return original(*args)
        sesion.avanzar = avanzar
        return sesion

    aplicacion_sesion = aplicacion.Sesion
    monkeypatch.setattr(aplicacion, "Sesion", sesion_por_terminar)
    pygame.init()
    pygame.display.set_mode((1, 1))
    pygame.event.clear()
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    aplicacion.ejecutar(pistas, Ajustes(), ruta_ajustes=tmp_path / "a.json",
                        ruta_marcas=ruta)
    assert formato_marcas.leer(ruta) == ({"x": {"ritmo normal 100": 50.0}}, ())


@pytest.mark.parametrize("codigo", [pygame.K_p, pygame.K_SPACE])
def test_la_tecla_de_pausa(codigo, tmp_path, monkeypatch):
    _, sesion = jugar([pygame.K_RETURN, codigo], Ajustes(),
                      tmp_path / "a.json", monkeypatch)
    assert sesion.pausada


def test_en_pausa_r_empieza_de_nuevo(tmp_path, monkeypatch):
    _, sesion = jugar([pygame.K_RETURN, pygame.K_p, pygame.K_r], Ajustes(),
                      tmp_path / "a.json", monkeypatch)
    assert sesion.estado == "jugando" and not sesion.pausada


def test_al_buscar_las_letras_se_escriben_y_no_son_atajos():
    pistas = [replace(cargar("pistas/ejercicios/01_cuerdas_al_aire.json"),
                      titulo=titulo) for titulo in ("Uno", "Mi canción")]
    sesion = Sesion(pistas)
    modo = sesion.modo

    def pulsar(codigo, letra=""):
        assert aplicacion._manejar_teclado(tecla(codigo, letra), sesion,
                                           Analizador())

    pulsar(pygame.K_b, "b")
    assert sesion.busqueda == ""
    for letra in "mi c":
        pulsar(ord(letra), letra)      # las teclas de pygame son su codigo
    assert sesion.busqueda == "mi c"
    assert sesion.modo == modo
    assert sesion.estado == MENU
    assert sesion.seleccion == 1
    pulsar(pygame.K_BACKSPACE, "\b")
    assert sesion.busqueda == "mi "
    pulsar(pygame.K_ESCAPE, "\x1b")          # deja de buscar, no cierra
    assert sesion.busqueda is None

    pulsar(pygame.K_b, "b")
    pulsar(pygame.K_z, "z")
    pulsar(pygame.K_RETURN, "\r")            # nada que tocar
    assert sesion.estado == MENU
    pulsar(pygame.K_BACKSPACE, "\b")
    pulsar(pygame.K_RETURN, "\r")
    assert sesion.estado == JUGANDO
    assert sesion.busqueda is None
