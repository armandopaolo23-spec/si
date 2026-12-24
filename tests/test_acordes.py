"""Pruebas del reconocimiento de acordes.

Las unitarias usan vectores de energia construidos a mano; la de integracion
sintetiza rasgueos y los hace pasar por el analizador y el evaluador reales.
"""

import numpy as np
import pytest

from audio.analizador import SALTO, Analizador
from audio.croma import MIDI_MAXIMO, MIDI_MINIMO, NOTAS, MedidorArmonico
from audio.notas import midi_a_hz
from nucleo.acordes import (ACORDES_ABIERTOS, FRACCION_MINIMA, croma,
                            nombrar, notas_presentes, plantilla, reconocer,
                            similitud)
from nucleo.evaluador import Deteccion, Evaluador
from nucleo.pista import cargar
from nucleo.simulacion import energias_de
from tests.sintesis import SR, pulsacion

EM = ACORDES_ABIERTOS["Em"]
AM = ACORDES_ABIERTOS["Am"]
DO = ACORDES_ABIERTOS["C"]


def rasgueada(notas, t0, muestras, retardo=0.018, semilla=0, amplitud=0.12):
    """Un rasgueo: las cuerdas se barren, no suenan juntas."""
    x = np.zeros(muestras)
    for indice, midi in enumerate(notas):
        golpe = pulsacion(midi_a_hz(midi), 2.2, amplitud=amplitud,
                          decaimiento=0.9, recorte_graves=0.6,
                          semilla=semilla * 13 + indice)
        inicio = int((t0 + indice * retardo) * SR)
        fin = min(muestras, inicio + len(golpe))
        x[inicio:fin] += golpe[:fin - inicio]
    return x


# ------------------------------------------------------------------- croma

def test_el_croma_tiene_doce_clases_y_esta_normalizado():
    vector = croma(energias_de(EM))
    assert len(vector) == 12
    assert np.linalg.norm(vector) == pytest.approx(1.0)


def test_el_croma_de_nada_es_nulo():
    assert not croma(np.zeros(NOTAS)).any()
    assert not croma(None).any()


def test_la_plantilla_incluye_los_armonicos():
    """Sin armonicos la plantilla no se parece a lo que mide el microfono: el
    tercer armonico de una nota cae en su quinta."""
    sin_armonicos = plantilla([40], armonicos=1)
    con_armonicos = plantilla([40], armonicos=4)
    assert np.count_nonzero(con_armonicos) > np.count_nonzero(sin_armonicos)
    # El tercer armonico de E2 es un Si.
    assert con_armonicos[11] > 0


def test_la_similitud_de_algo_consigo_mismo_es_uno():
    assert similitud(plantilla(EM), plantilla(EM)) == pytest.approx(1.0)


@pytest.mark.parametrize("nombre", sorted(ACORDES_ABIERTOS))
def test_el_croma_nombra_cada_acorde_abierto(nombre):
    oido, puntaje = nombrar(energias_de(ACORDES_ABIERTOS[nombre]))
    assert oido == nombre
    assert puntaje > 0.8


def test_nombrar_sin_energias_no_devuelve_nada():
    assert nombrar(None) == (None, 0.0)
    assert nombrar(np.zeros(NOTAS)) == (None, 0.0)


# -------------------------------------------------------------- presencia

def test_presencia_de_las_notas_que_suenan():
    presentes = notas_presentes(energias_de(EM), EM)
    assert all(presentes)


def test_una_nota_que_no_suena_se_nota():
    """Las graves son las fiables: los armonicos van hacia arriba, asi que
    nada puede poner un E2 que no se toco."""
    sin_el_bajo = [m for m in EM if m != 40]
    presentes = notas_presentes(energias_de(sin_el_bajo), EM)
    assert presentes[0] is False
    assert sum(presentes) >= len(EM) - 2


def test_presencia_sin_energias_es_todo_falso():
    assert notas_presentes(None, EM) == (False,) * len(EM)
    assert notas_presentes(np.zeros(NOTAS), EM) == (False,) * len(EM)


def test_el_piso_se_adapta_al_nivel_de_entrada():
    """El mismo acorde mas fuerte o mas flojo tiene que dar lo mismo: el piso
    sale de un percentil de lo medido, no de un valor absoluto."""
    base = energias_de(EM)
    for escala in (0.01, 1.0, 100.0):
        assert notas_presentes(base * escala, EM) == notas_presentes(base, EM)


# ------------------------------------------------------------- reconocer

def test_reconoce_el_acorde_pedido():
    resultado = reconocer(energias_de(EM), EM, nombre="Em")
    assert resultado.acertado
    assert resultado.fraccion == 1.0
    assert resultado.faltantes == ()
    assert resultado.nombre_oido == "Em"


