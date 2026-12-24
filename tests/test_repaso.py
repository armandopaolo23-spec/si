"""Pausa, repaso de la parte dificil y mejores marcas. Todo sin ventana."""

import pytest

from audio.notas import midi_a_hz
from juego import marcas as formato_marcas
from juego.ajustes import Ajustes
from juego.sesion import (ESPERA, JUGANDO, MENU, REGRESO_PAUSA_S, RESULTADOS,
                          RITMO, Sesion)
from nucleo.letra import LineaLetra
from nucleo.pista import desde_dict
from nucleo.repaso import lo_que_mas_costo, recortar, tramo_dificil

VISTA = 3.0
CUADRO = 1 / 60
MIDIS = (40, 45, 50, 55)


class AtaqueFalso:
    def __init__(self, t, f0):
        self.t, self.f0, self.energias = t, f0, None


def pista_de(cantidad, paso=2.0):
    return desde_dict({"titulo": "prueba", "bpm": 60, "eventos": [
        {"t": i * paso, "dur": 0.5, "tipo": "nota",
         "midi": MIDIS[i % len(MIDIS)]} for i in range(cantidad)]})


def nueva(pista, modo, **opciones):
    opciones.setdefault("ajustes", Ajustes())
    return Sesion([pista], modo=modo, ventana_vista_s=VISTA, **opciones)


def tocar(s, demoras, t=0.0, latencia=0.2, empezar=True):
    """Toca cada nota con su demora, o no la toca si es None.

    Va cuadro por cuadro y cada golpe llega `latencia` despues de sonar,
    como con el motor de audio. En el modo espera la demora se cuenta desde
    que la pista se detiene. Devuelve el reloj de audio al terminar.
    """
    if empezar:
        s.empezar(t)
    pendientes = dict(enumerate(demoras))
    en_camino = []
    while s.estado == JUGANDO:
        for i, demora in list(pendientes.items()):
            evento = s.pista_actual.eventos[i]
            if s.t_pista >= evento.t and not s.pausada:
                del pendientes[i]
                if demora is not None:
                    en_camino.append(AtaqueFalso(t + demora,
                                                 midi_a_hz(evento.midi)))
        listos = [a for a in en_camino if a.t + latencia <= t]
        en_camino = [a for a in en_camino if a.t + latencia > t]
        s.avanzar(t, listos)
        t += CUADRO
        assert t < 1000
    return t


# -------------------------------------------------------------------- pausa

def test_en_pausa_la_pista_no_se_mueve_y_al_seguir_retoma_donde_estaba():
    s = nueva(pista_de(3), RITMO)
    s.empezar(10.0)
    s.avanzar(14.0)
    assert s.t_pista == pytest.approx(1.0)
    s.pausar(14.0)
    s.avanzar(60.0)
    assert s.pausada and s.t_pista == pytest.approx(1.0)
    s.pausar(60.0)
    s.avanzar(61.0)
    assert s.regreso_s == pytest.approx(REGRESO_PAUSA_S - 1.0)
    assert s.t_pista == pytest.approx(1.0)
    s.avanzar(60.0 + REGRESO_PAUSA_S + 0.5)
    assert not s.pausada and s.regreso_s is None
    assert s.t_pista == pytest.approx(1.5)


def test_dos_pausas_se_suman():
    s = nueva(pista_de(8), RITMO)
    s.empezar(0.0)
    for t in (4.0, 20.0):
        s.avanzar(t)
        s.pausar(t)
        s.pausar(t + 5.0)
        s.avanzar(t + 5.0 + REGRESO_PAUSA_S)
    # 28 s de audio, menos 8 de cada pausa y 3 de la entrada.
    assert s.t_pista == pytest.approx(28.0 - 16.0 - VISTA)


def test_apretar_durante_la_cuenta_vuelve_a_la_pausa():
    s = nueva(pista_de(3), RITMO)
    s.empezar(0.0)
    s.avanzar(3.5)
    s.pausar(3.5)
    s.pausar(5.0)
    s.pausar(6.0)
    s.avanzar(100.0)
    assert s.pausada and s.regreso_s is None
    assert s.t_pista == pytest.approx(0.5)


def test_lo_que_suena_en_pausa_no_cuenta_ni_llegando_despues():
    s = nueva(pista_de(3), RITMO)
    s.empezar(0.0)
    s.avanzar(3.5)
    s.pausar(3.5)
    s.avanzar(4.0, [AtaqueFalso(3.9, midi_a_hz(40))])
    s.pausar(4.0)
    fin = 4.0 + REGRESO_PAUSA_S
    s.avanzar(fin + 0.1, [AtaqueFalso(fin - 0.1, midi_a_hz(40))])
    assert s.resumen.extras == 0 and s.resumen.aciertos == 0


