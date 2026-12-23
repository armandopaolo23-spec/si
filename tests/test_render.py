"""Pruebas del render. Corren sin pantalla con el driver dummy de SDL.

No comprueban que el dibujo sea lindo, sino que cada estado se dibuje sin
reventar y que deje algo en pantalla. Alcanza para que un cambio en el modelo
de vista no rompa el render en silencio.
"""

import os

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

pygame = pytest.importorskip("pygame")

from audio.notas import midi_a_hz                       # noqa: E402
from juego.render import ALTO, ANCHO, FONDO, Renderizador   # noqa: E402
from juego.sesion import JUGANDO, RESULTADOS, Sesion     # noqa: E402
from nucleo.pista import cargar                          # noqa: E402


class AtaqueFalso:
    def __init__(self, t, f0=None, energias=None):
        self.t = t
        self.f0 = f0
        self.energias = energias


@pytest.fixture(scope="module")
def pantalla():
    pygame.init()
    superficie = pygame.display.set_mode((ANCHO, ALTO))
    yield superficie
    pygame.quit()


@pytest.fixture
def pistas():
    """Todas las pistas que se entregan, para que agregar una quede cubierta."""
    import glob

    from nucleo.compases import cargar as cargar_cualquiera
    rutas = (sorted(glob.glob("pistas/ejercicios/*.json"))
             + sorted(glob.glob("pistas/*.json")))
    return [cargar_cualquiera(ruta) for ruta in rutas]


def pinto_algo(superficie):
    """True si quedo algo distinto del fondo en pantalla."""
    ancho, alto = superficie.get_size()
    for x in range(0, ancho, 7):
        for y in range(0, alto, 7):
            if superficie.get_at((x, y))[:3] != FONDO:
                return True
    return False


def test_el_menu_se_dibuja(pantalla, pistas):
    sesion = Sesion(pistas)
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_el_menu_se_dibuja_con_cualquier_seleccion(pantalla, pistas):
    sesion = Sesion(pistas)
    renderizador = Renderizador(pantalla)
    for _ in range(len(pistas) + 1):
        renderizador.dibujar(sesion)
        sesion.mover_seleccion(1)
    assert pinto_algo(pantalla)


def test_la_entrada_antes_de_la_primera_nota_se_dibuja(pantalla, pistas):
    sesion = Sesion([pistas[0]])
    sesion.empezar(0.0)
    sesion.avanzar(1.0)
    assert sesion.estado == JUGANDO
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


@pytest.mark.parametrize("indice", [0, 1, 2, 3])
def test_el_highway_se_dibuja_con_aciertos_fallos_y_extras(pantalla, pistas,
                                                           indice):
    pista = pistas[indice]
    sesion = Sesion([pista])
    sesion.empezar(0.0)
    renderizador = Renderizador(pantalla)

    # Acierta la primera, falla la segunda y mete una nota de mas.
    primera = pista.eventos[0]
    sesion.avanzar(3.0 + primera.t,
                   [AtaqueFalso(3.0 + primera.t, midi_a_hz(primera.midis[0]))])
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)

    sesion.avanzar(3.0 + pista.eventos[1].t + 0.5)
    sesion.avanzar(3.0 + pista.eventos[1].t + 0.6,
                   [AtaqueFalso(3.0 + pista.eventos[1].t + 0.6,
                                midi_a_hz(43))])
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)


@pytest.mark.parametrize("indice", [0, 1, 2, 3, 4])
def test_cada_cuadro_de_la_pista_entera_se_dibuja(pantalla, pistas, indice):
    """Recorre la pista de punta a punta dibujando: ningun instante revienta."""
    from nucleo.evaluador import RETARDO_MOTOR_S
    pista = pistas[indice]
    sesion = Sesion([pista])
    sesion.empezar(0.0)
    renderizador = Renderizador(pantalla)
    # El tope sale de la pista y no de un numero fijo: con uno fijo, alargar
    # un ejercicio hacia fallar la prueba por quedarse corta de cuadros.
    tope = int(60 * (pista.duracion + sesion.ventana_vista_s
                     + RETARDO_MOTOR_S + 2.0))
    cuadro = 0
    while sesion.estado == JUGANDO and cuadro < tope:
        sesion.avanzar(cuadro / 60)
        renderizador.dibujar(sesion)
        cuadro += 1
    assert sesion.estado == RESULTADOS
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)


