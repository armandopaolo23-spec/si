"""Pruebas de los ajustes del juego: pasos, rangos y el archivo."""

import json
from dataclasses import fields

import pytest

from audio.analizador import UMBRAL_RUIDO
from juego.ajustes import (FILA, FILAS, POR_DEFECTO, Ajustes, cambiar,
                           con_valor, guardar, leer)
from nucleo.evaluador import Tolerancias


def test_por_defecto_son_los_del_motor():
    """Sin archivo, el juego se comporta igual que antes de los ajustes."""
    ajustes = Ajustes()
    assert ajustes.tolerancias == Tolerancias()
    assert ajustes.umbral_ruido == UMBRAL_RUIDO
    assert ajustes.desfase_notas_ms == ajustes.desfase_acordes_ms == 0


def test_cada_ajuste_tiene_su_fila_en_la_pantalla():
    """Menos las resonancias, que las mide la calibracion."""
    assert [fila.campo for fila in FILAS] == [
        c.name for c in fields(Ajustes) if c.name != "resonancias"]


@pytest.mark.parametrize("fila", FILAS, ids=lambda fila: fila.campo)
def test_el_valor_por_defecto_cae_dentro_del_rango(fila):
    assert fila.minimo <= getattr(POR_DEFECTO, fila.campo) <= fila.maximo


def test_las_tolerancias_salen_en_segundos():
    ajustes = Ajustes(tolerancia_notas_ms=150, tolerancia_acordes_ms=300,
                      tolerancia_cents=40)
    assert ajustes.tolerancias == Tolerancias(temporal_s=0.15, cents=40,
                                              temporal_acorde_s=0.3)


def test_un_paso_suma_y_no_sale_del_rango():
    ajustes = cambiar(Ajustes(), "tolerancia_cents", 1)
    assert ajustes.tolerancia_cents == 40
    assert cambiar(ajustes, "tolerancia_cents", -2).tolerancia_cents == 30
    assert cambiar(ajustes, "tolerancia_cents", 100).tolerancia_cents == 100
    assert cambiar(ajustes, "tolerancia_cents", -100).tolerancia_cents == 10


def test_cambiar_un_ajuste_no_toca_los_demas():
    antes = Ajustes()
    despues = cambiar(antes, "espera_s", 3)
    assert despues.espera_s == antes.espera_s + 3
    assert despues.tolerancias == antes.tolerancias


def test_la_puerta_de_ruido_cambia_en_proporcion():
    """Del mismo modo arriba y abajo: un paso es un 25 % mas, no 0.0005."""
    subida = cambiar(Ajustes(umbral_ruido=0.002), "umbral_ruido", 1)
    assert subida.umbral_ruido == pytest.approx(0.0025)
    alta = cambiar(Ajustes(umbral_ruido=0.02), "umbral_ruido", 1)
    assert alta.umbral_ruido == pytest.approx(0.025)
    assert cambiar(subida, "umbral_ruido", -1).umbral_ruido == pytest.approx(0.002)


def test_una_puerta_fuera_de_rango_vuelve_a_moverse():
    """Una opcion de tocar.py puede dejarla en 0, y 0 por 1.25 sigue en 0."""
    ajustes = cambiar(Ajustes(umbral_ruido=0.0), "umbral_ruido", 1)
    assert ajustes.umbral_ruido == pytest.approx(FILA["umbral_ruido"].minimo * 1.25)


def test_los_valores_no_arrastran_ruido_de_coma_flotante():
    ajustes = Ajustes()
    for _ in range(7):
        ajustes = cambiar(ajustes, "umbral_ruido", 1)
    assert ajustes.umbral_ruido == round(ajustes.umbral_ruido, 6)


def test_como_se_lee_cada_valor():
    assert FILA["espera_s"].texto(0) == "sin limite"
    assert FILA["espera_s"].texto(10) == "10 s"
    assert FILA["desfase_notas_ms"].texto(25) == "+25 ms"
    assert FILA["desfase_notas_ms"].texto(-25) == "-25 ms"
    assert FILA["umbral_ruido"].texto(0.003) == "0.0030"
    # El 0 de un desfase es un valor como cualquiera, no "sin limite".
    assert FILA["desfase_acordes_ms"].texto(0) == "+0 ms"