@pytest.mark.parametrize("ajeno", ["Am", "C", "G", "D", "A"])
def test_rechaza_otro_acorde(ajeno):
    """Do comparte dos de las tres notas de Mi menor, y aun asi se rechaza."""
    resultado = reconocer(energias_de(ACORDES_ABIERTOS[ajeno]), EM,
                          nombre="Em")
    assert not resultado.acertado


def con_relleno(fuertes, flojas, ausentes=()):
    """Espectro como el del microfono de una laptop con guitarra real.

    Casi todos los semitonos tienen algo de energia (ruido de las cuerdas,
    eco de la habitacion, resonancias de la caja), asi que notas que nadie
    toco quedan por encima del piso de presencia, aunque mucho mas bajas que
    las tocadas. Y la nota mas grave casi no llega.
    """
    energias = np.full(NOTAS, 0.02)
    for midi in fuertes:
        energias[midi - MIDI_MINIMO] = 1.0
    for midi in flojas:
        energias[midi - MIDI_MINIMO] = 0.2
    for midi in ausentes:
        energias[midi - MIDI_MINIMO] = 0.02
    return energias


def test_un_em_no_pasa_por_am_aunque_el_relleno_complete_sus_notas():
    """El error que aparecio con la guitarra real: pedido Am, tocado Em, y
    se aceptaba.

    Am pasaba la presencia entera, porque el relleno ponia A2, A3 y C4 por
    encima del piso; y Em no le podia ganar, porque sin E2 le faltaba una
    nota. Lo que decide ahora son las notas que los distinguen: el si y el
    sol de Em suenan mucho mas que el la y el do de Am.
    """
    acordes = dict(ACORDES_ABIERTOS)
    energias = con_relleno(fuertes=[47, 52, 55, 59, 64], flojas=[45, 57, 60],
                           ausentes=[40])
    assert notas_presentes(energias, AM) == (True,) * len(AM)
    resultado = reconocer(energias, AM, nombre="Am", acordes=acordes)
    assert not resultado.acertado
    assert resultado.nombre_oido == "Em"
    assert reconocer(energias, EM, nombre="Em", acordes=acordes).acertado


@pytest.mark.parametrize("tocado", ["A", "Amaj7"])
def test_un_acorde_que_contiene_a_otro_decide_por_la_nota_de_mas(tocado):
    """Amaj7 es A con un sol sostenido. No hay nota de A que no este en Amaj7,
    asi que lo que separa a uno del otro es si ese sol sostenido suena."""
    acordes = {**ACORDES_ABIERTOS, "Amaj7": (45, 52, 56, 61, 64)}
    energias = energias_de(acordes[tocado])
    for pedido in ("A", "Amaj7"):
        resultado = reconocer(energias, acordes[pedido], nombre=pedido,
                              acordes=acordes)
        assert resultado.acertado == (pedido == tocado), pedido


@pytest.mark.parametrize("pedido, rival, notas_rival", [
    ("G", "Gmaj7", (43, 47, 50, 55, 59, 66)),
    ("E", "E9", (40, 47, 50, 56, 59, 66)),
])
def test_un_armonico_del_acorde_pedido_no_lo_vuelve_otro(pedido, rival,
                                                         notas_rival):
    """El si2 de un G trae solo el fa#4 que distingue a Gmaj7: con los dos en
    la pista, G no se aceptaba nunca aunque se tocara perfecto."""
    acordes = {**ACORDES_ABIERTOS, rival: notas_rival}
    midis = ACORDES_ABIERTOS[pedido]
    assert reconocer(energias_de(midis), midis, nombre=pedido,
                     acordes=acordes).acertado


def test_un_armonico_tampoco_cuenta_si_el_otro_no_contiene_al_pedido():
    """G7 y Gmaj7 se distinguen por fa y fa#: un G7 trae el fa#4 solo."""
    acordes = {**ACORDES_ABIERTOS, "G7": (43, 47, 50, 55, 59, 65),
               "Gmaj7": (43, 47, 50, 55, 59, 66)}
    energias = energias_de(acordes["G7"])
    # El fa apenas llega y el fa#, que es armonico del si2, suena mas.
    energias[65 - MIDI_MINIMO] = energias[66 - MIDI_MINIMO] * 0.5
    assert reconocer(energias, acordes["G7"], nombre="G7",
                     acordes=acordes).acertado


@pytest.mark.parametrize("nivel, acertado", [(0.2, True), (0.9, False)])
def test_una_nota_vecina_solo_cuenta_si_suena_casi_igual(nivel, acertado):
    """Cmaj7 es Em con un do3, pegado al si2 de Em. Flojo es lo que derrama
    el si; fuerte, es que se toco Cmaj7."""
    acordes = {**ACORDES_ABIERTOS, "Cmaj7": (48, 52, 55, 59, 64)}
    energias = con_relleno(fuertes=EM, flojas=[])
    energias[48 - MIDI_MINIMO] = nivel
    assert reconocer(energias, EM, nombre="Em",
                     acordes=acordes).acertado == acertado


