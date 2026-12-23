"""Pruebas de la maquina de estados del juego. Sin ventana y sin microfono."""

from dataclasses import replace

import pytest

from juego.ajustes import FILAS, Ajustes
from nucleo.evaluador import Tolerancias
from nucleo.pista import (EventoAcorde, EventoGolpe, Pista, cargar,
                          desde_dict)
from nucleo.puntaje import puntos_por_acierto
from juego.sesion import (ACERTADA, AJUSTES, CALIBRACION, FALLADA, JUGANDO,
                          MENU, PENDIENTE, RESULTADOS, Sesion)
from nucleo.simulacion import PERFILES, generar_detecciones


class AtaqueFalso:
    """Lo minimo que la sesion usa de un Ataque del motor de audio.

    `energias` es la medida armonica con la que se juzgan los rasgueos; en una
    nota suelta el motor tampoco la necesita, pero el campo existe siempre.
    """

    def __init__(self, t, f0=None, energias=None):
        self.t = t
        self.f0 = f0
        self.energias = energias


def pista_simple(cantidad=3, paso=1.0):
    return desde_dict({"titulo": "prueba", "bpm": 60, "eventos": [
        {"t": i * paso, "dur": 0.5, "tipo": "nota", "midi": 40 + i * 5}
        for i in range(cantidad)]})


def sesion(pistas=None, **kw):
    return Sesion(pistas or [pista_simple()], **kw)


# -------------------------------------------------------------------- estados

def test_arranca_en_el_menu():
    s = sesion()
    assert s.estado == MENU
    assert s.seleccion == 0
    assert s.resumen is None


def test_la_seleccion_da_la_vuelta():
    s = sesion([pista_simple(), pista_simple(), pista_simple()])
    s.mover_seleccion(1)
    assert s.seleccion == 1
    s.mover_seleccion(-2)
    assert s.seleccion == 2      # dio la vuelta
    s.mover_seleccion(1)
    assert s.seleccion == 0


def test_buscar_mira_todas_las_pestanas_y_no_le_importan_las_tildes():
    pistas = [replace(pista_simple(), titulo=titulo, grupo=grupo)
              for titulo, grupo in (("Canción del Mar", "Canciones"),
                                    ("Otra", "Canciones"),
                                    ("Al mar", "Ejercicios"))]
    s = sesion(pistas)
    s.mover_seleccion(1)
    s.buscar("MAR")
    assert s.indices_en_lista() == [0, 2]
    assert s.seleccion == 0          # "Otra" ya no esta en la lista
    s.mover_seleccion(1)
    assert s.seleccion == 2
    s.buscar("cancion d")
    assert s.indices_en_lista() == [0]
    s.buscar("nada")
    s.mover_seleccion(1)             # lista vacia: no se cae
    assert s.indices_en_lista() == []
    s.buscar(None)
    assert s.indices_en_lista() == [0, 1]


def test_la_seleccion_no_se_mueve_mientras_se_juega():
    s = sesion([pista_simple(), pista_simple()])
    s.empezar(0.0)
    s.mover_seleccion(1)
    assert s.seleccion == 0


def test_empezar_pasa_a_jugando_con_la_pista_entrando_por_arriba():
    s = sesion(ventana_vista_s=3.0)
    s.empezar(10.0)
    assert s.estado == JUGANDO
    # El reloj de pista empieza en negativo: la primera nota recien entra.
    assert s.t_pista == pytest.approx(-3.0)


def test_la_sesion_necesita_al_menos_una_pista():
    with pytest.raises(ValueError):
        Sesion([])


def test_se_pasa_a_resultados_cuando_termina_la_pista():
    s = sesion()
    s.empezar(0.0)
    s.avanzar(1000.0)
    assert s.estado == RESULTADOS
    assert s.resumen.total == 3


def test_volver_al_menu_y_reintentar():
    s = sesion()
    s.empezar(0.0)
    s.avanzar(1000.0)
    s.al_menu()
    assert s.estado == MENU
    s.reintentar(2000.0)
    assert s.estado == JUGANDO
    assert s.puntaje == 0


def test_avanzar_fuera_de_jugando_no_hace_nada():
    s = sesion()
    assert s.avanzar(5.0, [AtaqueFalso(5.0, 110.0)]) == ()


# ------------------------------------------------------- los dos relojes

