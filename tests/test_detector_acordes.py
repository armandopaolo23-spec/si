"""El modo acordes del diagnostico, con rasgueos sintetizados."""

import json

import numpy as np

from audio.analizador import SALTO, Analizador
from audio.croma import MIDI_MINIMO, NOTAS
from detector_notas import acordes_a_comparar, informe_acorde, modo_acordes
from nucleo.compases import cargar_canciones
from test_acordes import SR, rasgueada


class CapturaFalsa:
    """Entrega un audio ya armado en bloques, como lo haria el microfono.

    Cada etapa vuelve a pedir bloques y tiene que seguir donde quedo la
    anterior, igual que el microfono no vuelve al principio.
    """

    def __init__(self, x):
        self._bloques = (x[inicio:inicio + SALTO]
                         for inicio in range(0, len(x), SALTO))

    def bloques(self):
        return self._bloques

    def vaciar(self):
        return 0


def rasgueos_en(acordes_por_instante, segundos):
    muestras = int(segundos * SR)
    x = np.zeros(muestras)
    for indice, (t, notas) in enumerate(acordes_por_instante):
        x += rasgueada(notas, t, muestras, semilla=indice + 1)
    ruido = np.random.default_rng(0).normal(0, 0.0015, muestras)
    return (x + ruido).astype(np.float32)


def test_compara_contra_las_notas_de_canciones_json():
    acordes = acordes_a_comparar(["Em", "Am", "B7"], cargar_canciones())
    assert acordes["B7"] == (47, 51, 57, 59, 66)     # x21202
    assert "C" in acordes                           # y los abiertos


def test_cada_etapa_anota_lo_tocado_y_resume_lo_aceptado(tmp_path, capsys):
    """Dos etapas (Em y Am) con su cuenta regresiva de 4 s cada una."""
    acordes = acordes_a_comparar(["Em", "Am"], cargar_canciones())
    ruta = tmp_path / "medicion.json"
    x = rasgueos_en([(5.0, acordes["Em"]), (6.5, acordes["Em"]),
                     (12.5, acordes["Am"]), (14.0, acordes["Am"])], 16.0)

    total = modo_acordes(CapturaFalsa(x), Analizador(), ["Em", "Am"], 4.0,
                         ruta)

    assert total == 4
    salida = capsys.readouterr().out
    tabla = salida[salida.index("Lo que aceptaria el juego"):].splitlines()
    assert tabla[2].split() == ["Em", "2", "2", "0"]
    assert tabla[3].split() == ["Am", "2", "0", "2"]
    guardado = json.loads(ruta.read_text(encoding="utf-8"))
    assert [g["tocado"] for g in guardado["golpes"]] == ["Em", "Em",
                                                         "Am", "Am"]
    assert len(guardado["golpes"][0]["energias"]) == NOTAS


def test_el_informe_nombra_las_notas_que_faltan():
    acordes = {"Em": (40, 47, 52, 55, 59, 64)}
    energias = np.zeros(NOTAS)
    assert (informe_acorde(energias, "Em", acordes)
            == "Em no 0.00 falta E2 B2 E3 G3 B3 E4")


def test_el_informe_dice_que_acorde_le_gano():
    """Con todas las notas de Am sonando pero el si y el sol de Em mas
    fuertes, no falta nada: lo que hay que decir es que gano Em."""
    acordes = acordes_a_comparar(["Em", "Am"], cargar_canciones())
    energias = np.full(NOTAS, 0.02)
    for midi in (47, 52, 55, 59, 64):
        energias[midi - MIDI_MINIMO] = 1.0
    for midi in (45, 57, 60):
        energias[midi - MIDI_MINIMO] = 0.2
    assert informe_acorde(energias, "Am", acordes) == "Am no 1.00 gana Em"


def golpe_apagado(t, muestras, frecuencia=113.0):
    """Cuerdas apagadas: un chasquido y la caja que resuena un momento."""
    x = np.zeros(muestras)
    inicio = int(t * SR)
    n = min(int(0.6 * SR), muestras - inicio)
    tiempo = np.arange(n) / SR
    chasquido = np.random.default_rng(7).normal(0, 0.05, n) * np.exp(-tiempo / 0.01)
    caja = 0.08 * np.sin(2 * np.pi * frecuencia * tiempo) * np.exp(-tiempo / 0.25)
    x[inicio:inicio + n] = chasquido + caja
    return x


def test_la_etapa_x_mide_las_cuerdas_apagadas(tmp_path, capsys):
    """X no es un acorde: no se pide ni se compara, pero se guarda lo que
    sono, y en la tabla dice si alguno lo aceptaria (no deberia)."""
    acordes = acordes_a_comparar(["X", "Em"], cargar_canciones())
    assert "X" not in acordes
    ruta = tmp_path / "medicion.json"
    x = rasgueos_en([(12.5, acordes["Em"])], 16.0)
    x += golpe_apagado(5.0, len(x)).astype(np.float32)

    modo_acordes(CapturaFalsa(x), Analizador(), ["X", "Em"], 4.0, ruta)

    salida = capsys.readouterr().out
    assert "apoya la mano izquierda" in salida
    tabla = salida[salida.index("Lo que aceptaria el juego"):].splitlines()
    assert tabla[1].split() == ["tocado", "golpes", "pide", "Em"]
    assert tabla[2].split() == ["X", "1", "0"]
    assert tabla[3].split() == ["Em", "1", "1"]
    guardado = json.loads(ruta.read_text(encoding="utf-8"))
    assert list(guardado["acordes"]) == ["Em"]
    assert [g["tocado"] for g in guardado["golpes"]] == ["X", "Em"]


def test_el_audio_guardado_repite_la_misma_medicion(tmp_path, capsys):
    """Con --repetir, cada etapa tiene que caer sobre el mismo audio que al
    tocar: si el archivo volviera al principio en cada etapa, Am se
    juzgaria sobre los golpes de Em."""
    from detector_notas import CapturaArchivo
    acordes = acordes_a_comparar(["Em", "Am"], cargar_canciones())
    x = rasgueos_en([(5.0, acordes["Em"]), (12.5, acordes["Am"])], 16.0)
    tocado, repetido = tmp_path / "tocado.json", tmp_path / "repetido.json"
    audio = tmp_path / "medicion.wav"

    modo_acordes(CapturaFalsa(x), Analizador(), ["Em", "Am"], 4.0, tocado,
                 ruta_audio=audio)
    with CapturaArchivo(audio) as captura:
        modo_acordes(captura, Analizador(sr=captura.sr), ["Em", "Am"], 4.0,
                     repetido)

    assert "--repetir" in capsys.readouterr().out
    golpes = [json.loads(r.read_text(encoding="utf-8"))["golpes"]
              for r in (tocado, repetido)]
    assert [g["tocado"] for g in golpes[1]] == ["Em", "Am"]
    for antes, despues in zip(*golpes):
        assert np.allclose(antes["energias"], despues["energias"], rtol=1e-2,
                           atol=1e-2)
