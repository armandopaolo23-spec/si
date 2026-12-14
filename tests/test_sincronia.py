"""Pruebas de la letra sincronizada: los acordes en su tiempo real.

Las letras son inventadas y los tiempos de la LRC se escriben aca: nada
de una cancion real ni de internet.
"""

import json

import pytest

from nucleo import letra, sincronia
from nucleo.compases import cargar_canciones, desde_dict

# Una cancion de mentira a 60 bpm (un tiempo por segundo) con un golpe
# hacia abajo en cada tiempo: los cambios de acorde caen en el segundo
# entero mas cercano.
CANCION = {"id": 999, "titulo": "Inventada", "acordes": [],
           "rasgueo": [{"bpm": 60, "subdivision": 4, "golpes": ["D"]}]}
CANCIONES = cargar_canciones() + [CANCION]


def datos_con(*acordes):
    """Una pista por compases de la cancion inventada, un acorde por compas."""
    return {"cancion_id": 999, "titulo": "Inventada", "bpm": 70,
            "rasgueo": 0, "secciones": [
                {"nombre": "A", "compases": [[nombre] for nombre in acordes]}]}


def sincronizar(datos, hoja, lrc):
    pista = desde_dict(datos, CANCIONES)
    return sincronia.sincronizar(datos, CANCIONES, pista, hoja, lrc)


def acordes_de(pista):
    return [(round(e.t, 3), e.nombre) for e in pista.eventos
            if e.tipo == "acorde"]


HOJA = """\
G
La luna se fue temprano
D
y el gato se quedo dormido
Em
la noche tiene frio
C
mañana sale el sol
"""

LRC = """\
[ar:Nadie]
[00:10.00] La luna se fue temprano
[00:14.00] Y el gato se quedó dormido
[00:17.00] La noche tiene frío
[00:21.00] Mañana sale el sol
"""


def test_lee_la_lrc_en_orden_y_salta_los_datos():
    lineas = sincronia.leer_lrc("[ti:Algo]\n[00:05.50]B\n[00:01.25][00:09.00]A\n")
    assert lineas == [(1.25, "A"), (5.5, "B"), (9.0, "A")]


def test_compara_las_palabras_sin_tildes_ni_signos():
    assert sincronia.normal("¡Mañana,") == "manana"
    assert sincronia.normal("quedó") == "quedo"


def test_cada_acorde_cae_cuando_se_canta_su_palabra():
    pista, perdidas = sincronizar(datos_con("G", "D", "Em", "C"), HOJA, LRC)
    assert perdidas == []
    # Las lineas empiezan en 10, 14, 17 y 21 s: G dura 4 tiempos, D 3 y Em 4.
    assert acordes_de(pista) == [(0, "G"), (4, "D"), (7, "Em"), (11, "C")]
    assert pista.bpm == 60
    assert [linea.inicio for linea in pista.letra] == [0, 4, 7, 11]


def test_la_letra_avanza_palabra_por_palabra():
    pista, _ = sincronizar(datos_con("G", "D", "Em", "C"), HOJA, LRC)
    # "La luna se fue temprano": 5 palabras, a lo sumo 0.6 s cada una.
    actual, cantados, _ = letra.momento(pista.letra, 0.65)
    assert actual.texto == "La luna se fue temprano"
    assert cantados == len("La ")


def test_la_letra_que_entra_antes_del_acorde_tiene_lugar():
    # El G esta sobre "luna": el "La" se canta antes de que empiece.
    hoja = "   G\nLa luna se fue temprano\nD\ny el gato se quedo dormido\n"
    pista, _ = sincronizar(datos_con("G", "D"), hoja, LRC)
    primera = pista.letra[0]
    sol = acordes_de(pista)[0][0]
    assert primera.inicio >= 0
    assert sol - primera.inicio == pytest.approx(0.6)