def test_los_timestamps_se_traducen_al_reloj_de_la_pista():
    """El motor cuenta desde que abrio el stream; la pista desde que empieza.

    Si no se restara el desfase, el evaluador veria todo fuera de tiempo.
    """
    from audio.notas import midi_a_hz
    s = sesion(ventana_vista_s=3.0)
    s.empezar(100.0)                 # la pista arranca en t_audio 103.0
    # El evento 0 va en t_pista 0.0, o sea t_audio 103.0.
    s.avanzar(103.0, [AtaqueFalso(103.0, midi_a_hz(40))])
    assert s.resumen.aciertos == 1
    assert s.resumen.error_temporal_medio_s == pytest.approx(0.0, abs=1e-9)


def test_lo_que_suena_durante_la_entrada_no_se_evalua():
    """Antes de la primera nota se esta afinando o acomodando, no tocando."""
    from audio.notas import midi_a_hz
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(1.0, [AtaqueFalso(1.0, midi_a_hz(45))])   # t_pista = -2.0
    assert s.resumen.extras == 0


# ------------------------------------------------------- modelo de vista

def test_solo_se_ven_las_notas_dentro_de_la_ventana():
    s = sesion([pista_simple(cantidad=10, paso=1.0)], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)               # t_pista = 0.0
    indices = [n.indice for n in s.notas_en_vista()]
    assert indices == [0, 1, 2, 3]       # la de t=3.0 recien entra


def test_las_notas_bajan_a_medida_que_pasa_el_tiempo():
    s = sesion([pista_simple(cantidad=4)], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)
    primera = next(n for n in s.notas_en_vista() if n.indice == 1)
    s.avanzar(3.5)
    despues = next(n for n in s.notas_en_vista() if n.indice == 1)
    assert despues.restante < primera.restante


def test_una_nota_acertada_queda_marcada_para_el_render():
    from audio.notas import midi_a_hz
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, midi_a_hz(40))])
    vista = next(n for n in s.notas_en_vista() if n.indice == 0)
    assert vista.estado == ACERTADA


def test_una_nota_no_tocada_queda_marcada_como_fallada():
    s = sesion([pista_simple(cantidad=3, paso=2.0)], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0 + 0.5)         # pasa la ventana del evento 0
    estados = {n.indice: n.estado for n in s.notas_en_vista()}
    assert estados[0] == FALLADA
    assert estados[1] == PENDIENTE


def test_una_nota_fallada_sigue_en_pantalla_cuando_se_marca():
    """Si no, el rojo nunca se veria.

    El fallo se confirma tarde a proposito: hay que esperar la ventana
    temporal mas el retardo del motor. El margen de salida del highway tiene
    que alcanzar para cubrir esa espera.
    """
    from nucleo.evaluador import RETARDO_MOTOR_S
    from juego.geometria import MARGEN_SALIDA_S
    s = sesion([pista_simple(cantidad=3, paso=2.0)], ventana_vista_s=3.0)
    s.empezar(0.0)

    cuadro = 0
    while cuadro < 600:
        s.avanzar(3.0 + cuadro / 60)
        vistas = {n.indice: n for n in s.notas_en_vista()}
        if 0 in vistas and vistas[0].estado == FALLADA:
            break
        cuadro += 1
    else:
        raise AssertionError("el evento 0 nunca se vio marcado como fallado")

    # Y todavia queda tiempo de pantalla para que el aviso se vea.
    espera = s.tolerancias.temporal_s + RETARDO_MOTOR_S
    assert espera < MARGEN_SALIDA_S
    assert vistas[0].restante > -MARGEN_SALIDA_S


def test_cada_nota_en_vista_trae_su_carril():
    s = sesion([cargar("pistas/ejercicios/01_cuerdas_al_aire.json")], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)
    for vista in s.notas_en_vista():
        assert vista.carriles
        assert all(1 <= c <= 6 for c in vista.carriles)


def test_el_progreso_va_de_cero_a_uno():
    s = sesion([pista_simple(cantidad=3, paso=1.0)], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)
    assert s.progreso == pytest.approx(0.0)
    s.avanzar(1000.0)
    assert s.progreso == 1.0


# -------------------------------------------------------------------- avisos

def test_un_acierto_deja_un_aviso_en_su_carril():
    from audio.notas import midi_a_hz
    s = sesion([cargar("pistas/ejercicios/01_cuerdas_al_aire.json")], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, midi_a_hz(40))])   # E2, 6a cuerda
    avisos = s.avisos_vigentes()
    assert len(avisos) == 1
    assert avisos[0].carril == 6
    assert avisos[0].texto == "PERFECTO"


