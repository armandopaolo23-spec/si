"""El modo rasgueo del diagnostico, con golpes sintetizados."""

import numpy as np
import pytest

from audio.analizador import Analizador
from audio.onset import FACTOR
from detector_notas import (CapturaArchivo, contar_golpes, modo_rasgueo,
                            programa_rasgueo)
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
    recuento = contar_golpes(tiempos, esperados)
    assert recuento.conteo == {"abajo": (16, 16), "arriba": (8, 8)}
    assert (recuento.dobles, recuento.sueltos) == (0, 0)
    assert recuento.retraso == pytest.approx(0.15)
    assert len(recuento.pares) == 24


def test_un_golpe_doble_y_un_roce_se_cuentan_aparte():
    tiempos, esperados = golpes_tocados(0.1, sin=("arriba",))
    # El detector disparo dos veces en un golpe, y la mano rozo las cuerdas
    # al volver, entre dos pulsos.
    tiempos += [5.1 + 0.15, 9.6]
    recuento = contar_golpes(tiempos, esperados)
    assert recuento.conteo == {"abajo": (16, 16), "arriba": (0, 8)}
    assert (recuento.dobles, recuento.sueltos) == (1, 1)


def test_lo_que_suena_antes_y_despues_de_las_etapas_no_cuenta():
    tiempos, esperados = golpes_tocados(0.0)
    # Tocar durante la primera cuenta o despues del final no es "de mas".
    tiempos += [1.0, 2.0, 30.0]
    recuento = contar_golpes(tiempos, esperados)
    assert (recuento.dobles, recuento.sueltos) == (0, 0)
    assert recuento.retraso == pytest.approx(0.0)


@pytest.mark.parametrize("corrido, emparejado", [(0.35, True),
                                                  (0.45, False)])
def test_con_un_golpe_por_pulso_se_admite_mas_desfase(corrido, emparejado):
    """En la primera etapa los golpes estan a un pulso: uno corrido 0.35 s
    sigue siendo ese golpe. En la segunda, a medio pulso, ya no."""
    tiempos, esperados = golpes_tocados(0.0)
    tiempos[0] += corrido
    recuento = contar_golpes(tiempos, esperados)
    assert recuento.conteo["abajo"] == ((16, 16) if emparejado else (15, 16))

    tiempos, esperados = golpes_tocados(0.0)
    indice = next(i for i, (_, _, etapa) in enumerate(esperados)
                  if etapa == 2)
    tiempos[indice] += 0.25
    assert contar_golpes(tiempos, esperados).conteo["abajo"] == (15, 16)


def audio_de_rasgueo(retraso=0.2):
    """Abajo: las seis cuerdas de G. Arriba: solo las cuatro agudas, de la
    primera a la cuarta y mas suave, como sale con la mano real."""
    _, esperados, fin = programa_rasgueo(60)
    sol = ACORDES_ABIERTOS["G"]
    muestras = int((fin + 1.5) * SR)
    x = np.zeros(muestras)
    for indice, (t, direccion, _) in enumerate(esperados):
        if direccion == "abajo":
            x += rasgueada(sol, t + retraso, muestras, semilla=indice + 1)
        else:
            x += rasgueada(sol[::-1][:4], t + retraso, muestras,
                           semilla=indice + 1, amplitud=0.08)
    x += np.random.default_rng(0).normal(0, 0.0015, muestras)
    return x.astype(np.float32), fin


FACTORES = (FACTOR, 6.0)


def filas(salida):
    tabla = salida[salida.index("Golpes detectados"):].splitlines()
    return [fila.split() for fila in tabla[2:2 + len(FACTORES)]]


def test_la_corrida_completa_arma_la_tabla_y_guarda_el_audio(tmp_path,
                                                             capsys):
    x, fin = audio_de_rasgueo()
    analizador = Analizador()
    ruta = tmp_path / "rasgueo.wav"

    total = modo_rasgueo(CapturaFalsa(x), analizador, factores=FACTORES,
                         ruta_audio=ruta)

    salida = capsys.readouterr().out
    hoy, antes = filas(salida)
    # El factor de hoy ve todos los golpes hacia abajo sin inventar
    # ninguno; el de antes de medir con la guitarra real, menos de la mitad.
    # Los golpes hacia arriba, suaves y de cuatro cuerdas, siguen costando.
    assert hoy[:2] == ["3.0", "16/16"]
    assert hoy[3:] == ["0", "0", "0", "<-", "el", "de", "hoy"]
    assert antes[0] == "6.0"
    assert int(antes[1].split("/")[0]) < 8
    # Se toco 0.2 s despues de cada aviso. El rasgueo tarda 90 ms en cruzar
    # las seis cuerdas y el ataque se marca donde el flujo supera el umbral,
    # que puede ser a mitad del barrido.
    linea = next(l for l in salida.splitlines() if l.startswith("Tus golpes"))
    assert 0.2 <= float(linea.split()[5]) <= 0.25
    assert "Nivel de los golpes abajo :" in salida
    assert "Nivel de los golpes arriba:" in salida
    # El analizador recibido es el del primer ajuste: lo que cuenta es suyo.
    assert total == 16 + int(hoy[2].split("/")[0])
    assert analizador.t_actual >= fin + 1.0
    # Los avisos salieron en orden y llegaron hasta el final.
    assert salida.index("1)") < salida.index("2)") < salida.rindex("listo")
    assert ruta.exists()


def test_el_audio_guardado_se_repite_con_el_mismo_resultado(tmp_path,
                                                            capsys):
    x, _ = audio_de_rasgueo()
    ruta = tmp_path / "rasgueo.wav"
    modo_rasgueo(CapturaFalsa(x), Analizador(), factores=FACTORES,
                 ruta_audio=ruta)
    en_vivo = filas(capsys.readouterr().out)

    captura = CapturaArchivo(ruta)
    assert captura.sr == SR
    modo_rasgueo(captura, Analizador(sr=captura.sr), factores=FACTORES)
    repetido = filas(capsys.readouterr().out)

    assert repetido == en_vivo
