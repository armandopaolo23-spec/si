"""Pruebas del modo espera: la pista se detiene hasta que suena bien.

Las del evaluador y la sesion usan detecciones inventadas. La ultima toca el
ejercicio de Em, Am y B7 con audio sintetizado y un jugador que reacciona a
lo que muestra el juego, como lo haria una persona.
"""

import numpy as np
import pytest

from audio.analizador import SALTO, Analizador
from audio.notas import midi_a_hz
from juego.ajustes import Ajustes
from juego.sesion import (ESPERA, FALLADA, JUGANDO, MENU, RESULTADOS, RITMO,
                          Sesion)
from nucleo.compases import cargar
from nucleo.evaluador import (ACIERTO, ACORDE_INCOMPLETO, AFINACION, EXTRA,
                              FALLO, GOLPE_A_TIEMPO, GOLPE_PERDIDO, INTENTO,
                              SIN_EVENTO,
                              Deteccion, EvaluadorEspera)
from nucleo.pista import EventoAcorde, EventoGolpe, Pista, desde_dict
from nucleo.simulacion import energias_de
from tests.sintesis import SR, pulsacion

VISTA = 3.0
EM = (40, 47, 52, 55, 59, 64)
AM = (45, 52, 57, 60, 64)


def pista_de(*eventos):
    return desde_dict({"titulo": "prueba", "bpm": 60, "eventos": list(eventos)})


def nota(t, midi):
    return {"t": t, "dur": 1.0, "tipo": "nota", "midi": midi}


def acorde(t, notas, nombre):
    return {"t": t, "dur": 2.0, "tipo": "acorde", "nombre": nombre,
            "notas": list(notas)}


def tocada(t, midi, cents=0.0):
    return Deteccion(t=t, f0=midi_a_hz(midi) * 2.0 ** (cents / 1200.0))


def rasgueo(t, notas):
    return Deteccion(t=t, energias=energias_de(notas))


def tipos(resultados):
    return [r.tipo for r in resultados]


# ---------------------------------------------------------------- evaluador

def test_la_pista_se_detiene_en_el_primer_evento_pendiente():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40), nota(2.0, 45)))
    assert ev.t_detencion == 1.0
    ev.avanzar(1.0, [tocada(1.0, 40)])
    assert ev.t_detencion == 2.0
    ev.avanzar(2.0, [tocada(2.0, 45)])
    assert ev.t_detencion is None
    assert ev.terminado


def test_esperando_vale_lo_que_suene_aunque_sea_mucho_despues():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)))
    # La pista quedo detenida en 1.0; el golpe llego con un timestamp
    # cualquiera, porque mientras se espera no se mira.
    resultados = ev.avanzar(1.0, [tocada(0.7, 40)], esperado_s=6.0)
    assert tipos(resultados) == [ACIERTO]


def test_el_tiempo_no_se_califica():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40), acorde(3.0, EM, "Em")))
    ev.avanzar(1.0, [tocada(0.8, 40)], esperado_s=4.0)
    ev.avanzar(3.0, [rasgueo(2.9, EM)], esperado_s=2.0)
    resumen = ev.resumen
    assert resumen.aciertos == 2
    assert resumen.error_temporal_notas_s == 0.0
    assert resumen.error_temporal_acordes_s == 0.0


def test_un_intento_desafinado_avisa_y_sigue_esperando():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)))
    resultados = ev.avanzar(1.0, [tocada(1.0, 40, cents=60)])
    assert tipos(resultados) == [INTENTO]
    assert resultados[0].motivo == AFINACION
    assert resultados[0].error_cents == pytest.approx(60)
    assert ev.eventos_pendientes() == (0,)
    assert tipos(ev.avanzar(1.0, [tocada(1.0, 40)])) == [ACIERTO]


def test_un_acorde_incompleto_dice_que_falto_y_sigue_esperando():
    ev = EvaluadorEspera(pista_de(acorde(1.0, EM, "Em")))
    sin_graves = tuple(m for m in EM if m not in (40, 47))
    resultados = ev.avanzar(1.0, [rasgueo(1.0, sin_graves)])
    assert tipos(resultados) == [INTENTO]
    assert resultados[0].motivo == ACORDE_INCOMPLETO
    assert set(resultados[0].faltantes) == {40, 47}
    assert ev.eventos_pendientes() == (0,)


def test_otro_acorde_no_sirve():
    ev = EvaluadorEspera(pista_de(acorde(1.0, EM, "Em")))
    resultados = ev.avanzar(1.0, [rasgueo(1.0, AM)])
    assert tipos(resultados) == [INTENTO]
    assert ev.eventos_pendientes() == (0,)