def test_el_aviso_de_un_acorde_lleva_todas_sus_cuerdas():
    from nucleo.simulacion import energias_de
    s = sesion([_con_gm()], ventana_vista_s=3.0)
    s.empezar(0.0)
    notas = s.pista_actual.eventos[0].notas
    s.avanzar(3.0, [AtaqueFalso(3.0, energias=energias_de(notas))])
    (aviso,) = s.avisos_vigentes()
    # Los mismos carriles que ocupa el bloque del acorde al bajar.
    from juego.geometria import carriles_de_evento
    assert aviso.carriles == tuple(carriles_de_evento(
        s.pista_actual.eventos[0], s.pista_actual.afinacion))
    assert len(aviso.carriles) > 1


@pytest.mark.parametrize("error_s, texto", [
    (0.02, "PERFECTO"), (-0.045, "BIEN"), (0.045, "BIEN"),
    (-0.08, "PRONTO"), (0.08, "TARDE")])
def test_un_acierto_dice_si_fue_a_tiempo(error_s, texto):
    """Con la tolerancia de las notas, 120 ms: perfecto hasta 30, bien
    hasta 60, y despues pronto o tarde, que igual son aciertos."""
    from audio.notas import midi_a_hz
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    t = 3.0 + error_s
    s.avanzar(t + 0.01, [AtaqueFalso(t, midi_a_hz(40))])
    assert s.resumen.aciertos == 1
    assert s.avisos_vigentes()[0].texto == texto


def test_a_tiempo_pero_desafinada_dice_los_cents():
    from audio.notas import midi_a_hz
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, midi_a_hz(40) * 2 ** (20 / 1200))])
    assert s.avisos_vigentes()[0].texto == "+20 cents"


def test_en_un_acorde_el_tiempo_va_con_su_tolerancia():
    """Un rasgueo tiene 250 ms: 100 ms tarde todavia esta bien, y en una
    nota suelta ya seria tarde. Antes un acorde decia siempre PERFECTO."""
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    primero = pista.eventos[0]
    for error_s, texto in ((0.1, "BIEN"), (0.15, "TARDE")):
        s = sesion([pista], ventana_vista_s=3.0)
        s.empezar(0.0)
        t = 3.0 + primero.t + error_s
        s.avanzar(t + 0.01, [AtaqueFalso(
            t, energias=energias_de_acorde(primero.notas))])
        assert s.avisos_vigentes()[0].texto == texto


def test_en_el_modo_espera_no_se_habla_del_tiempo():
    from audio.notas import midi_a_hz
    from juego.sesion import ESPERA
    for cents, texto in ((0.0, "BIEN"), (20.0, "+20 cents")):
        s = sesion(ventana_vista_s=3.0, modo=ESPERA)
        s.empezar(0.0)
        s.avanzar(3.5)                              # detenida en la nota
        s.avanzar(3.7, [AtaqueFalso(3.5, midi_a_hz(40) * 2 ** (cents / 1200))])
        assert s.avisos_vigentes()[0].texto == texto


def test_una_nota_desafinada_dice_si_esta_alta_o_baja():
    """Es la devolucion que hace util distinguir afinacion de nota ajena."""
    from audio.notas import midi_a_hz
    for cents, esperado in ((45.0, "ALTO"), (-45.0, "BAJO")):
        s = sesion(ventana_vista_s=3.0)
        s.empezar(0.0)
        f0 = midi_a_hz(40) * 2.0 ** (cents / 1200.0)
        s.avanzar(3.0, [AtaqueFalso(3.0, f0)])
        textos = [a.texto for a in s.avisos_vigentes()]
        assert any(esperado in t for t in textos), textos


def test_los_avisos_se_borran_solos():
    from audio.notas import midi_a_hz
    from juego.sesion import DURACION_AVISO_S
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, midi_a_hz(40))])
    aviso = s.avisos_vigentes()[0]
    assert aviso.texto == "PERFECTO"

    # Avanzar genera avisos nuevos (los fallos de las notas que no se
    # tocaron), asi que lo que se comprueba es que este ya no este.
    s.avanzar(3.0 + DURACION_AVISO_S + 0.1)
    assert aviso not in s.avisos_vigentes()


# ------------------------------------------------------------------- puntaje

