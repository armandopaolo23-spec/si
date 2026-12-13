"""Pruebas de la recomendacion de umbrales. Funciones puras sobre numeros."""

import pytest

from audio.calibracion import (GOLPES_PARA_RESONANCIAS,
                               SEPARACION_FLUJO_MINIMA, Estadisticas,
                               encontrar_resonancias, estadisticas, recomendar)

# Medidas tipicas de un microfono que separa bien la guitarra del ruido.
SANO = dict(
    nivel_silencio=Estadisticas(0.0012, 0.0018, 0.0020, 0.0030),
    nivel_tocando=Estadisticas(0.0450, 0.0700, 0.0800, 0.0900),
    flujo_silencio=Estadisticas(0.5, 1.1, 1.3, 1.6),
    flujo_tocando=Estadisticas(0.5, 1.3, 28.0, 56.0),
)


def test_estadisticas_de_serie_vacia():
    assert estadisticas([]) == Estadisticas(0.0, 0.0, 0.0, 0.0)


def test_estadisticas_basicas():
    e = estadisticas([1.0, 2.0, 3.0, 4.0, 100.0])
    assert e.mediana == 3.0
    assert e.maximo == 100.0
    assert e.mediana < e.p95 < e.p99 < e.maximo


def test_el_flujo_se_mide_con_p99_porque_los_ataques_son_escasos():
    """Los ataques ocupan ~1 de cada 100 ventanas: el p95 no los ve.

    Serie que imita una sesion real: sostenido en 0.5 y unos pocos picos de
    ataque en 30. El p95 cae en el sostenido y el p99 captura los picos.
    """
    serie = [0.5] * 97 + [30.0] * 3
    e = estadisticas(serie)
    assert e.p95 == pytest.approx(0.5, abs=0.1)
    assert e.p99 == pytest.approx(30.0, abs=0.1)


def test_microfono_sano_no_genera_avisos():
    r = recomendar(**SANO)
    assert r.avisos == ()
    assert r.separacion_nivel > 10.0
    # El umbral tiene que caer entre el ruido y la guitarra.
    assert SANO["nivel_silencio"].p95 < r.umbral < SANO["nivel_tocando"].mediana


def test_el_umbral_nunca_queda_por_encima_del_nivel_de_la_guitarra():
    """Un umbral asi dejaria el detector sordo, que es el peor resultado."""
    for nivel_tocando in (Estadisticas(0.032, 0.05, 0.06, 0.07),
                          Estadisticas(0.0020, 0.003, 0.0035, 0.004),
                          Estadisticas(0.0013, 0.002, 0.0025, 0.003)):
        r = recomendar(nivel_silencio=Estadisticas(0.018, 0.030, 0.036, 0.042),
                       nivel_tocando=nivel_tocando,
                       flujo_silencio=SANO["flujo_silencio"],
                       flujo_tocando=SANO["flujo_tocando"])
        assert r.umbral < nivel_tocando.mediana


def test_avisa_cuando_el_ruido_de_sala_tapa_la_guitarra():
    r = recomendar(nivel_silencio=Estadisticas(0.018, 0.030, 0.036, 0.042),
                   nivel_tocando=Estadisticas(0.032, 0.05, 0.06, 0.07),
                   flujo_silencio=SANO["flujo_silencio"],
                   flujo_tocando=SANO["flujo_tocando"])
    assert r.separacion_nivel < 1.5
    assert any("ruido de sala" in aviso for aviso in r.avisos)


def test_avisa_cuando_el_flujo_no_separa_los_ataques():
    r = recomendar(nivel_silencio=SANO["nivel_silencio"],
                   nivel_tocando=SANO["nivel_tocando"],
                   flujo_silencio=Estadisticas(2.4, 8.9, 11.0, 14.2),
                   flujo_tocando=Estadisticas(3.1, 7.0, 8.0, 20.0))
    assert r.separacion_flujo < SEPARACION_FLUJO_MINIMA
    assert any("flujo espectral" in aviso for aviso in r.avisos)


def test_el_factor_sugerido_queda_en_rango_usable():
    for flujo_tocando in (Estadisticas(1.0, 2.0, 2.5, 3.0),
                          Estadisticas(0.5, 1.3, 28.0, 48.0),
                          Estadisticas(50.0, 900.0, 9000.0, 12000.0)):
        r = recomendar(nivel_silencio=SANO["nivel_silencio"],
                       nivel_tocando=SANO["nivel_tocando"],
                       flujo_silencio=SANO["flujo_silencio"],
                       flujo_tocando=flujo_tocando)
        assert 2.0 <= r.factor <= 12.0


def test_no_divide_por_cero_con_medidas_en_cero():
    cero = Estadisticas(0.0, 0.0, 0.0, 0.0)
    r = recomendar(cero, cero, cero, cero)
    assert r.umbral >= 0.0
    assert 2.0 <= r.factor <= 12.0
    assert r.avisos  # tiene que quejarse, no devolver numeros como si nada


# ------------------------------------------------------------ resonancias

def golpe_apagado(numero, *extra):
    """Los picos de un rasgueo con las cuerdas apagadas: la caja en 115.5 y
    216 Hz, corridas un poco de golpe a golpe, mas lo que se pase."""
    corrimiento = (numero % 3 - 1) * 0.4
    return ((115.5 + corrimiento, 1.0), (216.0 - corrimiento, 0.6), *extra)


def test_encuentra_lo_que_suena_en_todos_los_golpes():
    golpes = [golpe_apagado(n) for n in range(6)]
    assert encontrar_resonancias(golpes) == pytest.approx((115.5, 216.0),
                                                          abs=0.5)


def test_un_armonico_que_aparece_en_un_solo_golpe_no_es_resonancia():
    """Rozar una cuerda en el traste 12 la deja sonar: cambia de golpe a
    golpe, y la caja no."""
    golpes = [golpe_apagado(n) for n in range(6)]
    golpes[2] = golpe_apagado(2, (220.0, 0.9))
    assert len(encontrar_resonancias(golpes)) == 2


def test_lo_debil_y_lo_agudo_no_cuentan():
    golpes = [golpe_apagado(n, (150.0, 0.05), (400.0, 1.0)) for n in range(6)]
    assert encontrar_resonancias(golpes) == pytest.approx((115.5, 216.0),
                                                          abs=0.5)


def test_picos_cercanos_no_se_encadenan_en_uno_solo():
    """De 195 a 216 Hz, picos cada 20 cents: si se agruparan contra el
    ultimo, todo eso seria una sola resonancia en el medio."""
    escalera = tuple((195.0 * 2 ** (20 * i / 1200), 1.0) for i in range(10))
    golpes = [escalera for _ in range(6)]
    assert len(encontrar_resonancias(golpes)) == 3   # las mas constantes


def test_con_pocos_golpes_no_dice_nada():
    golpes = [golpe_apagado(n) for n in range(GOLPES_PARA_RESONANCIAS - 1)]
    assert encontrar_resonancias(golpes + [(), ()]) == ()