def test_los_intentos_se_cuentan_aparte_de_las_notas_de_mas():
    """Con la pista detenida quien toca sigue rasgueando mientras busca el
    acorde, y los golpes hacia arriba no tocan los bajos: nada de eso es una
    nota de mas."""
    ev = EvaluadorEspera(pista_de(acorde(1.0, EM, "Em")))
    arriba = tuple(m for m in EM if m not in (40, 47))
    ev.avanzar(1.0, [rasgueo(1.0, arriba)], esperado_s=0.5)
    ev.avanzar(1.0, [rasgueo(1.0, AM)], esperado_s=1.0)
    resumen = ev.resumen
    assert (resumen.intentos, resumen.extras) == (2, 0)
    assert resumen.extras_por_motivo == {}
    assert tipos(ev.avanzar(1.0, [rasgueo(1.0, EM)], esperado_s=1.5)) == [
        ACIERTO]


def test_fallar_antes_de_detenerse_si_es_de_mas():
    """Dentro de la ventana pero con la pista todavia andando no es un
    intento: es lo mismo que en el modo ritmo."""
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)))
    resultados = ev.avanzar(0.95, [tocada(0.9, 40, cents=60)])
    assert tipos(resultados) == [EXTRA]
    assert (ev.resumen.extras, ev.resumen.intentos) == (1, 0)


def test_un_intento_no_corta_la_racha_pero_saltear_si():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40), nota(2.0, 45), nota(3.0, 50)),
                         espera_s=5.0)
    ev.avanzar(1.0, [tocada(1.0, 40)])
    ev.avanzar(2.0, [tocada(2.0, 45, cents=80)])     # intento fallido
    ev.avanzar(2.0, [tocada(2.0, 45)])
    assert ev.resumen.racha == 2
    assert ev.resumen.intentos == 1
    ev.avanzar(3.0, esperado_s=5.0)                  # se acabo la espera
    assert ev.resumen.racha == 0
    assert ev.resumen.fallos == 1


def test_cuando_se_acaba_la_espera_es_fallo_y_sigue():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40), nota(2.0, 45)), espera_s=3.0)
    assert ev.avanzar(1.0, esperado_s=2.9) == ()
    resultados = ev.avanzar(1.0, esperado_s=3.0)
    assert tipos(resultados) == [FALLO]
    assert resultados[0].indice == 0
    assert ev.t_detencion == 2.0


def test_sin_limite_espera_para_siempre():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)), espera_s=0)
    assert ev.avanzar(1.0, esperado_s=1e6) == ()
    assert ev.eventos_pendientes() == (0,)


def test_antes_de_llegar_vale_la_ventana_de_siempre():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)))
    assert tipos(ev.avanzar(0.95, [tocada(0.9, 40)])) == [ACIERTO]


def test_tocar_demasiado_antes_es_de_mas_y_no_resuelve_el_evento():
    ev = EvaluadorEspera(pista_de(nota(2.0, 40)))
    resultados = ev.avanzar(1.0, [tocada(1.0, 40)])
    assert tipos(resultados) == [EXTRA]
    assert resultados[0].motivo == SIN_EVENTO
    assert ev.eventos_pendientes() == (0,)


def test_se_juzga_solo_el_primer_pendiente():
    """Tocar la nota que viene despues no adelanta nada."""
    ev = EvaluadorEspera(pista_de(nota(1.0, 40), nota(1.5, 45)))
    assert tipos(ev.avanzar(1.0, [tocada(1.0, 45)])) == [INTENTO]
    assert ev.eventos_pendientes() == (0, 1)


def test_terminada_la_pista_lo_que_suene_es_de_mas():
    ev = EvaluadorEspera(pista_de(nota(1.0, 40)))
    ev.avanzar(1.0, [tocada(1.0, 40)])
    assert tipos(ev.avanzar(5.0, [tocada(5.0, 40)])) == [EXTRA]


def con_golpes():
    """Em en 0, golpes en 1 y 2, Am en 3 y un golpe en 4."""
    return Pista(titulo="rasgueo", bpm=60, eventos=(
        EventoAcorde(t=0.0, dur=3.0, nombre="Em", notas=EM, golpe="D"),
        EventoGolpe(t=1.0, golpe="D"), EventoGolpe(t=2.0, golpe="U"),
        EventoAcorde(t=3.0, dur=2.0, nombre="Am", notas=AM, golpe="D"),
        EventoGolpe(t=4.0, golpe="D")))