def test_el_puntaje_crece_con_la_racha():
    from audio.notas import midi_a_hz
    pista = pista_simple(cantidad=3, paso=1.0)
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    esperado = 0
    for i in range(3):
        t = 3.0 + i
        s.avanzar(t, [AtaqueFalso(t, midi_a_hz(40 + i * 5))])
        esperado += puntos_por_acierto(i + 1)
        assert s.puntaje == esperado
    assert s.resumen.racha == 3


def test_fallar_todo_deja_el_puntaje_en_cero():
    s = sesion()
    s.empezar(0.0)
    s.avanzar(1000.0)
    assert s.puntaje == 0
    assert s.resumen.fallos == 3


# ----------------------------------------------------- pasada completa

def test_una_pasada_perfecta_de_punta_a_punta():
    """Integracion: la sesion con detecciones perfectas acierta todo."""
    pista = cargar("pistas/ejercicios/02_escala_do_mayor.json")
    s = Sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    detecciones = generar_detecciones(pista, PERFILES["perfecto"])
    pendientes = list(detecciones)
    paso = 1.0 / 60
    from nucleo.evaluador import RETARDO_MOTOR_S
    cuadro = 0
    tope = int(60 * (pista.duracion + 3.0 + RETARDO_MOTOR_S + 2.0))
    while s.estado == JUGANDO and cuadro < tope:
        t_audio = cuadro * paso
        t_pista = t_audio - 3.0
        listos = [d for d in pendientes if d.t + RETARDO_MOTOR_S <= t_pista]
        pendientes = [d for d in pendientes if d not in listos]
        s.avanzar(t_audio, [AtaqueFalso(d.t + 3.0, d.f0) for d in listos])
        cuadro += 1
    assert s.estado == RESULTADOS
    assert s.resumen.aciertos == s.resumen.total == len(pista.eventos)
    assert s.resumen.fallos == 0
    assert s.puntaje > 0


# --------------------------------------------- compensacion personal

def test_el_desfase_corre_las_detecciones_antes_de_comparar():
    """Quien toca 73 ms adelantado, con --desfase-ms 73 queda centrado."""
    from audio.notas import midi_a_hz
    adelanto = 0.073
    for desfase, esperado in ((0.0, -adelanto), (adelanto, 0.0)):
        s = sesion(ventana_vista_s=3.0,
                   ajustes=Ajustes(desfase_notas_ms=1000 * desfase))
        s.empezar(0.0)
        t = 3.0 - adelanto                      # se toca antes de tiempo
        s.avanzar(3.0, [AtaqueFalso(t, midi_a_hz(40))])
        assert s.resumen.aciertos == 1
        assert s.resumen.error_temporal_medio_s == pytest.approx(esperado,
                                                                 abs=1e-9)


def tocar_notas_corridas(adelanto, desfase=0.0, cantidad=6):
    """Toca una pista de notas sueltas, todas `adelanto` segundos antes."""
    from audio.notas import midi_a_hz
    pista = pista_simple(cantidad=cantidad, paso=1.0)
    s = sesion([pista], ventana_vista_s=3.0,
               ajustes=Ajustes(desfase_notas_ms=1000 * desfase))
    s.empezar(0.0)
    for evento in pista.eventos:
        t = 3.0 + evento.t
        s.avanzar(t, [AtaqueFalso(t - adelanto, midi_a_hz(evento.midi))])
    s.avanzar(1000.0)
    return s


def tocar_pista_mixta(adelanto_notas, adelanto_acordes, desfase_acorde=0.0):
    """La pista 4, con notas y rasgueos corridos cada uno a su manera."""
    from audio.notas import midi_a_hz
    from nucleo.simulacion import energias_de
    pista = cargar("pistas/ejercicios/04_acordes_y_melodia.json")
    s = sesion([pista], ventana_vista_s=3.0,
               ajustes=Ajustes(desfase_acordes_ms=1000 * desfase_acorde))
    s.empezar(0.0)
    for evento in pista.eventos:
        t = 3.0 + evento.t
        if evento.tipo == "acorde":
            ataque = AtaqueFalso(t - adelanto_acordes,
                                 energias=energias_de(evento.notas))
        else:
            ataque = AtaqueFalso(t - adelanto_notas, midi_a_hz(evento.midi))
        s.avanzar(t, [ataque])
    s.avanzar(1000.0)
    return s


def test_el_desfase_sugerido_centra_el_sesgo():
    assert tocar_notas_corridas(0.073).desfase_sugerido_notas_ms == 73