def test_lo_que_sono_justo_antes_de_pausar_cuenta():
    s = nueva(pista_de(3), RITMO)
    s.empezar(0.0)
    s.avanzar(3.05)
    s.pausar(3.05)
    s.avanzar(3.2, [AtaqueFalso(3.0, midi_a_hz(40))])
    assert s.resumen.aciertos == 1


def test_en_pausa_no_corre_el_limite_del_modo_espera():
    s = nueva(pista_de(3), ESPERA, ajustes=Ajustes(espera_s=5))
    s.empezar(0.0)
    s.avanzar(3.0)
    s.avanzar(5.0)
    assert s.esperado_s == pytest.approx(2.0)
    s.pausar(5.0)
    s.avanzar(50.0)
    s.pausar(50.0)
    s.avanzar(50.0 + REGRESO_PAUSA_S + 1.0)
    assert s.esperado_s == pytest.approx(3.0)
    assert s.resumen.fallos == 0


def test_un_cuadro_sin_audio_nuevo_no_reinicia_la_espera():
    s = nueva(pista_de(3), ESPERA)
    s.empezar(0.0)
    for t in (3.0, 5.0, 5.0, 6.0):
        s.avanzar(t)
    assert s.esperado_s == pytest.approx(3.0)


@pytest.mark.parametrize("modo", [RITMO, ESPERA])
def test_despues_de_una_pausa_se_sigue_tocando_igual(modo):
    s = nueva(pista_de(6), modo)
    s.empezar(0.0)
    s.pausar(1.0)
    s.avanzar(8.0)
    s.pausar(8.0)
    tocar(s, [0.05] * 6, t=8.0, empezar=False)
    assert s.resumen.aciertos == 6
    assert s.resumen.fallos == s.resumen.extras == 0


def test_empezar_de_nuevo_saca_la_pausa():
    s = nueva(pista_de(3), RITMO)
    s.empezar(0.0)
    s.pausar(4.0)
    s.reintentar(9.0)
    s.avanzar(9.0 + VISTA)
    assert not s.pausada and s.t_pista == pytest.approx(0.0)


def test_la_pausa_solo_existe_jugando():
    s = nueva(pista_de(3), RITMO)
    s.pausar(1.0)
    assert not s.pausada


# ------------------------------------------------------------------- repaso

def test_el_tramo_deja_lo_dificil_en_el_medio():
    pista = pista_de(40)
    primero, ultimo = tramo_dificil(pista, {20: 1})
    assert ultimo - primero == 7           # 15 s a una nota cada 2 s
    assert abs((primero + ultimo) / 2 - 20) <= 1


def test_el_tramo_es_donde_mas_costo_se_junta():
    primero, ultimo = tramo_dificil(pista_de(40), {3: 1, 25: 1, 27: 1})
    assert primero <= 25 and ultimo >= 27


@pytest.mark.parametrize("costosa", [0, 39])
def test_lo_dificil_en_una_punta_tambien_tiene_tramo(costosa):
    primero, ultimo = tramo_dificil(pista_de(40), {costosa: 1})
    assert primero <= costosa <= ultimo


def test_sin_nada_dificil_o_en_una_pista_corta_no_hay_tramo():
    assert tramo_dificil(pista_de(40), {}) is None
    assert tramo_dificil(pista_de(5), {2: 1}) is None


def test_lo_que_mas_costo_junta_por_nombre():
    # Las notas 0 y 4 son la misma, E2.
    assert lo_que_mas_costo(pista_de(8), {0: 1, 4: 1, 1: 1}) == [
        ("E2", 2), ("A2", 1)]


def test_recortar_corre_los_eventos_y_la_letra():
    from dataclasses import replace
    letra = tuple(LineaLetra(texto=f"linea {i}", marcas=((i * 4.0, 0),),
                             fin=i * 4.0 + 4.0) for i in range(5))
    corta = recortar(replace(pista_de(10), letra=letra), 2, 5)
    assert [e.t for e in corta.eventos] == [0.0, 2.0, 4.0, 6.0]
    assert [(l.texto, l.inicio, l.fin) for l in corta.letra] == [
        ("linea 1", 0.0, 4.0), ("linea 2", 4.0, 8.0)]


