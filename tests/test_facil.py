"""Pruebas del modo facil: acordes cortos y rasgueo solo hacia abajo."""

from nucleo.compases import cargar_canciones, desde_dict
from nucleo.facil import facilitar

CANCIONES = cargar_canciones()


def pista(*acordes, golpes=("D", "U"), capo=0):
    return desde_dict({
        "bpm": 60, "capo": capo,
        "secciones": [{"nombre": "A",
                       "compases": [[nombre] for nombre in acordes]}],
        "rasgueo": {"subdivision": 8, "golpes": list(golpes)}}, CANCIONES)


def acordes_de(una_pista):
    return [e for e in una_pista.eventos if e.tipo == "acorde"]


def test_bm_y_gm_pasan_a_su_forma_corta_con_sus_notas():
    bm, gm = acordes_de(facilitar(pista("Bm", "Gm")))
    assert bm.forma.trastes == (None, None, 4, 4, 3, 2)
    assert bm.notas == (54, 59, 62, 66)          # F#3 B3 D4 F#4
    assert gm.forma.trastes == (None, None, 0, 3, 3, 3)
    assert gm.forma.cejillas[0].hasta == 3        # solo las tres agudas
    assert gm.notas == (50, 58, 62, 67)           # D3 Bb3 D4 G4


def test_los_acordes_sin_forma_corta_quedan_igual():
    normal = pista("Em", "D")
    assert acordes_de(facilitar(normal)) == acordes_de(normal)


def test_el_capo_sube_las_notas_de_la_forma_corta():
    (gm,) = acordes_de(facilitar(pista("Gm", capo=2)))
    assert gm.notas == (52, 60, 64, 69)


def test_se_sacan_los_golpes_hacia_arriba_y_quedan_los_de_abajo():
    normal = pista("Em", golpes=("D", "U>", "Dx", "U"))
    golpes = [e.golpe for e in facilitar(normal).eventos if e.tipo == "golpe"]
    assert golpes == ["Dx", "D", "Dx"]
    tiempos = {e.t for e in normal.eventos}
    assert {e.t for e in facilitar(normal).eventos} <= tiempos