def test_el_desfase_sugerido_es_acumulativo():
    """Sirve tal cual aunque la pasada ya viniera con desfase aplicado.

    Si no acumulara, cada pasada propondria una correccion sobre la anterior
    y el valor oscilaria en vez de converger.
    """
    s = tocar_notas_corridas(0.120, desfase=0.030)
    assert s.desfase_sugerido_notas_ms == 120


def test_un_desfase_chico_no_se_sugiere():
    """Es lo que paso con la guitarra real: 26 ms con seis notas.

    El detector ya tiene unos 20 ms de error propio y una pasada corta suma
    jitter; sugerir compensar eso seria ajustar ruido.
    """
    assert tocar_notas_corridas(0.026).desfase_sugerido_notas_ms is None


def test_con_pocos_aciertos_no_se_sugiere_nada():
    assert tocar_notas_corridas(0.073, cantidad=3).desfase_sugerido_notas_ms is None


def test_sin_aciertos_no_hay_desfase_que_sugerir():
    s = sesion()
    s.empezar(0.0)
    s.avanzar(1000.0)
    assert s.resumen.aciertos == 0
    assert s.desfase_sugerido_notas_ms is None
    assert s.desfase_sugerido_acordes_ms is None


def test_notas_y_rasgueos_se_miden_y_se_sugieren_por_separado():
    """El caso real: notas sueltas casi a tiempo, rasgueos 109 ms adelante.

    Con un desfase unico calibrado con acordes, las notas quedarian unos
    90 ms tarde. Por eso cada tipo tiene el suyo.
    """
    s = tocar_pista_mixta(adelanto_notas=0.010, adelanto_acordes=0.109)
    resumen = s.resumen
    assert resumen.aciertos == resumen.total
    assert resumen.error_temporal_notas_s == pytest.approx(-0.010, abs=1e-6)
    assert resumen.error_temporal_acordes_s == pytest.approx(-0.109, abs=1e-6)
    assert s.desfase_sugerido_notas_ms is None
    assert s.desfase_sugerido_acordes_ms == 109


def test_compensar_los_acordes_no_mueve_las_notas():
    s = tocar_pista_mixta(adelanto_notas=0.010, adelanto_acordes=0.109,
                          desfase_acorde=0.109)
    resumen = s.resumen
    assert resumen.error_temporal_acordes_s == pytest.approx(0.0, abs=1e-6)
    assert resumen.error_temporal_notas_s == pytest.approx(-0.010, abs=1e-6)
    assert s.desfase_sugerido_acordes_ms is None


def test_una_nota_que_no_suena_clara_lo_dice():
    """Antes salia "rasgueo de mas" aunque hubiera una nota pedida ahi mismo."""
    from nucleo.simulacion import energias_de
    s = sesion(ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, energias=energias_de([40]))])
    assert "no sono clara" in [a.texto for a in s.avisos_vigentes()]


# ------------------------------------------------------- diagrama de acorde

def test_una_pista_de_solo_punteo_no_tiene_acorde_que_mostrar():
    s = sesion([cargar("pistas/ejercicios/02_escala_do_mayor.json")], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)
    assert s.acorde_a_la_vista() is None


def test_el_diagrama_muestra_el_acorde_que_viene():
    """Desde el arranque, antes incluso de que el acorde entre en pantalla."""
    pista = cargar("pistas/ejercicios/04_acordes_y_melodia.json")
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0)
    primero = next(e for e in pista.eventos if e.tipo == "acorde")
    assert s.acorde_a_la_vista() is primero


def test_el_acorde_sigue_visible_un_rato_despues_de_tocarlo():
    """Para poder comprobar la posicion de la mano recien hecha."""
    pista = cargar("pistas/ejercicios/04_acordes_y_melodia.json")
    primero = next(e for e in pista.eventos if e.tipo == "acorde")
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0 + primero.t + 0.3)
    assert s.acorde_a_la_vista() is primero


def test_el_diagrama_pasa_al_acorde_siguiente():
    pista = cargar("pistas/ejercicios/04_acordes_y_melodia.json")
    acordes = [e for e in pista.eventos if e.tipo == "acorde"]
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0 + acordes[0].t + 1.0)   # el primero ya quedo atras
    assert s.acorde_a_la_vista() is acordes[1]


