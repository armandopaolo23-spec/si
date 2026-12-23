"""Pruebas del karaoke: leer la letra pegada y ubicarla en la pista.

La letra de las pruebas es inventada: la de una cancion real no puede ir
al repositorio.
"""

import pytest

from nucleo import letra
from nucleo.compases import cargar_canciones, desde_dict

CANCIONES = cargar_canciones()

TEXTO = """\
=========================================
| ARTISTA: Nadie                        |
=========================================

   G              D
La luna se fue temprano
      Em             C
y el gato se quedo dormido

SOLO: G - D - Em - C

   G              D
Mañana vuelve la luna
"""


def pista_con(*acordes, bpm=60):
    """Una pista de un acorde por compas de 4 tiempos (4 s a 60 bpm)."""
    datos = {"bpm": bpm, "secciones": [
        {"nombre": "A", "compases": [[nombre] for nombre in acordes]}]}
    return desde_dict(datos, CANCIONES)


def test_lee_cada_linea_con_sus_acordes_y_salta_lo_demas():
    pares = letra.leer(TEXTO)
    assert [texto for _, texto in pares] == [
        "La luna se fue temprano", "y el gato se quedo dormido", "",
        "Mañana vuelve la luna"]
    assert pares[0][0] == [(3, "G"), (18, "D")]


def test_un_solo_escrito_en_una_linea_ocupa_sus_acordes():
    pares = letra.leer("SOLO DE GUITARRA: 4/4: G - Em x2\n")
    assert pares == [([(0, "G"), (0, "Em"), (0, "G"), (0, "Em")], "")]


def test_una_digitacion_no_es_una_repeticion():
    # Las paginas de acordes listan las posiciones: "Dm x57765".
    assert letra.leer("Dm   x57765\n") == []


def test_una_linea_de_acordes_sin_letra_queda_vacia():
    pares = letra.leer("Am  E\n\n Am\nHola\n")
    assert pares == [([(0, "Am"), (4, "E")], ""), ([(1, "Am")], "Hola")]


def test_los_acordes_con_bajo_y_septimas_cuentan_como_acordes():
    assert letra.leer("F#m7  D/F#  Asus4\nalgo\n")[0][1] == "algo"
    # Una linea de letra que empieza con una letra de acorde no es acordes.
    assert letra.leer("A veces\nnada\n") == []


def test_cada_linea_cae_en_su_vuelta_de_la_pista():
    pista = pista_con("G", "D", "Em", "C", "G", "D", "Em", "C", "G", "D")
    lineas, perdidas = letra.alinear(letra.leer(TEXTO), pista)
    assert perdidas == []
    # La tercera linea repite G D: cae despues del solo, no al principio.
    assert [linea.inicio for linea in lineas] == [0.0, 8.0, 32.0]
    assert lineas[0].marcas == ((0.0, 3), (4.0, 18))
    assert lineas[0].fin == 8.0


def test_una_introduccion_sin_letra_ocupa_sus_acordes():
    texto = "G  D\n\nG    D\nya empieza\n"
    lineas, _ = letra.alinear(letra.leer(texto), pista_con("G", "D", "G", "D"))
    assert lineas[0].inicio == 8.0


def test_un_acorde_con_bajo_se_ubica_donde_esta_sin_el():
    lineas, perdidas = letra.alinear(letra.leer("G/B   D\nhola\n"),
                                     pista_con("G", "D"))
    assert perdidas == [] and lineas[0].inicio == 0.0


def test_lo_que_no_esta_en_la_pista_se_avisa():
    lineas, perdidas = letra.alinear(letra.leer("Bm  F\nno va\n"),
                                     pista_con("G", "D"))
    assert lineas == ()
    assert perdidas == ["no va"]


@pytest.mark.parametrize("t, cantados", [
    (0.0, 3),     # en la primera marca, hasta su columna
    (2.0, 10),    # entre marcas avanza parejo: 3 + (18 - 3) / 2
    (4.0, 18),
    (7.0, 22),    # en el ultimo acorde avanza hasta el final (23)
])
def test_el_resaltado_avanza_con_el_tiempo(t, cantados):
    lineas, _ = letra.alinear(letra.leer(TEXTO), pista_con("G", "D", "Em", "C"))
    actual, hecho, siguiente = letra.momento(lineas, t)
    assert actual is lineas[0]
    assert hecho == cantados
    assert siguiente is lineas[1]


def test_entre_lineas_solo_se_anuncia_la_que_viene():
    pista = pista_con("G", "D", "Em", "C", "G", "D", "Em", "C", "G", "D")
    lineas, _ = letra.alinear(letra.leer(TEXTO), pista)
    actual, _, siguiente = letra.momento(lineas, 20.0)     # en el solo
    assert actual is None
    assert siguiente is lineas[2]


def test_la_letra_se_busca_por_el_nombre_de_la_pista(tmp_path):
    ruta = "pistas/canciones/cancion.json"
    pista = pista_con("G", "D")
    assert letra.agregar(pista, ruta, tmp_path) == (pista, [])

    (tmp_path / "cancion.txt").write_text("G    D\nuna linea\n",
                                          encoding="utf-8")
    con_letra, perdidas = letra.agregar(pista, ruta, tmp_path)
    assert [linea.texto for linea in con_letra.letra] == ["una linea"]
    assert perdidas == []


def test_de_la_pagina_sale_el_texto_con_los_acordes_en_su_columna():
    import html
    import json

    from bajar_letras import extraer
    contenido = "[Verso]\r\n[tab][ch]G[/ch]    [ch]D[/ch]\r\nuna linea[/tab]"
    datos = {"store": {"page": {"data": {"tab_view": {
        "wiki_tab": {"content": contenido}}}}}}
    pagina = ('<div class="js-store" data-content="'
              + html.escape(json.dumps(datos)) + '"></div>')
    assert extraer(pagina) == "[Verso]\nG    D\nuna linea"
    assert extraer("<html>otra cosa</html>") is None


def test_bajar_letras_elige_la_version_que_mas_se_parece():
    from bajar_letras import consulta, elegir
    hoja = "G\nLa luna se fue temprano\nD\ny el gato se quedo dormido\n"
    candidatos = [
        {"syncedLyrics": "[00:01.00]Otra cancion\n"},
        {"syncedLyrics": None},
        {"syncedLyrics": "[00:01.00]La luna se fue temprano\n"
                         "[00:04.00]y el gato se quedo dormido\n"}]
    lrc, parecido = elegir(candidatos, hoja)
    assert lrc == candidatos[2]["syncedLyrics"] and parecido == 1.0
    # Sin cancion_id busca por el titulo de la pista.
    assert consulta({"titulo": "Algo (Nadie)"}, []).split() == ["Algo", "Nadie"]