def test_los_resultados_se_dibujan(pantalla, pistas):
    sesion = Sesion([pistas[1]])
    sesion.empezar(0.0)
    sesion.avanzar(1000.0)
    assert sesion.estado == RESULTADOS
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_el_aviso_de_sistema_se_dibuja(pantalla, pistas):
    renderizador = Renderizador(pantalla)
    renderizador.aviso_sistema = "sin audio del microfono desde hace 3 s"
    renderizador.dibujar(Sesion(pistas))
    assert pinto_algo(pantalla)


def test_un_titulo_larguisimo_no_desborda(pantalla, pistas):
    """El titulo se recorta para no pisar el marcador de pulso."""
    from juego.render import _recortar
    renderizador = Renderizador(pantalla)
    largo = "Ejercicio interminable " * 20
    recortado = _recortar(largo, renderizador.fuente, 280)
    assert renderizador.fuente.size(recortado)[0] <= 280
    assert recortado.endswith("...")
    assert _recortar("corto", renderizador.fuente, 280) == "corto"


def test_una_nota_a_tiempo_llena_la_caja_de_acierto(pantalla, pistas):
    """La caja existe para que no haya duda de donde se acierta.

    Antes solo habia una linea, y el borde de abajo de la nota la tocaba
    94 ms antes que el centro: no se sabia si el objetivo era el borde o el
    centro, y eso se medio como 73 ms de adelanto sistematico.
    """
    from juego.render import ALTO_CAJA, ALTO_NOTA, MARGEN_CAJA
    renderizador = Renderizador(pantalla)
    assert ALTO_CAJA == ALTO_NOTA + 2 * MARGEN_CAJA

    # Con restante 0 la nota esta centrada en la linea, o sea dentro de la caja.
    y = renderizador.y_de(0.0, 3.0)
    assert y == pytest.approx(renderizador.y_linea)
    assert abs(y - renderizador.y_linea) + ALTO_NOTA / 2 <= ALTO_CAJA / 2


def test_los_resultados_sugieren_el_desfase(pantalla, pistas):
    from audio.notas import midi_a_hz
    sesion = Sesion([pistas[0]], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    for evento in pistas[0].eventos:
        t = 3.0 + evento.t - 0.073
        sesion.avanzar(3.0 + evento.t, [AtaqueFalso(t, midi_a_hz(evento.midi))])
    sesion.avanzar(1000.0)
    assert sesion.desfase_sugerido_notas_ms == 73
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_el_desglose_de_notas_de_mas_dice_por_que():
    """Sin el desglose el numero no dice que corregir."""
    from juego.render import _texto_extras
    from nucleo.evaluador import AFINACION, SIN_ALTURA, Resumen
    resumen = Resumen(total=15, aciertos=12, fallos=3, extras=5, racha=0,
                      racha_maxima=6, error_temporal_medio_s=0.0,
                      error_cents_medio=0.0,
                      extras_por_motivo={SIN_ALTURA: 3, AFINACION: 2})
    texto = _texto_extras(resumen)
    assert texto.startswith("5")
    assert "3 no sonaron claras" in texto
    assert "2 desafinadas" in texto
    assert texto.index("3 no sonaron") < texto.index("2 desafinadas")


def test_el_desglose_respeta_el_singular():
    from juego.render import _texto_extras
    from nucleo.evaluador import AFINACION, SIN_ALTURA, Resumen
    resumen = Resumen(total=5, aciertos=4, fallos=1, extras=2, racha=0,
                      racha_maxima=4, error_temporal_medio_s=0.0,
                      error_cents_medio=0.0,
                      extras_por_motivo={SIN_ALTURA: 1, AFINACION: 1})
    texto = _texto_extras(resumen)
    assert "1 no sono clara" in texto
    assert "1 desafinada" in texto and "desafinadas" not in texto


def test_por_defecto_la_nota_dice_cuerda_y_traste(pantalla, pistas):
    """Es lo que pidio quien lo usa: "E2" no dice que hacer con las manos."""
    from juego.render import ETIQUETA_DIGITACION
    renderizador = Renderizador(pantalla, etiquetas=ETIQUETA_DIGITACION)
    sesion = Sesion([pistas[0]], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0)
    vista = next(n for n in sesion.notas_en_vista() if n.indice == 0)
    # El E2 de la pista 1 va en la 6a al aire.
    assert vista.evento.cuerda == 6 and vista.evento.traste == 0
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)


