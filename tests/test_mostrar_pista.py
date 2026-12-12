"""Pruebas de mostrar_pista.py, la revision de una pista desde la terminal."""

import pytest

from mostrar_pista import mostrar, simular
from nucleo.compases import cargar
from nucleo.evaluador import Tolerancias
from nucleo.simulacion import PERFILES

EJERCICIO = "pistas/ejercicio-em-am-b7.json"


def test_la_linea_de_tiempo_lista_y_cuenta_los_golpes(capsys):
    mostrar(cargar(EJERCICIO))
    salida = capsys.readouterr().out
    assert "acorde Em (022000), en el golpe D" in salida
    assert "golpe U" in salida
    assert "Resumen: 4 notas, 19 acordes, 65 golpes mas de rasgueo." in salida
    assert "Rango: E2 a F#4." in salida


@pytest.mark.parametrize("perfil", sorted(PERFILES))
def test_la_simulacion_del_ejercicio_rasgueado_se_describe(capsys, perfil):
    """Un rasgueo de mas no trae pitch: antes nombrarlo hacia reventar."""
    simular(cargar(EJERCICIO), perfil, Tolerancias(), semilla=1)
    salida = capsys.readouterr().out
    assert "golpes a tiempo" in salida
    if perfil == "desprolijo":
        assert "PERDIDO" in salida
        assert "no sono completo" in salida