def test_con_valor_respeta_el_rango():
    assert con_valor(Ajustes(), "desfase_notas_ms", 900).desfase_notas_ms == 300
    assert con_valor(Ajustes(), "umbral_ruido", 0.0042).umbral_ruido == 0.0042


# ------------------------------------------------------------------ archivo

def test_sin_archivo_valen_los_de_por_defecto(tmp_path):
    assert leer(tmp_path / "no_existe.json") == (Ajustes(), ())


def test_lo_guardado_se_vuelve_a_leer_igual(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ajustes = Ajustes(espera_s=0, tolerancia_cents=45, umbral_ruido=0.0047,
                      desfase_notas_ms=20, desfase_acordes_ms=105)
    guardar(ajustes, ruta)
    assert leer(ruta) == (ajustes, ())


def test_el_archivo_se_puede_leer_a_mano(tmp_path):
    ruta = tmp_path / "ajustes.json"
    guardar(Ajustes(), ruta)
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    assert datos["espera_s"] == 10
    assert datos["tolerancia_cents"] == 35
    assert ruta.read_text(encoding="utf-8").count("\n") > len(datos)


def test_un_archivo_roto_no_traba_el_juego(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ruta.write_text("{ esto no es json", encoding="utf-8")
    ajustes, avisos = leer(ruta)
    assert ajustes == Ajustes()
    assert len(avisos) == 1 and "No se pudo leer" in avisos[0]


def test_un_archivo_que_no_es_un_objeto_se_avisa(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ruta.write_text("[1, 2]", encoding="utf-8")
    ajustes, avisos = leer(ruta)
    assert ajustes == Ajustes() and len(avisos) == 1


def test_los_valores_raros_se_avisan_y_los_buenos_se_usan(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ruta.write_text(json.dumps({
        "tolerancia_cents": 50,
        "espera_s": "mucho",
        "desfase_notas_ms": True,
        "volumen": 11,
    }), encoding="utf-8")
    ajustes, avisos = leer(ruta)
    assert ajustes == Ajustes(tolerancia_cents=50)
    assert len(avisos) == 3
    assert any("'volumen' no es un ajuste" in aviso for aviso in avisos)


def test_un_valor_fuera_de_rango_en_el_archivo_se_acota(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ruta.write_text(json.dumps({"tolerancia_cents": 5000}), encoding="utf-8")
    ajustes, avisos = leer(ruta)
    assert ajustes.tolerancia_cents == FILA["tolerancia_cents"].maximo
    assert avisos == ()


def test_las_opciones_de_tocar_van_por_encima_de_lo_guardado():
    import argparse

    from tocar import ajustes_de
    guardados = Ajustes(tolerancia_cents=50, umbral_ruido=0.005, espera_s=3)
    opciones = argparse.Namespace(
        umbral=0.004, tolerancia_ms=None, tolerancia_cents=None,
        desfase_ms=None, desfase_acorde_ms=20.0,
        # 0 es "sin limite", no "no se paso la opcion".
        espera_ms=0.0)
    assert ajustes_de(opciones, guardados) == Ajustes(
        tolerancia_cents=50, umbral_ruido=0.004, espera_s=0.0,
        desfase_acordes_ms=20.0)


def test_sin_opciones_queda_lo_guardado():
    import argparse

    from tocar import ajustes_de
    guardados = Ajustes(tolerancia_notas_ms=150)
    opciones = argparse.Namespace(
        umbral=None, tolerancia_ms=None, tolerancia_cents=None,
        desfase_ms=None, desfase_acorde_ms=None, espera_ms=None)
    assert ajustes_de(opciones, guardados) == guardados


def test_las_resonancias_se_guardan_y_se_leen(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ajustes = Ajustes(resonancias=(115.5, 216.0))
    guardar(ajustes, ruta)
    assert leer(ruta) == (ajustes, ())


def test_unas_resonancias_raras_se_ignoran_con_aviso(tmp_path):
    ruta = tmp_path / "ajustes.json"
    ruta.write_text('{"resonancias": [115.5, "mucho"]}', encoding="utf-8")
    ajustes, avisos = leer(ruta)
    assert ajustes.resonancias == ()
    assert "resonancias" in avisos[0]