def test_con_etiquetas_notas_vuelve_el_nombre(pantalla, pistas):
    from juego.render import ETIQUETA_NOTAS
    renderizador = Renderizador(pantalla, etiquetas=ETIQUETA_NOTAS)
    sesion = Sesion([pistas[0]], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0)
    vista = next(n for n in sesion.notas_en_vista() if n.indice == 0)
    assert renderizador._etiqueta(vista.evento, pistas[0].afinacion) == "E2"


def test_el_bloque_del_acorde_lleva_solo_el_nombre(pantalla, pistas):
    """Como se arma la mano lo cuenta el diagrama del costado.

    "x02210" sobre una barra que esta bajando hay que descifrarlo; la grilla
    con los dedos se lee de un golpe.
    """
    from juego.render import ETIQUETA_DIGITACION, ETIQUETA_NOTAS
    pista = pistas[2]
    primer_acorde = next(e for e in pista.eventos if e.tipo == "acorde")
    sesion = Sesion([pista], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0 + primer_acorde.t)       # el acorde llega a la linea
    vista = next(n for n in sesion.notas_en_vista()
                 if n.evento is primer_acorde)
    for modo in (ETIQUETA_DIGITACION, ETIQUETA_NOTAS):
        assert Renderizador(pantalla, etiquetas=modo)._etiqueta(
            vista.evento, pista.afinacion) == primer_acorde.nombre


