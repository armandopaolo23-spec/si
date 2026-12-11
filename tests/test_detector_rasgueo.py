"""El modo rasgueo del diagnostico, con golpes sintetizados."""

import numpy as np
import pytest

from audio.analizador import Analizador
from detector_notas import contar_golpes, modo_rasgueo, programa_rasgueo
from nucleo.acordes import ACORDES_ABIERTOS
from test_acordes import SR, rasgueada
from test_detector_acordes import CapturaFalsa


def test_cada_etapa_tiene_su_cuenta_y_sus_ocho_pulsos():
    avisos, esperados, fin = programa_rasgueo(60)
    primera = [(t, d) for t, d, etapa in esperados if etapa == 1]
    segunda = [(t, d) for t, d, etapa in esperados if etapa == 2]

    # Cuatro pulsos de cuenta y despues uno abajo por pulso.
    assert primera == [(4.0 + i, "abajo") for i in range(8)]
    # Otra cuenta de cuatro y abajo-arriba, el arriba a mitad de pulso.
    assert segunda[:4] == [(16.0, "abajo"), (16.5, "arriba"),
                           (17.0, "abajo"), (17.5, "arriba")]
    assert len(segunda) == 16
    assert fin == 24.0
    assert [t for t, _, _ in avisos] == sorted(t for t, _, _ in avisos)


def test_el_programa_escala_con_el_tempo():
    _, esperados, fin = programa_rasgueo(120)
    assert esperados[0][0] == 2.0
    assert fin == 12.0


def golpes_tocados(retraso, sin=()):
    _, esperados, _ = programa_rasgueo(60)
    return [t + retraso for t, direccion, _ in esperados
            if direccion not in sin], esperados


def test_cuenta_todos_los_golpes_aunque_lleguen_tarde():
    tiempos, esperados = golpes_tocados(0.15)
    conteo, de_mas, retraso, pares = contar_golpes(tiempos, esperados)
    assert conteo == {"abajo": (16, 16), "arriba": (8, 8)}
    assert de_mas == 0
    assert retraso == pytest.approx(0.15)
    assert len(pares) == 24


def test_los_golpes_que_faltan_y_los_de_mas_se_cuentan_aparte():
    tiempos, esperados = golpes_tocados(0.1, sin=("arriba",))
    # Un doble disparo de un golpe y un ruido entre dos pulsos.
    tiempos += [5.1 + 0.3, 9.6]
    conteo, de_mas, _, _ = contar_golpes(tiempos, esperados)
    assert conteo == {"abajo": (16, 16), "arriba": (0, 8)}
    assert de_mas == 2


def test_lo_que_suena_antes_y_despues_de_las_etapas_no_cuenta():
    tiempos, esperados = golpes_tocados(0.0)
    # Tocar durante la primera cuenta o despues del final no es "de mas".
    tiempos += [1.0, 2.0, 30.0]
    _, de_mas, retraso, _ = contar_golpes(tiempos, esperados)
    assert de_mas == 0
    assert retraso == pytest.approx(0.0)


def test_un_golpe_fuera_de_tolerancia_no_se_empareja():
    tiempos, esperados = golpes_tocados(0.0)
    tiempos = [t + (0.35 if i == 0 else 0.0) for i, t in enumerate(tiempos)]
    conteo, de_mas, _, _ = contar_golpes(tiempos, esperados)
    assert conteo["abajo"] == (15, 16)
    assert de_mas == 1


def test_la_corrida_completa_arma_la_tabla(capsys):
    """Abajo: las seis cuerdas de G. Arriba: solo las cuatro agudas, de la
    primera a la cuarta y mas suave, como sale con la mano real."""
    _, esperados, fin = programa_rasgueo(60)
    sol = ACORDES_ABIERTOS["G"]
    muestras = int((fin + 1.5) * SR)
    x = np.zeros(muestras)
    retraso = 0.2
    for indice, (t, direccion, _) in enumerate(esperados):
        if direccion == "abajo":
            x += rasgueada(sol, t + retraso, muestras, semilla=indice + 1)
        else:
            x += rasgueada(sol[::-1][:4], t + retraso, muestras,
                           semilla=indice + 1, amplitud=0.08)
    x += np.random.default_rng(0).normal(0, 0.0015, muestras)
    analizador = Analizador(factor_onset=6.0)

    total = modo_rasgueo(CapturaFalsa(x.astype(np.float32)), analizador,
                         factores=(6.0, 2.0))

    salida = capsys.readouterr().out
    tabla = salida[salida.index("Golpes detectados"):].splitlines()
    assert tabla[1].split() == ["factor", "abajo", "arriba", "de", "mas",
                                "sin", "medir"]
    assert tabla[2].split()[0] == "6.0"
    assert tabla[2].endswith("<- el de hoy")
    assert tabla[3].split() == ["2.0", "16/16", "8/8", "0", "0"]
    assert "Retraso tuyo respecto del aviso: +0.20 s" in salida
    assert "Nivel de los golpes abajo :" in salida
    assert "Nivel de los golpes arriba:" in salida
    # El analizador recibido es el del primer factor: lo que cuenta es suyo.
    assert total == int(tabla[2].split()[1].split("/")[0]) + int(
        tabla[2].split()[2].split("/")[0])
    assert analizador.t_actual >= fin + 1.0
    # Los avisos salieron en orden y llegaron hasta el final.
    assert salida.index("1)") < salida.index("2)") < salida.rindex("listo")
