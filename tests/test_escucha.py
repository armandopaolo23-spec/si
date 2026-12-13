"""Pruebas del modelo de la pantalla de calibracion, con marcos inventados."""

import pytest

from audio.analizador import CONF_MINIMA, MarcoAnalizado
from audio.calibracion import estadisticas, sugerir_puerta
from audio.notas import midi_a_hz
from juego.escucha import (APAGADAS, DURACION_S, GUITARRA, NIVEL_MAXIMO, NIVEL_MINIMO,
                           PREPARACION_S, SILENCIO, Escucha, cuerda_al_aire,
                           posicion_nivel)
from nucleo.acordes import ACORDES_ABIERTOS
from nucleo.simulacion import energias_de

PASO = 0.02          # segundos entre marco y marco, como a 50 cuadros/s


class AtaqueFalso:
    def __init__(self, f0=None, energias=None, t=0.0, picos=()):
        self.f0 = f0
        self.energias = energias
        self.t = t
        self.picos = picos


class Reloj:
    """Entrega marcos con el tiempo siempre hacia adelante."""

    def __init__(self):
        self.t = 0.0

    def marco(self, nivel=0.02, midi=None, confianza=0.95):
        self.t += PASO
        f0 = midi_a_hz(midi) if midi is not None else 0.0
        return MarcoAnalizado(self.t, nivel, f0,
                              confianza if midi is not None else 0.0, 0.0, 0.0)


@pytest.fixture
def escucha():
    return Escucha(dict(ACORDES_ABIERTOS))


def test_el_medidor_va_en_escala_logaritmica():
    assert posicion_nivel(0.0) == 0.0
    assert posicion_nivel(NIVEL_MINIMO) == 0.0
    assert posicion_nivel(NIVEL_MAXIMO) == pytest.approx(1.0)
    assert posicion_nivel(10.0) == 1.0
    # La media geometrica cae en la mitad.
    medio = (NIVEL_MINIMO * NIVEL_MAXIMO) ** 0.5
    assert posicion_nivel(medio) == pytest.approx(0.5)
    assert posicion_nivel(0.001) < posicion_nivel(0.003) < posicion_nivel(0.01)


def test_las_cuerdas_al_aire_se_numeran_de_la_6a_a_la_1a():
    assert cuerda_al_aire(40) == 6
    assert cuerda_al_aire(64) == 1
    assert cuerda_al_aire(52) is None


def test_una_cuerda_al_aire_se_lee_como_en_un_afinador(escucha):
    reloj = Reloj()
    escucha.oir(reloj.marco(midi=40.08), umbral_ruido=0.003)
    assert escucha.afinador.nombre == "E2"
    assert escucha.afinador.cents == pytest.approx(8.0, abs=0.01)
    assert escucha.afinador.cuerda == 6
    lecturas = {lectura.cuerda: lectura for lectura in escucha.cuerdas}
    assert lecturas[6].cents == pytest.approx(8.0, abs=0.01)
    assert lecturas[6].sonando
    assert lecturas[5].cents is None and not lecturas[5].sonando


def test_la_lectura_de_la_cuerda_queda_cuando_deja_de_sonar(escucha):
    reloj = Reloj()
    escucha.oir(reloj.marco(midi=45 - 0.12), umbral_ruido=0.003)
    escucha.oir(reloj.marco(nivel=0.001), umbral_ruido=0.003)
    assert escucha.afinador is None
    assert escucha.silencio
    quinta = escucha.cuerdas[1]
    assert quinta.nombre == "A2"
    assert quinta.cents == pytest.approx(-12.0, abs=0.01)
    assert not quinta.sonando


def test_una_nota_que_no_es_cuerda_al_aire_no_deja_lectura(escucha):
    escucha.oir(Reloj().marco(midi=52), umbral_ruido=0.003)
    assert escucha.afinador.nombre == "E3"
    assert escucha.afinador.cuerda is None
    assert all(lectura.cents is None for lectura in escucha.cuerdas)


def test_sin_confianza_suena_algo_pero_sin_nota(escucha):
    escucha.oir(Reloj().marco(midi=40, confianza=CONF_MINIMA - 0.1),
                umbral_ruido=0.003)
    assert escucha.afinador is None
    assert not escucha.silencio


def test_el_mismo_marco_no_se_cuenta_dos_veces(escucha):
    """Sin audio nuevo la aplicacion pasa otra vez el ultimo marco."""
    reloj = Reloj()
    marco = reloj.marco(midi=40)
    escucha.oir(marco, umbral_ruido=0.003)
    escucha.oir(reloj.marco(nivel=0.001), umbral_ruido=0.003)
    escucha.oir(marco, umbral_ruido=0.003)
    assert escucha.afinador is None


def test_una_nota_clara_se_muestra_como_nota(escucha):
    escucha.oir(None, [AtaqueFalso(f0=midi_a_hz(55))])
    assert escucha.golpe.nota == "G3"
    assert escucha.golpe.acorde is None


def test_un_rasgueo_dice_a_que_se_parece_y_que_cuerda_falta(escucha):
    em_sin_sexta = energias_de((47, 52, 55, 59, 64))
    escucha.oir(None, [AtaqueFalso(energias=em_sin_sexta)])
    golpe = escucha.golpe
    assert golpe.nota is None
    assert golpe.acorde == "Em"
    assert golpe.total == 6
    assert golpe.faltan == ("6a (E2)",)