def test_la_pista_se_detiene_en_los_acordes_y_no_en_los_golpes():
    ev = EvaluadorEspera(con_golpes())
    assert (ev.indice_detencion, ev.t_detencion) == (0, 0.0)
    ev.avanzar(0.0, [rasgueo(0.0, EM)])
    assert (ev.indice_detencion, ev.t_detencion) == (3, 3.0)
    ev.avanzar(3.0, [rasgueo(3.0, AM)])
    assert ev.t_detencion is None


def test_los_golpes_pasan_y_se_juzgan_por_el_tiempo():
    ev = EvaluadorEspera(con_golpes())
    ev.avanzar(0.0, [rasgueo(0.0, EM)])
    assert tipos(ev.avanzar(1.0, [rasgueo(1.0, EM)])) == [GOLPE_A_TIEMPO]
    # El de 2.0 no se toco: se pierde cuando vence su ventana, sin frenar
    # la pista ni cortar la racha.
    assert tipos(ev.avanzar(3.0)) == [GOLPE_PERDIDO]
    resumen = ev.resumen
    assert (resumen.fallos, resumen.racha) == (0, 1)
    assert (resumen.golpes_total, resumen.golpes_a_tiempo) == (3, 1)


def test_un_golpe_que_el_motor_entrega_con_la_pista_detenida_es_golpe():
    """El golpe de 2.0 llega 200 ms tarde, con la pista ya detenida en Am:
    suena a Em, pero no es un intento fallido de Am."""
    ev = EvaluadorEspera(con_golpes())
    ev.avanzar(0.0, [rasgueo(0.0, EM)])
    ev.avanzar(1.0, [rasgueo(1.0, EM)])
    resultados = ev.avanzar(3.0, [rasgueo(2.0, EM)])
    assert tipos(resultados) == [GOLPE_A_TIEMPO]
    assert ev.resumen.extras == 0


def test_con_la_pista_detenida_otro_acorde_sigue_siendo_un_intento():
    ev = EvaluadorEspera(con_golpes())
    ev.avanzar(0.0, [rasgueo(0.0, EM)])
    ev.avanzar(3.0)
    # Detenida, la sesion le pasa el reloj de pista, quieto en 3.0.
    resultados = ev.avanzar(3.0, [rasgueo(3.0, EM)])
    assert tipos(resultados) == [INTENTO]
    assert resultados[0].motivo == ACORDE_INCOMPLETO
    assert ev.indice_detencion == 3


def test_la_espera_vencida_falla_el_acorde_y_no_un_golpe():
    ev = EvaluadorEspera(con_golpes(), espera_s=2.0)
    ev.avanzar(0.0, [rasgueo(0.0, EM)])
    resultados = ev.avanzar(3.5, esperado_s=2.0)
    assert [(r.tipo, r.indice) for r in resultados] == [
        (GOLPE_PERDIDO, 1), (GOLPE_PERDIDO, 2), (FALLO, 3)]


# ------------------------------------------------------------------ sesion

class AtaqueFalso:
    def __init__(self, t, f0=None, energias=None):
        self.t = t
        self.f0 = f0
        self.energias = energias


def en_espera(pista, **kw):
    s = Sesion([pista], ventana_vista_s=VISTA, modo=ESPERA, **kw)
    s.empezar(0.0)
    return s


def test_el_reloj_se_queda_quieto_en_el_evento():
    s = en_espera(pista_de(nota(1.0, 40), nota(2.0, 45)))
    s.avanzar(VISTA + 0.5)
    assert s.t_pista == pytest.approx(0.5)
    assert s.esperando is None
    s.avanzar(VISTA + 6.0)
    assert s.t_pista == pytest.approx(1.0)
    assert s.esperando is s.pista_actual.eventos[0]
    assert s.esperado_s == pytest.approx(5.0)


def test_al_acertar_la_pista_sigue_desde_el_golpe_que_lo_resolvio():
    """No salta los 5 s que estuvo detenida, ni sigue desde que llego la
    deteccion: el golpe sono en VISTA + 6.0 y desde ahi corre el reloj."""
    s = en_espera(pista_de(nota(1.0, 40), nota(5.0, 45)))
    s.avanzar(VISTA + 6.0)                          # detenida 5 s en 1.0
    s.avanzar(VISTA + 6.2, [AtaqueFalso(VISTA + 6.0, f0=midi_a_hz(40))])
    s.avanzar(VISTA + 7.0)
    assert s.t_pista == pytest.approx(2.0)
    assert s.esperando is None


