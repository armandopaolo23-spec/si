"""El modo ataques del diagnostico, con notas sintetizadas."""

import numpy as np

from audio.analizador import Analizador
from audio.notas import midi_a_hz
from detector_notas import modo_ataques
from test_detector_acordes import CapturaFalsa
from tests.sintesis import SR, pulsacion


def test_el_detalle_muestra_la_lectura_de_cada_ventana(capsys):
    """Con --detalle, debajo de cada ataque va como leyo YIN cada ventana
    desde el golpe hasta que se emitio."""
    x = np.random.default_rng(1).normal(0.0, 0.0012, int(1.5 * SR))
    nota = pulsacion(midi_a_hz(64), 1.0, semilla=3)
    x[int(0.5 * SR):int(0.5 * SR) + len(nota)] += nota

    total = modo_ataques(CapturaFalsa(x.astype(np.float32)), Analizador(),
                         detalle=True)

    lineas = capsys.readouterr().out.splitlines()
    ataque = next(i for i, l in enumerate(lineas) if "E4 (Mi4)" in l)
    traza = lineas[ataque + 1].split()
    assert total == 1
    assert traza[:3] == ["Hz", "por", "ventana:"]
    lecturas = traza[3:traza.index("nivel")]
    # La ventana que disparo y una por salto hasta llenar la del acorde.
    assert len(lecturas) == Analizador().saltos_acorde + 1
    assert all(abs(float(f) - 330) < 3 for f in lecturas if f != ".")
