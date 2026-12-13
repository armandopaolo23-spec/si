"""Pruebas de las pistas por compases (FORMATO.md) traidas al juego.

Las de formato usan una base de canciones chica armada en el test, asi no
dependen de lo que tenga canciones.json; las ultimas revisan los archivos
que se entregan.
"""

import glob

import pytest

import pista as formato_compases
from nucleo.compases import (cargar, cargar_canciones, desde_dict,
                             es_por_compases, forma_de)
from nucleo.pista import Cejilla, Forma, PistaInvalida
from nucleo.pista import cargar as cargar_por_eventos

EJERCICIO = "pistas/ejercicio-em-am-b7.json"


def acorde(nombre, trastes, dedos=None, cejilla=()):
    """Un acorde como los de canciones.json; trastes de la 6a a la 1a."""
    return {
        "nombre": nombre,
        "trastes": {f"cuerda_{6 - i}": t for i, t in enumerate(trastes)},
        "dedos": dedos or {},
        "cejilla": list(cejilla),
    }


CANCIONES = [
    {"id": 1, "titulo": "Con capo", "capo": 3,
     "rasgueo": [{"bpm": 90, "subdivision": 8, "golpes": ["D", "U"]}],
     "acordes": [acorde("Em", (0, 2, 2, 0, 0, 0),
                        {"cuerda_5": 2, "cuerda_4": 3})]},
    {"id": 2, "titulo": "Con cejilla", "capo": 0,
     "acordes": [acorde("F", (1, 3, 3, 2, 1, 1),
                        {"cuerda_5": 3, "cuerda_4": 4, "cuerda_3": 2},
                        [{"traste": 1, "de_cuerda": 1, "a_cuerda": 6,
                          "dedo": 1}]),
                 acorde("Em", (0, 2, 2, 0, 0, 0),
                        {"cuerda_5": 1, "cuerda_4": 2})]},
]


def pista_de(**campos):
    datos = {"bpm": 60, "secciones": [{"nombre": "A",
                                       "compases": [["Em"], ["F"]]}]}
    datos.update(campos)
    return datos


# ------------------------------------------------------------- conversion

def test_cada_compas_es_un_acorde_con_su_duracion():
    pista = desde_dict(pista_de(titulo="x"), CANCIONES)
    assert [(e.nombre, e.t, e.dur) for e in pista.eventos] == [
        ("Em", 0.0, 4.0), ("F", 4.0, 4.0)]
    assert pista.titulo == "x"
    assert pista.bpm == 60


def test_las_notas_del_acorde_salen_de_los_trastes():
    pista = desde_dict(pista_de(), CANCIONES)
    assert pista.eventos[0].notas == (40, 47, 52, 55, 59, 64)
    assert pista.eventos[1].notas == (41, 48, 53, 57, 60, 65)


def test_la_forma_trae_trastes_dedos_y_cejilla():
    pista = desde_dict(pista_de(), CANCIONES)
    fa = pista.eventos[1].forma
    assert fa.trastes == (1, 3, 3, 2, 1, 1)
    assert fa.dedos == (None, 3, 4, 2, None, None)
    assert fa.cejillas == (Cejilla(traste=1, desde=1, hasta=6, dedo=1),)


def test_la_posicion_se_busca_primero_en_la_cancion():
    """Las dos canciones tienen Em, con dedos distintos: gana la propia."""
    datos = pista_de(cancion_id=2)
    assert desde_dict(datos, CANCIONES).eventos[0].forma.dedos[1] == 1
    datos = pista_de(cancion_id=1, secciones=[{"nombre": "A",
                                                "compases": [["Em"]]}])
    assert desde_dict(datos, CANCIONES).eventos[0].forma.dedos[1] == 2


def test_el_capo_sube_las_notas_pero_no_los_trastes():
    datos = pista_de(cancion_id=1, secciones=[{"nombre": "A",
                                                "compases": [["Em"]]}])
    pista = desde_dict(datos, CANCIONES)
    assert pista.capo == 3
    assert pista.eventos[0].notas == (43, 50, 55, 58, 62, 67)
    assert pista.eventos[0].forma.trastes == (0, 2, 2, 0, 0, 0)