def test_si_el_golpe_sono_antes_de_detenerse_la_detencion_no_cuenta():
    s = en_espera(pista_de(nota(1.0, 40), nota(5.0, 45)))
    s.avanzar(VISTA + 1.1)                          # ya detenida en 1.0
    s.avanzar(VISTA + 1.15, [AtaqueFalso(VISTA + 0.95, f0=midi_a_hz(40))])
    s.avanzar(VISTA + 2.0)
    assert s.t_pista == pytest.approx(2.0)


def test_tras_el_acorde_los_golpes_siguen_el_ritmo_de_quien_toca():
    """Corcheas a 80 bpm: cada golpe vale +-0.19 s. Si el reloj siguiera
    desde que llega la deteccion, 0.2 s despues del golpe, el siguiente
    golpe tocado a ritmo caeria afuera."""
    pista = Pista(titulo="corcheas", bpm=80, eventos=(
        EventoAcorde(t=0.0, dur=1.5, nombre="Em", notas=EM, golpe="D"),
        EventoGolpe(t=0.375, golpe="U"), EventoGolpe(t=0.75, golpe="D")))
    s = en_espera(pista)
    golpe = VISTA + 2.0                             # detenida 2 s en Em
    s.avanzar(golpe)
    s.avanzar(golpe + 0.2, [AtaqueFalso(golpe, energias=energias_de(EM))])
    resultados = s.avanzar(
        golpe + 0.6, [AtaqueFalso(golpe + 0.375, energias=energias_de(EM))])
    assert tipos(resultados) == [GOLPE_A_TIEMPO]
    assert resultados[0].error_s == pytest.approx(0.0, abs=1e-9)


def test_rasguear_hacia_arriba_esperando_avisa_pero_no_es_de_mas():
    """Lo que paso con la guitarra real: la pista se detiene en G y quien
    toca sigue rasgueando abajo y arriba. Los de arriba no tocan los bajos."""
    s = en_espera(pista_de(acorde(1.0, EM, "Em")))
    arriba = tuple(m for m in EM if m not in (40, 47))
    t = VISTA + 1.5                                 # ya detenida en Em
    s.avanzar(t)
    for i in range(4):
        s.avanzar(t + 0.2, [AtaqueFalso(t, energias=energias_de(arriba))])
        t += 0.4
    assert [a.texto for a in s.avisos_vigentes()][-1] == "falta 6a 5a"
    assert (s.resumen.intentos, s.resumen.extras) == (4, 0)
    s.avanzar(t + 0.2, [AtaqueFalso(t, energias=energias_de(EM))])
    s.avanzar(t + 5.0)
    assert s.estado == RESULTADOS
    assert (s.resumen.aciertos, s.resumen.extras) == (1, 0)


def test_un_golpe_con_la_pista_detenida_en_t_cero_cuenta():
    """El ataque llega 200 ms tarde: restando la pausa entera caeria antes
    de t=0 y se descartaria como si se hubiera tocado durante la entrada."""
    s = en_espera(pista_de(acorde(0.0, EM, "Em")))
    s.avanzar(VISTA + 4.0)
    resultados = s.avanzar(VISTA + 4.2,
                           [AtaqueFalso(VISTA + 4.0, energias=energias_de(EM))])
    assert tipos(resultados) == [ACIERTO]


def test_lo_que_suena_durante_la_entrada_sigue_sin_contar():
    s = en_espera(pista_de(nota(1.0, 40)))
    assert s.avanzar(1.0, [AtaqueFalso(1.0, f0=midi_a_hz(40))]) == ()


def test_la_espera_vencida_marca_el_evento_como_fallado():
    s = en_espera(pista_de(nota(1.0, 40), nota(2.0, 45)),
                  ajustes=Ajustes(espera_s=2.0))
    s.avanzar(VISTA + 2.0)
    s.avanzar(VISTA + 3.0)
    assert s.resumen.fallos == 1
    s.avanzar(VISTA + 3.5)
    assert s.t_pista == pytest.approx(1.5)
    vistas = {v.indice: v.estado for v in s.notas_en_vista()}
    assert vistas[0] == FALLADA


def test_al_terminar_pasa_a_resultados():
    s = en_espera(pista_de(nota(1.0, 40)))
    s.avanzar(VISTA + 3.0)
    s.avanzar(VISTA + 3.1, [AtaqueFalso(VISTA + 3.0, f0=midi_a_hz(40))])
    assert s.estado == JUGANDO
    s.avanzar(VISTA + 3.1 + 2.0)
    assert s.estado == RESULTADOS
    assert s.resumen.aciertos == 1