def test_al_final_de_la_pista_ya_no_hay_acorde():
    pista = cargar("pistas/ejercicios/04_acordes_y_melodia.json")
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0 + pista.duracion + 1.0)
    assert s.acorde_a_la_vista() is None


# --------------------------------------------------------- rasgueo de acordes

def energias_de_acorde(midis):
    from nucleo.simulacion import energias_de
    return energias_de(midis)


def test_un_rasgueo_correcto_acierta_el_acorde():
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    primero = pista.eventos[0]
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    t = 3.0 + primero.t
    s.avanzar(t, [AtaqueFalso(t, energias=energias_de_acorde(primero.notas))])
    assert s.resumen.aciertos == 1
    assert s.avisos_vigentes()[0].texto == "PERFECTO"


def test_un_acorde_con_una_cuerda_floja_avisa_cual():
    """La devolucion que sirve para aprender es que cuerda no sono."""
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    primero = pista.eventos[0]           # Em: 6a 5a 4a 3a 2a 1a
    sin_la_tercera = [m for m in primero.notas if m != 55]
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    t = 3.0 + primero.t
    s.avanzar(t, [AtaqueFalso(t, energias=energias_de_acorde(sin_la_tercera))])
    textos = [a.texto for a in s.avisos_vigentes()]
    assert any("3a" in texto for texto in textos), textos


def test_si_falta_una_cuerda_igual_dice_si_fue_a_tiempo():
    """Con el microfono de la laptop la 6a de un Em casi nunca llega: si eso
    tapara el tiempo, el modo ritmo no diria nunca si fue pronto o tarde."""
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    primero = pista.eventos[0]           # Em
    sin_la_sexta = [m for m in primero.notas if m != 40]
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    t = 3.0 + primero.t + 0.15
    s.avanzar(t + 0.01, [AtaqueFalso(t, energias=energias_de_acorde(sin_la_sexta))])
    assert s.avisos_vigentes()[0].texto == "TARDE, falta 6a"


def test_un_acorde_mal_armado_avisa_las_cuerdas_graves_que_faltan():
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    primero = pista.eventos[0]
    solo_agudas = list(primero.notas)[2:]
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    t = 3.0 + primero.t
    s.avanzar(t, [AtaqueFalso(t, energias=energias_de_acorde(solo_agudas))])
    s.avanzar(1000.0)
    assert s.resumen.aciertos == 0
    assert s.resumen.extras == 1


def test_un_rasgueo_sin_evento_cerca_no_revienta():
    """Antes el aviso de nota de mas leia la frecuencia, que en un rasgueo
    viene en None."""
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    s = sesion([pista], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0 + 1.0,
              [AtaqueFalso(3.0 + 1.0, energias=energias_de_acorde([40, 47]))])
    assert any("rasgueo" in a.texto or "falta" in a.texto
               for a in s.avisos_vigentes())


# ---------------------------------------------------------- golpes de rasgueo

def con_golpes():
    """Em en 0 tocado en una D, y golpes U en 0.5 y D en 1.0."""
    return Pista(titulo="rasgueo", bpm=60, eventos=(
        EventoAcorde(t=0.0, dur=2.0, nombre="Em",
                     notas=(40, 47, 52, 55, 59, 64), golpe="D"),
        EventoGolpe(t=0.5, golpe="U"), EventoGolpe(t=1.0, golpe="D>")))