def test_sin_bpm_usa_el_del_rasgueo_de_la_cancion():
    datos = pista_de(cancion_id=1, secciones=[{"nombre": "A",
                                                "compases": [["Em"]]}])
    del datos["bpm"]
    assert desde_dict(datos, CANCIONES).bpm == 90


def test_las_notas_sueltas_cuentan_el_tiempo_en_pulsos():
    datos = pista_de(bpm=120, notas=[{"t": 2, "dur": 1, "cuerda": 5,
                                      "traste": 2}])
    nota = next(e for e in desde_dict(datos, CANCIONES).eventos
                if e.tipo == "nota")
    assert (nota.t, nota.dur) == (1.0, 0.5)
    assert (nota.midi, nota.cuerda, nota.traste) == (47, 5, 2)


def con_rasgueo(golpes, compases=(["Em"], ["-"])):
    datos = pista_de(secciones=[{"nombre": "A", "compases": list(compases)}],
                     rasgueo={"subdivision": 8, "golpes": golpes})
    return desde_dict(datos, CANCIONES)


def test_sin_rasgueo_el_acorde_se_verifica_en_su_comienzo():
    acorde = desde_dict(pista_de(), CANCIONES).eventos[0]
    assert (acorde.t, acorde.golpe) == (0.0, None)


def test_el_acorde_se_verifica_en_su_primer_golpe_abajo_y_el_resto_son_golpes():
    pista = con_rasgueo(["D", "U"])
    acorde, *golpes = pista.eventos
    assert (acorde.tipo, acorde.t, acorde.dur, acorde.golpe) == (
        "acorde", 0.0, 4.0, "D")
    assert [(g.tipo, g.t, g.golpe) for g in golpes] == [
        ("golpe", 0.5, "U"), ("golpe", 1.0, "D"), ("golpe", 1.5, "U"),
        ("golpe", 2.0, "D"), ("golpe", 2.5, "U"), ("golpe", 3.0, "D"),
        ("golpe", 3.5, "U")]


def test_en_un_compas_de_silencio_no_hay_golpes():
    pista = con_rasgueo(["D", "U"])
    assert max(e.t for e in pista.eventos) < 4.0
    assert pista.duracion == 4.0


def test_un_golpe_arriba_no_verifica_el_acorde_si_hay_uno_abajo_despues():
    """Arriba se tocan solo las cuerdas agudas: en Em, 4 de 6 notas."""
    pista = con_rasgueo(["-", "U", "D>", "U"])
    golpe, acorde = pista.eventos[:2]
    assert (golpe.tipo, golpe.t, golpe.golpe) == ("golpe", 0.5, "U")
    # Termina donde termina su compas: lo que se corre es solo el ataque.
    assert (acorde.t, acorde.dur, acorde.golpe) == (1.0, 3.0, "D>")


def test_sin_golpes_abajo_el_acorde_se_verifica_en_el_primero_que_suena():
    acorde = con_rasgueo(["-", "U"]).eventos[0]
    assert (acorde.t, acorde.dur, acorde.golpe) == (0.5, 3.5, "U")


def test_un_golpe_apagado_no_verifica_el_acorde():
    pista = con_rasgueo(["X", "D", "Dx", "U"])
    assert [(e.tipo, e.t, getattr(e, "golpe", None))
            for e in pista.eventos[:4]] == [
        ("golpe", 0.0, "X"), ("acorde", 0.5, "D"), ("golpe", 1.0, "Dx"),
        ("golpe", 1.5, "U")]


def test_un_tramo_sin_golpes_que_suenen_se_verifica_en_su_comienzo():
    pista = con_rasgueo(["X"], compases=(["Em"],))
    acorde = next(e for e in pista.eventos if e.tipo == "acorde")
    assert (acorde.t, acorde.golpe) == (0.0, None)


def test_sin_titulo_usa_el_de_la_cancion_o_el_archivo():
    datos = pista_de(cancion_id=2)
    assert desde_dict(datos, CANCIONES).titulo == "Con cejilla"
    assert desde_dict(pista_de(), CANCIONES,
                      origen="pistas/mi-pista.json").titulo == "mi-pista"


# ---------------------------------------------------------------- errores