def test_el_modo_se_cambia_solo_desde_el_menu():
    s = Sesion([pista_de(nota(1.0, 40))])
    assert s.modo == RITMO
    s.cambiar_modo()
    assert s.modo == ESPERA
    s.empezar(0.0)
    s.cambiar_modo()
    assert s.modo == ESPERA
    s.al_menu()
    s.cambiar_modo()
    assert s.modo == RITMO
    assert s.estado == MENU


def test_un_modo_desconocido_no_se_acepta():
    with pytest.raises(ValueError):
        Sesion([pista_de(nota(1.0, 40))], modo="rapido")


def test_en_modo_ritmo_la_pista_no_espera():
    s = Sesion([pista_de(nota(1.0, 40))], ventana_vista_s=VISTA)
    s.empezar(0.0)
    s.avanzar(VISTA + 6.0)
    assert s.t_pista == pytest.approx(6.0)
    assert s.esperando is None


def test_el_acorde_siguiente_es_el_que_viene_despues_del_diagrama():
    s = en_espera(cargar("pistas/ejercicio-em-am-b7.json"))
    assert s.acorde_a_la_vista().nombre == "Em"
    assert s.acorde_siguiente().nombre == "Am"
    s.avanzar(VISTA)
    s.avanzar(VISTA + 0.1, [AtaqueFalso(VISTA, energias=energias_de(EM))])
    s.avanzar(VISTA + 3.0)
    assert (s.acorde_a_la_vista().nombre, s.acorde_siguiente().nombre) == (
        "Am", "B7")


# ------------------------------------------------------- de punta a punta

def rasgueada(notas, semilla, retardo=0.018):
    largo = int((2.2 + len(notas) * retardo) * SR)
    x = np.zeros(largo)
    for indice, midi in enumerate(notas):
        golpe = pulsacion(midi_a_hz(midi), 2.2, amplitud=0.12, decaimiento=0.9,
                          recorte_graves=0.6, semilla=semilla * 13 + indice)
        inicio = int(indice * retardo * SR)
        x[inicio:inicio + len(golpe)] += golpe
    return x


@pytest.mark.parametrize("reaccion_s", [0.5, 1.5])
def test_el_ejercicio_en_modo_espera_tocado_con_audio(reaccion_s):
    """Un jugador que espera a ver que pide el juego y recien ahi toca.

    El audio se genera a medida que avanza el juego, porque lo que se toca
    depende de lo que se ve: cuando la pista se detiene, el jugador tarda
    `reaccion_s` en tocar, y si el juego sigue esperando vuelve a probar.
    """
    pista = cargar("pistas/ejercicio-em-am-b7.json")
    sesion = Sesion([pista], ajustes=Ajustes(espera_s=0),
                    ventana_vista_s=VISTA, modo=ESPERA)
    analizador = Analizador()
    sesion.empezar(0.0)
    ruido = np.random.default_rng(0)
    sonidos, n, golpes = [], 0, 0
    esperando_desde, ultimo_intento = {}, {}
    while sesion.estado != RESULTADOS and n < 200 * SR:
        bloque = ruido.normal(0.0, 0.0015, SALTO)
        for inicio, onda in sonidos:
            desde, hasta = max(n, inicio), min(n + SALTO, inicio + len(onda))
            if desde < hasta:
                bloque[desde - n:hasta - n] += onda[desde - inicio:hasta - inicio]
        sonidos = [(i, o) for i, o in sonidos if i + len(o) > n + SALTO]
        n += SALTO
        sesion.avanzar(analizador.t_actual,
                       analizador.procesar(bloque.astype(np.float32)))

        evento, ahora = sesion.esperando, n / SR
        if evento is None:
            continue
        clave = id(evento), sesion.resumen.aciertos
        esperando_desde.setdefault(clave, ahora)
        if (ahora - esperando_desde[clave] >= reaccion_s
                and ahora - ultimo_intento.get(clave, -1e9) >= 1.5):
            ultimo_intento[clave] = ahora
            golpes += 1
            onda = (rasgueada(evento.notas, semilla=golpes)
                    if evento.tipo == "acorde" else
                    pulsacion(midi_a_hz(evento.midi), 1.0, amplitud=0.15,
                              recorte_graves=0.6, semilla=golpes))
            sonidos.append((n, onda))

    resumen = sesion.resumen
    assert sesion.estado == RESULTADOS
    assert resumen.aciertos == resumen.total == 23
    assert resumen.fallos == 0
    # Cada evento se toco una vez: ningun golpe se perdio ni sobro.
    assert golpes == 23
    assert resumen.extras == 0
