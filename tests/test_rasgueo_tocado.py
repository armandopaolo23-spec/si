"""El ejercicio de Em, Am y B7 rasgueado entero, con audio sintetizado.

Es la prueba de punta a punta de la entrega 2: el patron completo, golpe por
golpe, pasa por el analizador y la sesion como pasaria el microfono. Quien
toca lleva el ritmo por su cuenta desde el primer golpe y no mira si la
pista se detuvo: en el modo espera eso solo sale bien si la pista, al
aceptar cada acorde, sigue desde el golpe y no desde que llego la deteccion.
"""

import numpy as np
import pytest

from audio.analizador import SALTO, Analizador
from audio.notas import midi_a_hz
from juego.sesion import ESPERA, RESULTADOS, RITMO, Sesion
from nucleo.compases import cargar
from nucleo.evaluador import GOLPE_A_TIEMPO
from tests.sintesis import SR, pulsacion

VISTA = 3.0
POR_CUERDA_S = 0.012      # lo que tarda la pua de una cuerda a la siguiente
CRUCE_S = 0.010           # una cuerda que se vuelve a pulsar no corta en seco


def rasgueo(notas, golpe, semilla):
    """Abajo, todas las cuerdas de grave a aguda; arriba, las cuatro agudas."""
    cuerdas = sorted(notas)
    amplitud = 0.14 if golpe.endswith(">") else 0.11
    if golpe.startswith("U"):
        cuerdas = cuerdas[::-1][:4]
        amplitud *= 0.8
    x = np.zeros(int((1.5 + len(cuerdas) * POR_CUERDA_S) * SR))
    for indice, midi in enumerate(cuerdas):
        onda = pulsacion(midi_a_hz(midi), 1.5, amplitud=amplitud,
                         decaimiento=0.9, recorte_graves=0.6,
                         semilla=semilla * 13 + indice)
        inicio = int(indice * POR_CUERDA_S * SR)
        x[inicio:inicio + len(onda)] += onda
    return x


def audio_del_ejercicio(pista):
    """Cada golpe y cada nota en su instante, mas la entrada de la vista."""
    largo = int((VISTA + pista.duracion + 2.0) * SR)
    x = np.random.default_rng(0).normal(0.0, 0.0015, largo)
    cruce = int(CRUCE_S * SR)
    sonando, vigente = [], ()
    for indice, evento in enumerate(pista.eventos):
        if evento.tipo == "acorde":
            vigente = evento.notas
        if evento.tipo == "nota":
            onda = pulsacion(midi_a_hz(evento.midi), 1.0, amplitud=0.15,
                             recorte_graves=0.6, semilla=indice)
        else:
            onda = rasgueo(vigente, evento.golpe, semilla=indice)
        inicio = int((VISTA + evento.t) * SR)
        # La pua vuelve a pulsar las cuerdas: lo que sonaba se apaga.
        recortados = []
        for desde, previa in sonando:
            hasta = max(0, min(len(previa), inicio - desde + cruce))
            previa = previa[:hasta].copy()
            if hasta > inicio - desde:
                previa[inicio - desde:] *= np.linspace(
                    1.0, 0.0, hasta - (inicio - desde))
            recortados.append((desde, previa))
        sonando = recortados + [(inicio, onda)]
    for desde, onda in sonando:
        hasta = min(largo, desde + len(onda))
        x[desde:hasta] += onda[:hasta - desde]
    return x.astype(np.float32)


@pytest.fixture(scope="module")
def ejercicio():
    pista = cargar("pistas/ejercicio-em-am-b7.json")
    return pista, audio_del_ejercicio(pista)


@pytest.mark.parametrize("modo", [RITMO, ESPERA])
def test_el_ejercicio_rasgueado_entero(ejercicio, modo):
    pista, audio = ejercicio
    sesion = Sesion([pista], ventana_vista_s=VISTA, modo=modo, espera_s=0)
    analizador = Analizador()
    sesion.empezar(0.0)
    a_tiempo = []
    for inicio in range(0, len(audio) - SALTO + 1, SALTO):
        resultados = sesion.avanzar(
            analizador.t_actual,
            analizador.procesar(audio[inicio:inicio + SALTO]))
        a_tiempo += [pista.eventos[r.indice].golpe[0] for r in resultados
                     if r.tipo == GOLPE_A_TIEMPO]
        if sesion.estado == RESULTADOS:
            break

    resumen = sesion.resumen
    assert sesion.estado == RESULTADOS
    assert resumen.aciertos == resumen.total == 23
    assert resumen.fallos == 0
    assert resumen.extras <= 1
    golpes = [e.golpe[0] for e in pista.eventos if e.tipo == "golpe"]
    assert (golpes.count("D"), golpes.count("U")) == (23, 42)
    assert a_tiempo.count("D") == 23
    # Los golpes arriba son el punto debil: cuatro cuerdas que se vuelven a
    # pulsar mientras suenan casi no cambian el espectro, y el detector de
    # ataques ve solo la mitad (con este audio, 20 de 42; con la guitarra
    # real se midieron 4 de 8). Por eso un golpe perdido no es un fallo.
    assert a_tiempo.count("U") >= 15