def test_un_rasgueo_completo_no_tiene_faltantes(escucha):
    escucha.oir(None, [AtaqueFalso(energias=energias_de(ACORDES_ABIERTOS["C"]))])
    assert escucha.golpe.acorde == "C"
    assert escucha.golpe.faltan == ()


def test_un_rasgueo_sin_ventana_armonica_no_borra_el_anterior(escucha):
    escucha.oir(None, [AtaqueFalso(energias=energias_de(ACORDES_ABIERTOS["G"]))])
    escucha.oir(None, [AtaqueFalso(energias=None)])
    assert escucha.golpe.acorde == "G"


def test_reconoce_los_acordes_que_se_le_pasan():
    """En el juego van tambien los de las pistas, como B7."""
    b7 = (47, 51, 57, 59, 66)
    escucha = Escucha({**ACORDES_ABIERTOS, "B7": b7})
    escucha.oir(None, [AtaqueFalso(energias=energias_de(b7))])
    assert escucha.golpe.acorde == "B7"


# ---------------------------------------------------------------- medicion

def recorrer(escucha, reloj, segundos, nivel):
    for _ in range(int(round(segundos / PASO))):
        escucha.oir(reloj.marco(nivel=nivel), umbral_ruido=0.003)


def test_la_medicion_pasa_por_silencio_y_guitarra(escucha):
    reloj = Reloj()
    assert escucha.medicion is None
    escucha.medir()
    assert escucha.medicion.etapa == SILENCIO
    recorrer(escucha, reloj, 0.5, 0.001)
    assert escucha.medicion.preparando
    # Durante la preparacion la cuenta muestra la etapa entera.
    assert escucha.medicion.restante == DURACION_S[SILENCIO]
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[SILENCIO], 0.001)
    assert escucha.medicion.etapa == GUITARRA
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[GUITARRA] + 0.1, 0.02)
    assert escucha.medicion is None
    assert escucha.puerta is not None


def test_la_puerta_sugerida_es_la_de_la_calibracion_de_la_cli(escucha):
    """Misma cuenta que detector_notas.py --calibrar, sobre lo medido."""
    reloj = Reloj()
    escucha.medir()
    # La preparacion de cada etapa no se mide: el clic de la tecla y la mano
    # que va a la guitarra no son ruido de sala.
    recorrer(escucha, reloj, PREPARACION_S - PASO, 0.05)
    recorrer(escucha, reloj, DURACION_S[SILENCIO] + 2 * PASO, 0.001)
    recorrer(escucha, reloj, PREPARACION_S - PASO, 0.0)
    recorrer(escucha, reloj, DURACION_S[GUITARRA] + 3 * PASO, 0.02)
    esperada = sugerir_puerta(estadisticas([0.001]), estadisticas([0.02]))
    assert escucha.puerta.umbral == pytest.approx(esperada.umbral)
    assert escucha.puerta.separacion_nivel == pytest.approx(20.0)
    assert escucha.puerta.avisos == ()


def test_si_la_guitarra_no_se_separa_del_ruido_se_avisa(escucha):
    reloj = Reloj()
    escucha.medir()
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[SILENCIO] + 0.1, 0.004)
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[GUITARRA] + 0.1, 0.005)
    assert escucha.puerta.avisos


def test_volver_a_medir_borra_la_sugerencia(escucha):
    reloj = Reloj()
    escucha.medir()
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[SILENCIO] + 0.1, 0.001)
    recorrer(escucha, reloj, PREPARACION_S + DURACION_S[GUITARRA] + 0.1, 0.02)
    escucha.medir()
    assert escucha.puerta is None
    assert escucha.medicion.etapa == SILENCIO


def test_reiniciar_deja_todo_como_al_entrar(escucha):
    reloj = Reloj()
    escucha.oir(reloj.marco(midi=40), [AtaqueFalso(f0=midi_a_hz(40))], 0.003)
    escucha.medir()
    escucha.reiniciar()
    assert escucha.afinador is None and escucha.golpe is None
    assert escucha.medicion is None and escucha.puerta is None
    assert all(lectura.cents is None for lectura in escucha.cuerdas)
    # Despues de reiniciar acepta marcos de un reloj que empieza de nuevo.
    escucha.oir(Reloj().marco(midi=45), umbral_ruido=0.003)
    assert escucha.afinador.nombre == "A2"


def apagadas(escucha, reloj, golpes):
    """Mide con las cuerdas apagadas, con un golpe cada medio segundo."""
    escucha.medir_resonancias()
    picos = ((115.5, 1.0), (216.0, 0.6))
    siguiente = None
    while escucha.medicion is not None:
        marco = reloj.marco()
        if siguiente is None:
            siguiente = marco.t + PREPARACION_S + 0.1
        ataques = ()
        if golpes and marco.t >= siguiente:
            ataques = (AtaqueFalso(energias=energias_de((40,)), t=marco.t,
                                   picos=picos),)
            golpes -= 1
            siguiente += 0.5
        escucha.oir(marco, ataques)
    assert escucha.medicion is None


def test_las_cuerdas_apagadas_dan_las_resonancias(escucha):
    reloj = Reloj()
    escucha.medir_resonancias()
    escucha.oir(reloj.marco())
    assert escucha.medicion.etapa == APAGADAS
    apagadas(escucha, reloj, 6)
    assert escucha.golpes_apagados == 6
    assert escucha.resonancias == pytest.approx((115.5, 216.0))


def test_con_pocos_golpes_no_hay_resonancias_que_aplicar(escucha):
    apagadas(escucha, Reloj(), 2)
    assert escucha.golpes_apagados == 2
    assert escucha.resonancias is None
