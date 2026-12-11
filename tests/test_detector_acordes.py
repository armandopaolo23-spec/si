"""El modo acordes del diagnostico, con rasgueos sintetizados."""

import json

import numpy as np

from audio.analizador import SALTO, Analizador
from audio.croma import NOTAS
from detector_notas import acordes_a_comparar, informe_acorde, modo_acordes
from nucleo.compases import cargar_canciones
from test_acordes import SR, rasgueada


class CapturaFalsa:
    """Entrega un audio ya armado en bloques, como lo haria el microfono."""

    def __init__(self, x):
        self.x = x

    def bloques(self):
        for inicio in range(0, len(self.x), SALTO):
            yield self.x[inicio:inicio + SALTO]


def rasgueos(notas, instantes, segundos):
    muestras = int(segundos * SR)
    x = np.zeros(muestras)
    for indice, t in enumerate(instantes):
        x += rasgueada(notas, t, muestras, semilla=indice + 1)
    ruido = np.random.default_rng(0).normal(0, 0.0015, muestras)
    return (x + ruido).astype(np.float32)


def test_compara_contra_las_notas_de_canciones_json():
    acordes = acordes_a_comparar(["Em", "Am", "B7"], cargar_canciones())
    assert acordes["B7"] == (47, 51, 57, 59, 66)     # x21202
    assert "C" in acordes                           # y los abiertos


def test_cada_golpe_dice_que_acepta_y_guarda_las_energias(tmp_path, capsys):
    acordes = acordes_a_comparar(["Em", "Am", "B7"], cargar_canciones())
    ruta = tmp_path / "medicion.json"
    x = rasgueos(acordes["Em"], [0.3, 1.6], 3.0)

    total = modo_acordes(CapturaFalsa(x), Analizador(), ["Em", "Am", "B7"],
                         ruta)

    assert total == 2
    lineas = [l for l in capsys.readouterr().out.splitlines() if "| Am" in l]
    assert len(lineas) == 2
    for linea in lineas:
        assert "Em SI" in linea and "Am no" in linea and "B7 no" in linea
    guardado = json.loads(ruta.read_text(encoding="utf-8"))
    assert guardado["acordes"]["B7"] == [47, 51, 57, 59, 66]
    assert len(guardado["golpes"]) == 2
    assert len(guardado["golpes"][0]["energias"]) == NOTAS


def test_el_informe_nombra_las_notas_que_faltan():
    acordes = {"Em": (40, 47, 52, 55, 59, 64)}
    energias = np.zeros(NOTAS)
    assert informe_acorde(energias, "Em", acordes).startswith("Em no 0.00")
    assert "falta E2 B2 E3 G3 B3 E4" in informe_acorde(energias, "Em",
                                                         acordes)