def test_los_golpes_van_en_su_columna_y_no_entre_las_notas():
    s = sesion([con_golpes()], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(1.5)
    assert [v.evento.tipo for v in s.notas_en_vista()] == ["acorde"]
    assert [(v.indice, v.golpe, v.restante, v.estado)
            for v in s.golpes_en_vista()] == [
        (0, "D", 1.5, PENDIENTE), (1, "U", 2.0, PENDIENTE),
        (2, "D>", 2.5, PENDIENTE)]


def test_un_golpe_no_da_puntos_ni_aviso_y_queda_marcado():
    em = energias_de_acorde((40, 47, 52, 55, 59, 64))
    s = sesion([con_golpes()], ventana_vista_s=3.0)
    s.empezar(0.0)
    s.avanzar(3.0, [AtaqueFalso(3.0, energias=em)])
    antes = (s.puntaje, s.avisos_vigentes())
    s.avanzar(3.5, [AtaqueFalso(3.5, energias=em)])
    assert (s.puntaje, s.avisos_vigentes()) == antes
    assert {v.indice: v.estado for v in s.golpes_en_vista()} == {
        0: ACERTADA, 1: ACERTADA, 2: PENDIENTE}
    s.avanzar(3.0 + 1.5)                            # el de 1.0 se pierde
    assert {v.indice: v.estado for v in s.golpes_en_vista()} == {2: FALLADA}
    assert all(a.t_pista < 0.5 for a in s.avisos_vigentes())
    assert (s.resumen.racha, s.resumen.fallos) == (1, 0)


# ------------------------------------------------------------------ ajustes

def test_los_ajustes_se_abren_solo_desde_el_menu():
    s = sesion()
    s.abrir_ajustes()
    assert s.estado == AJUSTES
    s.al_menu()
    s.empezar(0.0)
    s.abrir_ajustes()
    assert s.estado == JUGANDO


def test_en_los_ajustes_las_flechas_eligen_ajuste_y_no_pista():
    s = sesion([pista_simple(), pista_simple()])
    s.abrir_ajustes()
    s.mover_seleccion(1)
    assert s.fila_ajuste == 1 and s.seleccion == 0
    s.mover_seleccion(-2)
    assert s.fila_ajuste == len(FILAS) - 1


def test_un_ajuste_cambiado_vale_para_la_proxima_pasada():
    s = sesion()
    s.abrir_ajustes()
    s.fila_ajuste = [fila.campo for fila in FILAS].index("tolerancia_cents")
    s.cambiar_ajuste(2)
    assert s.ajustes.tolerancia_cents == 45
    assert s.tolerancias.cents == 45
    s.al_menu()
    s.empezar(0.0)
    # Una nota 40 cents alta ya no es nota de mas.
    from audio.notas import midi_a_hz
    s.avanzar(3.0, [AtaqueFalso(3.0, midi_a_hz(40.4))])
    s.avanzar(3.5)
    assert s.resumen.aciertos == 1


def test_cambiar_un_ajuste_fuera_de_la_pantalla_no_hace_nada():
    s = sesion()
    s.cambiar_ajuste(1)
    assert s.ajustes == Ajustes()


def test_los_desfases_salen_de_los_ajustes():
    s = sesion(ajustes=Ajustes(desfase_notas_ms=20, desfase_acordes_ms=105,
                               espera_s=4))
    assert s.desfase_s == pytest.approx(0.020)
    assert s.desfase_acorde_s == pytest.approx(0.105)
    assert s.espera_s == 4


# -------------------------------------------------------------- calibracion

def marco(t, nivel=0.02, f0=0.0, confianza=0.0):
    from audio.analizador import MarcoAnalizado
    return MarcoAnalizado(t, nivel, f0, confianza, 0.0, 0.0)


def test_la_calibracion_escucha_sin_empezar_ninguna_pista():
    from audio.notas import midi_a_hz
    s = sesion()
    s.abrir_calibracion()
    assert s.estado == CALIBRACION
    resultados = s.avanzar(1.0, [AtaqueFalso(1.0, midi_a_hz(40))],
                           marco(1.0, f0=midi_a_hz(40), confianza=0.95))
    assert resultados == ()
    assert s.escucha.afinador.nombre == "E2"
    assert s.escucha.golpe.nota == "E2"
    assert s.resumen is None


def test_la_calibracion_usa_la_puerta_de_los_ajustes():
    s = sesion(ajustes=Ajustes(umbral_ruido=0.01))
    s.abrir_calibracion()
    s.avanzar(1.0, (), marco(1.0, nivel=0.005))
    assert s.escucha.silencio
    s.avanzar(1.1, (), marco(1.1, nivel=0.02))
    assert not s.escucha.silencio


def test_entrar_a_la_calibracion_empieza_de_cero():
    from audio.notas import midi_a_hz
    s = sesion()
    s.abrir_calibracion()
    s.avanzar(5.0, (), marco(5.0, f0=midi_a_hz(45), confianza=0.95))
    s.al_menu()
    s.abrir_calibracion()
    assert all(lectura.cents is None for lectura in s.escucha.cuerdas)


def medir_sala(s, silencio=0.001, guitarra=0.02):
    from juego.escucha import DURACION_S, GUITARRA, PREPARACION_S, SILENCIO
    s.medir_ruido()
    t = 0.0
    for nivel, etapa in ((silencio, SILENCIO), (guitarra, GUITARRA)):
        fin = t + PREPARACION_S + DURACION_S[etapa] + 0.1
        while t < fin:
            t += 0.02
            s.avanzar(t, (), marco(t, nivel=nivel))


def test_la_puerta_sugerida_se_usa_solo_al_pedirlo():
    s = sesion()
    s.abrir_calibracion()
    medir_sala(s)
    sugerida = s.escucha.puerta.umbral
    assert s.ajustes.umbral_ruido == Ajustes().umbral_ruido
    assert not s.puerta_aplicada
    s.aplicar_puerta()
    assert s.ajustes.umbral_ruido == pytest.approx(sugerida, rel=1e-3)
    assert s.puerta_aplicada


def test_sin_medicion_no_hay_puerta_que_aplicar():
    s = sesion()
    s.abrir_calibracion()
    s.aplicar_puerta()
    assert s.ajustes == Ajustes()
    assert not s.puerta_aplicada


# ---------------------------------------------------- desfase desde resultados

def test_el_desfase_sugerido_se_pone_en_los_ajustes():
    s = tocar_notas_corridas(0.073)
    assert s.estado == RESULTADOS
    s.aplicar_desfase()
    assert s.ajustes.desfase_notas_ms == 73
    assert s.desfase_aplicado
    # La sugerencia sigue siendo la de la pasada, no una correccion encima.
    assert s.desfase_sugerido_notas_ms == 73
    s.reintentar(0.0)
    assert not s.desfase_aplicado


def test_el_desfase_de_los_acordes_va_aparte():
    s = tocar_pista_mixta(adelanto_notas=0.010, adelanto_acordes=0.109)
    s.aplicar_desfase()
    assert s.ajustes.desfase_acordes_ms == 109
    assert s.ajustes.desfase_notas_ms == 0


def test_sin_sugerencia_no_se_toca_el_desfase():
    s = tocar_notas_corridas(0.010)
    s.aplicar_desfase()
    assert s.ajustes.desfase_notas_ms == 0
    assert not s.desfase_aplicado


def test_en_el_modo_espera_no_se_aplica_desfase():
    """En el modo espera el tiempo no se califica: no hay desfase que medir."""
    s = tocar_notas_corridas(0.073)
    s.modo = "espera"
    s.aplicar_desfase()
    assert s.ajustes.desfase_notas_ms == 0


def _con_gm():
    from nucleo.compases import cargar_canciones, desde_dict
    return desde_dict({"bpm": 60, "secciones": [
        {"nombre": "A", "compases": [["Gm"]]}],
        "rasgueo": {"subdivision": 8, "golpes": ["D", "U"]}},
        cargar_canciones())


def test_f_en_el_menu_pasa_a_facil_y_vuelve():
    s = sesion([_con_gm()])
    assert len(s.pista_actual.eventos[0].notas) == 6
    s.cambiar_dificultad()
    assert s.ajustes.facil == 1
    assert s.pista_actual.eventos[0].notas == (50, 58, 62, 67)
    assert all(e.golpe.startswith("D") for e in s.pista_actual.eventos
               if e.tipo == "golpe")
    s.cambiar_dificultad()
    assert len(s.pista_actual.eventos[0].notas) == 6


def test_la_dificultad_no_cambia_en_medio_de_la_pista():
    s = sesion([_con_gm()])
    s.empezar(0.0)
    s.cambiar_dificultad()
    assert s.ajustes.facil == 0


def test_en_facil_se_juega_la_pista_facil():
    s = sesion([_con_gm()], ajustes=Ajustes(facil=1))
    s.empezar(0.0)
    assert s._evaluador.pista.eventos[0].notas == (50, 58, 62, 67)


def test_v_en_el_menu_baja_la_velocidad_y_vuelve_a_cien():
    s = sesion([_con_gm()])
    golpe = [e.t for e in s.pista_actual.eventos if e.tipo == "golpe"][1]
    s.bajar_velocidad()
    assert s.ajustes.velocidad == 90
    assert [e.t for e in s.pista_actual.eventos
            if e.tipo == "golpe"][1] == pytest.approx(golpe / 0.9)
    for _ in range(4):
        s.bajar_velocidad()
    assert s.ajustes.velocidad == 50
    s.bajar_velocidad()
    assert s.ajustes.velocidad == 100


def test_facil_y_lento_a_la_vez():
    s = sesion([_con_gm()])
    s.cambiar_dificultad()
    s.bajar_velocidad()
    pista = s.pista_actual
    assert pista.eventos[0].notas == (50, 58, 62, 67)
    assert pista.bpm == pytest.approx(54)