def test_un_solo_sin_letra_se_reparte_entre_sus_vecinos():
    hoja = "G\nLa luna se fue temprano\nSOLO: Am\nD\ny el gato se quedo dormido\n"
    lrc = "[00:10.00]La luna se fue temprano\n[00:18.00]Y el gato se quedo dormido\n"
    pista, _ = sincronizar(datos_con("G", "Am", "D"), hoja, lrc)
    assert acordes_de(pista) == [(0, "G"), (4, "Am"), (8, "D")]


def test_cada_cambio_cae_en_un_golpe_hacia_abajo():
    datos = datos_con("G", "D", "Em", "C")
    datos["rasgueo"] = {"subdivision": 8,
                        "golpes": ["D", "-", "D", "U", "-", "U", "D", "U"]}
    lrc = LRC.replace("00:14.00", "00:14.40").replace("00:17.00", "00:17.30")
    pista, _ = sincronizar(datos, HOJA, lrc)
    assert all(e.golpe.startswith("D") for e in pista.eventos
               if e.tipo == "acorde")
    # En ese rasgueo hay golpe abajo en los tiempos 0, 1 y 3 de cada vuelta.
    assert [t % 4 for t, _ in acordes_de(pista)] == [0, 0, 3, 3]


def test_sin_bpm_en_la_cancion_lo_estima():
    datos = datos_con("G", "D", "Em", "C")
    del datos["cancion_id"]
    datos["rasgueo"] = CANCION["rasgueo"][0]
    pista, _ = sincronizar(datos, HOJA, LRC)
    assert sincronia.BPM_MINIMO <= pista.bpm < sincronia.BPM_MAXIMO


def test_una_letra_de_otra_cancion_no_sincroniza():
    lrc = "[00:01.00]Nada que ver\n[00:05.00]con esta cancion\n"
    assert sincronizar(datos_con("G", "D", "Em", "C"), HOJA, lrc) is None


def test_una_pista_con_notas_sueltas_no_se_mueve():
    datos = datos_con("G", "D", "Em", "C")
    datos["notas"] = [{"t": 0, "cuerda": 6, "traste": 3}]
    assert sincronizar(datos, HOJA, LRC) is None


def test_la_coincidencia_mide_cuanto_de_la_hoja_esta_en_la_lrc():
    assert sincronia.coincidencia(HOJA, LRC) == 1.0
    assert sincronia.coincidencia(HOJA, "[00:01.00]Otra cosa distinta\n") == 0.0


def escribir(tmp_path, datos, hoja=None, lrc=None):
    ruta = tmp_path / "inventada.json"
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    carpeta = tmp_path / "letras"
    carpeta.mkdir()
    if hoja is not None:
        (carpeta / "inventada.txt").write_text(hoja, encoding="utf-8")
    if lrc is not None:
        (carpeta / "inventada.lrc").write_text(lrc, encoding="utf-8")
    return ruta, carpeta


def test_cargar_usa_la_lrc_si_esta(tmp_path):
    ruta, carpeta = escribir(tmp_path, datos_con("G", "D", "Em", "C"), HOJA, LRC)
    pista, perdidas = sincronia.cargar(ruta, CANCIONES, carpeta)
    assert acordes_de(pista)[1] == (4, "D")
    assert len(pista.letra) == 4


def test_cargar_sin_lrc_deja_el_karaoke_de_antes(tmp_path):
    ruta, carpeta = escribir(tmp_path, datos_con("G", "D", "Em", "C"), HOJA)
    pista, _ = sincronia.cargar(ruta, CANCIONES, carpeta)
    # 70 bpm de la pista: un compas de 4 tiempos dura 60 / 70 * 4 s.
    assert acordes_de(pista)[1][0] == pytest.approx(round(240 / 70, 3))
    assert len(pista.letra) == 4


def test_cargar_sin_letra_deja_la_pista_igual(tmp_path):
    ruta, carpeta = escribir(tmp_path, datos_con("G", "D"))
    pista, perdidas = sincronia.cargar(ruta, CANCIONES, carpeta)
    assert pista.letra == () and perdidas == []