def test_repasar_toca_solo_la_parte_que_se_fallo():
    s = nueva(pista_de(20), RITMO)
    demoras = [0.0] * 20
    demoras[12] = demoras[13] = None
    t = tocar(s, demoras)
    assert s.estado == RESULTADOS
    assert s.lo_que_mas_costo == [("E2", 1), ("A2", 1)]
    s.repasar(t)
    assert s.estado == JUGANDO and s.repasando
    eventos = s.pista_actual.eventos
    assert len(eventos) == 8 and eventos[0].t == 0.0
    t = tocar(s, [0.0] * 8, t=t, empezar=False)
    assert s.resumen.aciertos == 8
    # R repite el tramo, y al menu vuelve la cancion entera.
    s.reintentar(t)
    assert len(s.pista_actual.eventos) == 8
    s.al_menu()
    assert s.estado == MENU and len(s.pista_actual.eventos) == 20


def test_en_el_modo_espera_cuesta_lo_que_se_tardo_en_encontrar():
    s = nueva(pista_de(20), ESPERA)
    demoras = [0.1] * 20
    demoras[9] = 4.0
    tocar(s, demoras)
    (nombre, segundos), = s.lo_que_mas_costo
    assert nombre == "A2"
    assert segundos == pytest.approx(4.0, abs=0.05)
    # Las demoras normales no son una dificultad, pero suman en la espera.
    # El margen son los dos cuadros que tarda en reaccionar tocar().
    assert s.espera_total_s == pytest.approx(4.0 + 19 * 0.1,
                                             abs=20 * 2 * CUADRO)
    primero, ultimo = s.tramo_para_repasar
    assert primero <= 9 <= ultimo


def test_sin_fallos_no_se_ofrece_repasar():
    s = nueva(pista_de(20), RITMO)
    t = tocar(s, [0.0] * 20)
    assert s.tramo_para_repasar is None
    s.repasar(t)
    assert s.estado == RESULTADOS


# ------------------------------------------------------------------- marcas

def test_la_marca_de_ritmo_solo_se_cambia_por_una_mejor():
    s = nueva(pista_de(4), RITMO)
    assert s.marca is None
    t = tocar(s, [0.0, 0.0, None, None])
    assert s.marca == 50.0 and s.nueva_marca
    primera = s.marcas
    t = tocar(s, [0.0, None, None, None], t=t)
    assert s.marca == 50.0 and not s.nueva_marca
    assert s.marcas is primera
    tocar(s, [0.0] * 4, t=t)
    assert s.marca == 100.0 and s.nueva_marca


def test_en_espera_gana_la_que_espero_menos():
    s = nueva(pista_de(4), ESPERA)
    t = tocar(s, [2.0] * 4)
    lenta = s.marca
    t = tocar(s, [3.0] * 4, t=t)
    assert s.marca == lenta
    tocar(s, [0.5] * 4, t=t)
    assert s.marca < lenta


def test_cada_modo_y_velocidad_tiene_su_marca():
    s = nueva(pista_de(4), RITMO)
    tocar(s, [0.0] * 4)
    s.al_menu()
    s.bajar_velocidad()
    assert s.marca is None
    s.cambiar_modo()
    assert s.marca is None


def test_ni_el_repaso_ni_una_pasada_sin_tocar_dejan_marca():
    s = nueva(pista_de(20), RITMO)
    t = tocar(s, [None] * 20)
    assert s.marca is None
    s.repasar(t)
    tocar(s, [0.0] * 8, t=t, empezar=False)
    assert s.resumen.aciertos == 8 and s.marca is None


def test_las_marcas_se_guardan_y_se_leen(tmp_path):
    ruta = tmp_path / "marcas.json"
    assert formato_marcas.leer(ruta) == ({}, ())
    marcas = {"Una cancion": {formato_marcas.clave(RITMO, False, 70): 87.5}}
    formato_marcas.guardar(marcas, ruta)
    assert formato_marcas.leer(ruta) == (marcas, ())


@pytest.mark.parametrize("texto", ["{ roto", "[1]", '{"a": 3}',
                                   '{"a": {"ritmo normal 100": "mucho"}}'])
def test_un_archivo_de_marcas_roto_se_avisa(tmp_path, texto):
    ruta = tmp_path / "marcas.json"
    ruta.write_text(texto, encoding="utf-8")
    marcas, avisos = formato_marcas.leer(ruta)
    assert marcas == {} and len(avisos) == 1