def test_el_diagrama_de_acorde_se_dibuja(pantalla, pistas):
    sesion = Sesion([pistas[2]], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0)
    assert sesion.acorde_a_la_vista() is not None
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_un_acorde_en_posicion_alta_no_desborda_la_grilla(pantalla):
    """Un acorde con cejilla arriba del traste 4 corre la grilla y lo indica."""
    from nucleo.pista import desde_dict
    # F#m con cejilla en el traste 2 llega al 4; un Bm en el 7 llega al 9.
    pista = desde_dict({"titulo": "x", "bpm": 60, "eventos": [
        {"t": 0.0, "dur": 2.0, "tipo": "acorde", "nombre": "Bm",
         "notas": [59, 66, 71, 74, 78]}]})
    sesion = Sesion([pista], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0)
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_una_nota_sin_digitacion_posible_cae_en_el_nombre(pantalla):
    """Con una afinacion rara puede no haber cuerda que la alcance."""
    from juego.render import ETIQUETA_DIGITACION
    from nucleo.pista import desde_dict
    pista = desde_dict({"titulo": "x", "bpm": 60,
                        "afinacion": ["E4", "E4", "E4", "E4", "E4", "E4"],
                        "eventos": [{"t": 0.0, "dur": 1.0, "tipo": "nota",
                                     "midi": 40}]})
    sesion = Sesion([pista], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    sesion.avanzar(3.0)
    vista = next(n for n in sesion.notas_en_vista() if n.indice == 0)
    renderizador = Renderizador(pantalla, etiquetas=ETIQUETA_DIGITACION)
    assert renderizador._etiqueta(vista.evento, pista.afinacion) == "E2"
    renderizador.dibujar(sesion)


@pytest.mark.parametrize("total, seleccion, visibles, esperado", [
    (3, 0, 4, (0, 3)),      # entra todo
    (7, 0, 4, (0, 4)),      # arriba de todo
    (7, 3, 4, (1, 5)),      # centrada
    (7, 6, 4, (3, 7)),      # abajo de todo, sin huecos al final
])
def test_la_ventana_del_menu_sigue_a_la_seleccion(total, seleccion, visibles,
                                                   esperado):
    from juego.render import _ventana_menu
    primero, ultimo = _ventana_menu(total, seleccion, visibles)
    assert (primero, ultimo) == esperado
    assert primero <= seleccion < ultimo


def test_un_menu_con_muchas_pistas_se_dibuja_sin_desbordar(pantalla, pistas):
    """Con pistas generadas la lista no entra entera en la ventana."""
    muchas = pistas * 4
    sesion = Sesion(muchas)
    renderizador = Renderizador(pantalla)
    for _ in range(len(muchas)):
        renderizador.dibujar(sesion)
        sesion.mover_seleccion(1)
    from juego.render import ALTO_FILA_MENU, MENU_Y
    # La lista termina antes de la ayuda del pie.
    assert (MENU_Y + renderizador._pistas_visibles() * ALTO_FILA_MENU
            <= renderizador.alto - 50)


def test_las_pestanas_separan_canciones_de_ejercicios(pantalla, pistas):
    from dataclasses import replace
    cancion = replace(pistas[0], titulo="Beso, de Alguien", grupo="Canciones")
    sesion = Sesion([pistas[0], pistas[1], cancion])
    assert sesion.grupos == ("Ejercicios", "Canciones")
    sesion.mover_seleccion(1)
    sesion.mover_seleccion(1)
    assert sesion.seleccion == 0            # da la vuelta dentro de la pestana
    sesion.mover_seleccion(1)
    sesion.cambiar_grupo(1)
    assert sesion.seleccion == 2
    sesion.cambiar_grupo(1)
    assert sesion.seleccion == 1            # vuelve a donde estaba
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def _pista_de_un_acorde(forma, capo=0):
    from nucleo.pista import EventoAcorde, Pista
    evento = EventoAcorde(t=0.0, dur=2.0, nombre="F",
                          notas=(41, 48, 53, 57, 60, 65), forma=forma)
    return Pista(titulo="x", bpm=60, eventos=(evento,), capo=capo)


def test_la_cejilla_se_dibuja_como_barra(pantalla):
    """Entre dos cuerdas, en el traste de la cejilla, solo hay color si la
    barra existe: los puntos sueltos no llegan hasta ahi."""
    from juego.render import (ACENTO, DIAGRAMA_ALTO_FILA, DIAGRAMA_CUERDAS,
                              DIAGRAMA_PASO, DIAGRAMA_Y, MARGEN_LATERAL)
    from nucleo.pista import Cejilla, Forma
    ancho = DIAGRAMA_PASO * (DIAGRAMA_CUERDAS - 1)
    x0 = ANCHO - MARGEN_LATERAL + (MARGEN_LATERAL - ancho) / 2
    entre_5a_y_4a = (int(x0 + 1.5 * DIAGRAMA_PASO),
                     int(DIAGRAMA_Y + 0.5 * DIAGRAMA_ALTO_FILA))

    def color_con(cejillas):
        forma = Forma(trastes=(1, 3, 3, 2, 1, 1), dedos=(1, 3, 4, 2, 1, 1),
                      cejillas=cejillas)
        sesion = Sesion([_pista_de_un_acorde(forma)], ventana_vista_s=3.0)
        sesion.empezar(0.0)
        sesion.avanzar(3.0)
        Renderizador(pantalla).dibujar(sesion)
        return pantalla.get_at(entre_5a_y_4a)[:3]

    assert color_con((Cejilla(traste=1, desde=1, hasta=6, dedo=1),)) == ACENTO
    assert color_con(()) != ACENTO


def _hay_color(superficie, color, y_desde, y_hasta):
    ancho = superficie.get_width()
    return any(superficie.get_at((x, y))[:3] == color
               for x in range(0, ancho) for y in range(y_desde, y_hasta))


def test_en_modo_espera_dice_que_tocar_mientras_espera(pantalla, pistas):
    from juego.render import AMBAR
    from juego.sesion import ESPERA, RITMO
    pista = next(p for p in pistas if p.titulo.startswith("Ejercicio: Em"))
    renderizador = Renderizador(pantalla)
    banda = (renderizador.y_linea - 76, renderizador.y_linea - 52)

    for modo, debe_avisar in ((ESPERA, True), (RITMO, False)):
        sesion = Sesion([pista], modo=modo, ventana_vista_s=3.0)
        sesion.empezar(0.0)
        sesion.avanzar(3.05)
        assert (sesion.esperando is not None) == debe_avisar
        renderizador.dibujar(sesion)
        assert _hay_color(pantalla, AMBAR, *banda) == debe_avisar


# ---------------------------------------------------------- golpes de rasgueo

def _con_rasgueo(pistas):
    # Una de practica, y no la primera con golpes: esa depende de que
    # pistas haya y en que orden quedan.
    return next(p for p in pistas if p.titulo.startswith("Ejercicio: Em"))


def _pinto_en(superficie, xs, ys):
    return any(superficie.get_at((x, y))[:3] != FONDO for x in xs for y in ys)


def test_el_rasgueo_se_dibuja_en_su_columna(pantalla, pistas):
    from juego.render import CABECERA, X_GOLPES
    renderizador = Renderizador(pantalla)
    xs = range(int(X_GOLPES) - 10, int(X_GOLPES) + 11)
    ys = range(CABECERA, renderizador.y_linea - 30)
    sin_rasgueo = pistas[0]
    for pista, debe_dibujar in ((_con_rasgueo(pistas), True),
                                (sin_rasgueo, False)):
        sesion = Sesion([pista], ventana_vista_s=3.0)
        sesion.empezar(0.0)
        sesion.avanzar(3.5)
        renderizador.dibujar(sesion)
        assert _pinto_en(pantalla, xs, ys) == debe_dibujar


def _pixeles_de_flecha(pantalla, golpe):
    renderizador = Renderizador(pantalla)
    pantalla.fill(FONDO)
    renderizador._flecha(golpe, 100, 100, (255, 255, 255))
    arriba = sum(pantalla.get_at((x, y))[:3] != FONDO
                 for x in range(70, 131) for y in range(70, 100))
    abajo = sum(pantalla.get_at((x, y))[:3] != FONDO
                for x in range(70, 131) for y in range(101, 131))
    return arriba, abajo


def test_la_flecha_apunta_hacia_donde_va_el_golpe(pantalla):
    """La punta, que es lo mas ancho, queda del lado hacia donde se rasguea."""
    arriba, abajo = _pixeles_de_flecha(pantalla, "D")
    assert abajo > arriba
    arriba, abajo = _pixeles_de_flecha(pantalla, "U")
    assert arriba > abajo


def test_un_golpe_acentuado_se_dibuja_mas_grande(pantalla):
    assert sum(_pixeles_de_flecha(pantalla, "D>")) > sum(
        _pixeles_de_flecha(pantalla, "D"))
    assert sum(_pixeles_de_flecha(pantalla, "U>")) > sum(
        _pixeles_de_flecha(pantalla, "U"))


def test_un_golpe_apagado_es_una_x_y_no_una_flecha(pantalla):
    for golpe in ("X", "Dx"):
        arriba, abajo = _pixeles_de_flecha(pantalla, golpe)
        assert arriba == pytest.approx(abajo, rel=0.15)


def test_los_resultados_cuentan_los_golpes(pantalla, pistas):
    sesion = Sesion([_con_rasgueo(pistas)])
    sesion.empezar(0.0)
    sesion.avanzar(1000.0)
    assert sesion.estado == RESULTADOS
    assert sesion.resumen.golpes_total == 65
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_los_resultados_cuentan_los_intentos(pantalla):
    from juego.ajustes import Ajustes
    from juego.sesion import ESPERA
    from nucleo.pista import EventoNota, Pista
    pista = Pista(titulo="una nota", bpm=60,
                  eventos=(EventoNota(t=1.0, dur=1.0, midi=40),))
    sesion = Sesion([pista], Ajustes(espera_s=0), modo=ESPERA)
    sesion.empezar(0.0)
    t = sesion.ventana_vista_s + 2.0                # detenida en la nota
    sesion.avanzar(t)
    sesion.avanzar(t + 0.2, [AtaqueFalso(t, midi_a_hz(45))])
    sesion.avanzar(t + 1.2, [AtaqueFalso(t + 1.0, midi_a_hz(40))])
    sesion.avanzar(t + 5.0)
    assert sesion.estado == RESULTADOS
    assert sesion.resumen.intentos == 1
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_cada_ajuste_se_dibuja_elegido(pantalla, pistas):
    from juego.ajustes import FILAS
    sesion = Sesion(pistas)
    sesion.abrir_ajustes()
    renderizador = Renderizador(pantalla)
    for _ in FILAS:
        renderizador.dibujar(sesion)
        assert pinto_algo(pantalla)
        sesion.cambiar_ajuste(-50)
        sesion.mover_seleccion(1)
    renderizador.dibujar(sesion)


def test_la_calibracion_se_dibuja_en_cada_momento(pantalla, pistas):
    """Recien abierta, con una nota, con un rasgueo, midiendo y al sugerir."""
    from audio.analizador import MarcoAnalizado
    from nucleo.simulacion import energias_de
    sesion = Sesion(pistas)
    sesion.abrir_calibracion()
    renderizador = Renderizador(pantalla)
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)

    t = 1.0
    sesion.avanzar(t, [AtaqueFalso(t, midi_a_hz(40))],
                   MarcoAnalizado(t, 0.02, midi_a_hz(40.3), 0.95, 0.0, 0.0))
    renderizador.dibujar(sesion)
    sesion.avanzar(t, [AtaqueFalso(t, energias=energias_de((47, 52, 55)))])
    renderizador.dibujar(sesion)

    sesion.medir_ruido()
    while sesion.escucha.medicion is not None or sesion.escucha.puerta is None:
        t += 0.05
        # Casi el mismo nivel en silencio y tocando: sale con avisos.
        sesion.avanzar(t, (), MarcoAnalizado(t, 0.004 if t < 6 else 0.005,
                                             0.0, 0.0, 0.0, 0.0))
        renderizador.dibujar(sesion)
    assert sesion.escucha.puerta.avisos
    sesion.aplicar_puerta()
    renderizador.dibujar(sesion)
    assert pinto_algo(pantalla)