def test_la_fraccion_minima_es_configurable():
    faltan_dos = [m for m in EM if m not in (40, 47)]
    energias = energias_de(faltan_dos)
    assert not reconocer(energias, EM, nombre="Em").acertado
    assert reconocer(energias, EM, fraccion_minima=0.5, nombre="Em").acertado


def test_sin_nombre_esperado_solo_mira_la_presencia():
    """Util para un acorde que no este entre las plantillas abiertas."""
    resultado = reconocer(energias_de(EM), EM)
    assert resultado.acertado
    assert FRACCION_MINIMA <= resultado.fraccion


# ------------------------------------------------------ medida del espectro

def test_el_medidor_necesita_la_ventana_completa():
    medidor = MedidorArmonico(SR)
    assert not medidor.energia_por_nota(np.zeros(100)).any()


def test_el_medidor_encuentra_una_nota_sola():
    medidor = MedidorArmonico(SR)
    muestras = pulsacion(midi_a_hz(45), 1.0, amplitud=0.2, decaimiento=0.4)
    energias = medidor.energia_por_nota(muestras)
    assert energias.argmax() + MIDI_MINIMO in (45, 45 + 12)
    assert MIDI_MINIMO <= 45 <= MIDI_MAXIMO


def seno(hz, amplitud=0.1, segundos=0.5):
    """Un tono puro que decae, como una resonancia de la caja."""
    t = np.arange(int(segundos * SR)) / SR
    return amplitud * np.sin(2 * np.pi * hz * t) * np.exp(-t / 0.3)


def energia(energias, midi):
    return energias[midi - MIDI_MINIMO]


def test_una_nota_fuerte_no_le_presta_energia_a_la_vecina():
    """Con el maximo de la banda, el La3 de un Am le daba al Sol#3 la mitad
    de su energia y el Am pasaba por E. Por picos, cada uno tiene la suya."""
    energias = MedidorArmonico(SR).energia_por_nota(seno(midi_a_hz(57)))
    assert energia(energias, 56) < 0.05 * energia(energias, 57)
    assert energia(energias, 58) < 0.05 * energia(energias, 57)


def test_cada_pico_va_a_su_semitono_aunque_caiga_entre_dos():
    """Entre punto y punto de la FFT hay 5.4 Hz: sin interpolar, un Sol2
    de 98 Hz subido 30 cents cae en el punto de 102.3 Hz, que ya es Sol#2."""
    energias = MedidorArmonico(SR).energia_por_nota(
        seno(midi_a_hz(43) * 2 ** (30 / 1200)))
    assert energias.argmax() + MIDI_MINIMO == 43


# --------------------------------------------------------- de punta a punta

def test_una_pista_de_acordes_tocada_entera_con_audio():
    """La prueba que importa: rasgueos sintetizados entrando por el motor
    real y saliendo calificados por el evaluador real."""
    pista = cargar("pistas/ejercicios/03_acordes_basicos.json")
    muestras = int((pista.duracion + 1.0) * SR)
    x = np.zeros(muestras)
    for indice, evento in enumerate(pista.eventos):
        x += rasgueada(evento.notas, evento.t, muestras, semilla=indice + 1)
    x = (x + np.random.default_rng(0).normal(0, 0.0015, muestras)).astype(
        np.float32)

    analizador = Analizador()
    evaluador = Evaluador(pista)
    for inicio in range(0, len(x), SALTO):
        ataques = analizador.procesar(x[inicio:inicio + SALTO])
        evaluador.avanzar(analizador.t_actual,
                          [Deteccion(t=a.t, f0=a.f0, energias=a.energias)
                           for a in ataques])
    evaluador.avanzar(1e6)

    resumen = evaluador.resumen
    assert resumen.aciertos == resumen.total == len(pista.eventos)
    assert resumen.fallos == 0
    assert resumen.extras == 0


def test_un_rasgueo_no_entrega_pitch_pero_si_energias():
    """Es la razon de existir de este modulo: YIN no sirve para un acorde."""
    muestras = int(3.0 * SR)
    x = rasgueada(EM, 0.5, muestras, semilla=3)
    x = (x + np.random.default_rng(1).normal(0, 0.0015, muestras)).astype(
        np.float32)
    analizador = Analizador()
    ataques = []
    for inicio in range(0, len(x), SALTO):
        ataques += analizador.procesar(x[inicio:inicio + SALTO])

    assert len(ataques) == 1
    assert ataques[0].nota is None          # YIN no encontro periodicidad
    assert ataques[0].energias is not None
    assert reconocer(ataques[0].energias, EM, nombre="Em").acertado