def test_un_acorde_que_no_esta_en_la_base_es_pista_invalida():
    datos = pista_de(secciones=[{"nombre": "A", "compases": [["Gm"]]}])
    with pytest.raises(PistaInvalida) as error:
        desde_dict(datos, CANCIONES, origen="x.json")
    assert "Gm" in str(error.value)
    assert "x.json" in str(error.value)


def test_un_campo_que_falta_se_nombra():
    datos = {"bpm": 60, "secciones": [{"nombre": "A"}]}
    with pytest.raises(PistaInvalida) as error:
        desde_dict(datos, CANCIONES)
    assert "compases" in str(error.value)


def test_una_nota_que_el_detector_no_oye_es_pista_invalida():
    datos = pista_de(notas=[{"t": 0, "cuerda": 1, "traste": 24}])
    with pytest.raises(PistaInvalida) as error:
        desde_dict(datos, CANCIONES)
    assert "fuera de lo que el detector puede oir" in str(error.value)


def test_una_pista_de_puro_silencio_no_tiene_nada_que_tocar():
    datos = pista_de(secciones=[{"nombre": "A", "compases": [["-"]]}])
    with pytest.raises(PistaInvalida):
        desde_dict(datos, CANCIONES)


# --------------------------------------------------------- los dos formatos

def test_el_formato_se_reconoce_por_el_contenido():
    assert es_por_compases(pista_de())
    assert not es_por_compases({"titulo": "x", "bpm": 60, "eventos": []})
    assert not es_por_compases([])


def test_las_pistas_de_antes_se_cargan_igual_que_siempre():
    ruta = "pistas/ejercicios/03_acordes_basicos.json"
    assert cargar(ruta, CANCIONES) == cargar_por_eventos(ruta)


# -------------------------------------------------- lo que se entrega

def test_el_ejercicio_de_em_am_y_b7():
    pista = cargar(EJERCICIO)
    acordes = [e for e in pista.eventos if e.tipo == "acorde"]
    notas = [e for e in pista.eventos if e.tipo == "nota"]
    golpes = [e for e in pista.eventos if e.tipo == "golpe"]
    assert len(acordes) == 19
    assert [n.midi for n in notas] == [40, 47, 52, 55]
    # 84 golpes en total; el primero de cada acorde va en el acorde.
    assert len(golpes) == 84 - 19
    assert pista.duracion == pytest.approx(45.0)
    assert [e.t for e in pista.eventos] == sorted(e.t for e in pista.eventos)
    # En los cambios rapidos el segundo acorde del compas cae en el tiempo 3,
    # que el rasgueo deja en pausa; despues viene un golpe arriba, y el
    # acorde se verifica en el golpe abajo del tiempo 4.
    assert all(a.golpe == "D" for a in acordes)
    assert [a.t for a in acordes if a.t % 3] == [26.25, 29.25, 32.25, 35.25,
                                                38.25]
    b7 = next(e for e in acordes if e.nombre == "B7")
    assert b7.forma == Forma(trastes=(None, 2, 1, 2, 0, 2),
                             dedos=(None, 2, 1, 3, None, 4))


def test_pista_py_da_por_buenas_todas_las_pistas_de_pistas():
    """`python3 pista.py --revisar pistas/` es la revision que pide FORMATO.md.

    Por eso los ejercicios del juego viven en pistas/ejercicios/: con otro
    formato en la misma carpeta, esa revision los marcaria como malos.
    """
    assert glob.glob("pistas/*.json")
    assert formato_compases.main(["--revisar", "pistas"]) == 0


def test_todas_las_posiciones_de_la_base_se_pueden_dibujar():
    for cancion in cargar_canciones():
        for datos in cancion["acordes"]:
            forma = forma_de(datos)
            assert len(forma.trastes) == len(forma.dedos) == 6
            assert any(t is not None for t in forma.trastes)
            for cejilla in forma.cejillas:
                assert 1 <= cejilla.desde <= cejilla.hasta <= 6


@pytest.mark.parametrize("ruta", sorted(glob.glob("pistas/canciones/*.json")))
def test_cada_cancion_carga_con_sus_acordes(ruta):
    pista = cargar(ruta)
    assert any(evento.tipo == "acorde" for evento in pista.eventos)