def test_los_resultados_dicen_si_el_desfase_ya_se_aplico(pantalla, pistas):
    sesion = Sesion([pistas[0]], ventana_vista_s=3.0)
    sesion.empezar(0.0)
    for evento in pistas[0].eventos:
        t = 3.0 + evento.t - 0.073
        sesion.avanzar(3.0 + evento.t, [AtaqueFalso(t, midi_a_hz(evento.midi))])
    sesion.avanzar(1000.0)
    sesion.aplicar_desfase()
    assert sesion.desfase_aplicado
    Renderizador(pantalla).dibujar(sesion)
    assert pinto_algo(pantalla)


def test_los_textos_largos_se_parten_en_renglones(pantalla):
    from juego.render import _envolver
    fuente = pygame.font.Font(None, 22)
    texto = "una frase bastante larga que no entra en un solo renglon angosto"
    renglones = _envolver(texto, fuente, 150)
    assert len(renglones) > 1
    assert " ".join(renglones) == texto
    assert all(fuente.size(renglon)[0] <= 150 for renglon in renglones)


def test_el_karaoke_resalta_lo_ya_cantado(pantalla, pistas):
    from dataclasses import replace

    from juego.render import ACENTO, TEXTO, Y_LETRA
    from nucleo.letra import LineaLetra
    linea = LineaLetra(texto="una linea de prueba", marcas=((0.0, 0),),
                       fin=8.0)
    pista = replace(pistas[0], letra=(linea,))
    sesion = Sesion([pista], ventana_vista_s=1.0)
    sesion.empezar(0.0)
    sesion.avanzar(5.0)                  # t_pista = 4: va por la mitad
    renderizador = Renderizador(pantalla)
    renderizador.dibujar(sesion)
    y = renderizador.y_linea + Y_LETRA
    colores = {pantalla.get_at((x, fila))[:3]
               for x in range(ANCHO) for fila in range(y, y + 18)}
    assert ACENTO in colores and TEXTO in colores
