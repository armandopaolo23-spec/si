#!/usr/bin/env python3
"""Diagnostico del motor de audio en vivo, antes de montar el juego encima.

Cinco modos:

  ataques (por defecto)  Una linea por cada pulsacion detectada, con nota,
                         desviacion en cents, confianza y timestamp. Es el
                         entregable de la fase 1 y lo que consumira el juego.

  afinador               Lectura continua de pitch con barra de afinacion.
                         Sirve para comprobar que el microfono capta bien las
                         cuerdas graves y para afinar la guitarra.

  calibrar               Mide el ruido de sala y el nivel de la guitarra, y
                         sugiere los umbrales para *tu* microfono. Conviene
                         correrlo antes que nada.

  acordes                Una etapa guiada por acorde: para cada rasgueo,
                         que diria el reconocedor de cada acorde indicado y
                         por que, y al final una tabla de lo que aceptaria
                         el juego. Guarda las energias medidas y el audio,
                         para revisar el reconocedor con el microfono real
                         y repetir el analisis con --repetir sin volver a
                         tocar.
                         X como acorde es rasguear con las cuerdas apagadas:
                         mide lo que suena la caja sin ninguna nota.

  rasgueo                Golpes guiados por un pulso en pantalla: primero
                         solo hacia abajo, despues abajo y arriba. Cuenta
                         cuantos detecta el juego de cada tipo, con varios
                         ajustes del detector a la vez sobre el mismo audio.
                         Guarda ese audio en medicion_rasgueo.wav, para
                         repetir el analisis con --repetir sin volver a tocar.

Instalacion (Ubuntu):
    sudo apt install libportaudio2
    pip install numpy sounddevice

Uso:
    python3 detector_notas.py --lista           # ver dispositivos de entrada
    python3 detector_notas.py                   # modo ataques
    python3 detector_notas.py --calibrar        # medir umbrales de tu micro
    python3 detector_notas.py --afinador        # modo afinador
    python3 detector_notas.py --acordes Em,Am,B7   # diagnostico de acordes
    python3 detector_notas.py --acordes X,C,G,Em,Am   # con cuerdas apagadas
    python3 detector_notas.py --acordes C,G --repetir medicion_acordes.wav
    python3 detector_notas.py --rasgueo         # golpes abajo y arriba
    python3 detector_notas.py --rasgueo --repetir medicion_rasgueo.wav
    python3 detector_notas.py --dispositivo 3   # forzar un dispositivo
    python3 detector_notas.py --umbral 0.006    # subir la puerta de ruido
    python3 detector_notas.py --sr 48000        # si el micro no acepta 44100
"""

import argparse
import json
import sys
import wave
from collections import deque
from dataclasses import dataclass

import numpy as np

from audio.analizador import Analizador
from audio.onset import FACTOR, DetectorOnset
from audio.calibracion import estadisticas, recomendar
from audio.captura import BLOQUE, SR, Captura, dispositivos
from audio.notas import CUERDAS_ESTANDAR, hz_a_nota, midi_a_hz, nombre_midi
from nucleo.acordes import (ACORDES_ABIERTOS, FRACCION_MINIMA, nombrar,
                            reconocer)
from nucleo.compases import cargar_canciones


def barra_afinacion(cents, ancho=21):
    """Barra visual: el centro es la nota afinada, +-50 cents a los lados."""
    centro = ancho // 2
    posicion = int(round(centro + (cents / 50.0) * centro))
    posicion = max(0, min(ancho - 1, posicion))
    celdas = ["-"] * ancho
    celdas[centro] = "|"
    celdas[posicion] = "#"
    return "".join(celdas)


def referencia_cuerdas():
    return ", ".join(
        f"{6 - i}a {nombre_midi(m)}={midi_a_hz(m):.2f} Hz"
        for i, m in enumerate(CUERDAS_ESTANDAR)
    )


def modo_ataques(captura, analizador, detalle=False):
    print("Modo ataques. Toca notas sueltas. Ctrl+C para salir.")
    print("Referencia:", referencia_cuerdas())
    print()
    cabecera = (f"{'t (s)':>8}  {'nota':<11} {'Hz':>8}  {'cents':>7}  "
                f"{'conf':>5}  {'nivel':>7}")
    if detalle:
        # dt es el hueco desde el ataque anterior, y flujo/umbral dicen por
        # cuanto margen disparo: juntos distinguen "disparo de mas" de
        # "se toco de mas".
        cabecera += f"  {'dt':>6}  {'flujo':>8}  {'umbral':>8}  {'margen':>7}"
    print(cabecera)

    total = 0
    t_anterior = None
    # Las ultimas ventanas analizadas, para mostrar como cambio la lectura de
    # pitch desde el ataque hasta que se emitio. El bloque de la captura es
    # un salto del analizador, asi que hay una ventana por bloque.
    marcos = deque(maxlen=2 * analizador.saltos_acorde)
    for bloque in captura.bloques():
        nuevos = analizador.procesar(bloque)
        marcos.append(analizador.ultimo_marco)
        for ataque in nuevos:
            total += 1
            if ataque.nota is None:
                # Un rasgueo no da pitch: lo que lo describe es el acorde al
                # que se parece su espectro.
                acorde, puntaje = nombrar(ataque.energias)
                etiqueta = f"~{acorde or '?'} (rasgueo)"
                linea = (f"{ataque.t:8.3f}  {etiqueta:<11} "
                         f"{'':>8}  {'':>7}  {puntaje:5.2f}  "
                         f"{ataque.nivel:7.4f}")
            else:
                nota = ataque.nota
                linea = (f"{ataque.t:8.3f}  "
                         f"{nota.nombre + ' (' + nota.nombre_es + ')':<11} "
                         f"{ataque.f0:8.2f}  {nota.cents:+7.1f}  "
                         f"{ataque.confianza:5.2f}  {ataque.nivel:7.4f}")
            if detalle:
                hueco = "     -" if t_anterior is None \
                    else f"{ataque.t - t_anterior:6.3f}"
                margen = ataque.flujo / ataque.umbral if ataque.umbral else 0.0
                linea += (f"  {hueco}  {ataque.flujo:8.2f}  "
                          f"{ataque.umbral:8.2f}  {margen:6.1f}x")
            print(linea)
            if detalle:
                print(traza_de_pitch(
                    marcos, ataque.t + analizador.retardo_onset_s,
                    analizador.conf_minima))
            t_anterior = ataque.t
    return total


def traza_de_pitch(marcos, t_disparo, conf_minima):
    """La lectura de YIN en cada ventana desde la que disparo el ataque.

    Muestra si la nota cambia mientras se mide: por ejemplo, si el golpe
    arranca con la resonancia de la caja y recien despues aparece la cuerda.
    Un punto es una ventana sin pitch claro.
    """
    desde = [m for m in marcos if m.t >= t_disparo - 1e-6]
    lecturas = " ".join(f"{m.f0:.0f}" if m.f0 and m.confianza >= conf_minima
                        else "." for m in desde)
    if not desde:
        return "          (sin ventanas)"
    return (f"          Hz por ventana: {lecturas}   nivel "
            f"{desde[0].nivel:.3f} -> {desde[-1].nivel:.3f}")


ARCHIVO_ACORDES = "medicion_acordes.json"
ARCHIVO_ACORDES_AUDIO = "medicion_acordes.wav"
# La etapa de rasguear con las cuerdas apagadas, como el golpe X de las
# pistas. Sin notas, lo que queda es la resonancia de la caja: con la
# guitarra medida, La2-La#2 sonaba casi tan fuerte como lo tocado en todos
# los acordes, y por eso Am le ganaba a C y a Em.
APAGADO = "X"


def acordes_a_comparar(nombres, canciones):
    """{nombre: midis} con los abiertos de siempre mas los pedidos.

    Es el mismo conjunto contra el que compite un acorde en el juego cuando
    la pista usa esos acordes. Las notas de los pedidos salen de
    canciones.json, igual que en las pistas por compases.
    """
    import pista as formato_compases
    acordes = dict(ACORDES_ABIERTOS)
    for nombre in nombres:
        if nombre == APAGADO:
            continue
        acorde = formato_compases.buscar_acorde(nombre, None, canciones)
        acordes[nombre] = tuple(formato_compases.notas_de(acorde, 0))
    return acordes


def informe_acorde(energias, nombre, acordes):
    """Una columna del modo acordes: veredicto, presencia y por que.

    Si las notas estaban pero no se acepto, dice que acorde le gano.
    """
    midis = acordes[nombre]
    r = reconocer(energias, midis, nombre=nombre, acordes=acordes)
    texto = f"{nombre} {'SI' if r.acertado else 'no'} {r.fraccion:.2f}"
    if r.faltantes:
        texto += " falta " + " ".join(nombre_midi(m) for m in r.faltantes)
    if not r.acertado and r.fraccion >= FRACCION_MINIMA:
        texto += f" gana {r.nombre_oido}"
    return texto


def modo_acordes(captura, analizador, nombres, segundos,
                 ruta=ARCHIVO_ACORDES, ruta_audio=None):
    """Una etapa por acorde: cada golpe queda anotado con lo que se toco.

    Sin saber que acorde sono no se puede decir si el reconocedor acerto, y
    eso es lo que hace falta para corregirlo. Con ruta_audio, el audio de la
    medicion se guarda ahi: con las energias solas no se puede probar otra
    forma de medirlas.
    """
    captura = Grabacion(captura)
    acordes = acordes_a_comparar(nombres, cargar_canciones())
    pedidos = [nombre for nombre in nombres if nombre != APAGADO]
    print(f"Diagnostico de acordes. Una etapa de {segundos:g} s por acorde.")
    print("En cada etapa rasguea SOLO el acorde que se pide: un golpe hacia")
    print("abajo, dejarlo sonar, y otro a los 2 segundos mas o menos.")
    print("No uses el teclado durante la medicion.")
    print("Por cada golpe y cada acorde: si lo aceptaria, que fraccion de sus")
    print("notas sono, cuales faltaron y, si estaban todas, que acorde le gano.")

    medidos = []
    for tocado in nombres:
        print()
        if tocado == APAGADO:
            print("Ahora X: apoya la mano izquierda sobre todas las cuerdas,")
            print("sin pisarlas, para que no suene ninguna nota, y rasguea.")
        else:
            print(f"Ahora {tocado}: pon la mano.")
        recorrer(captura, analizador, ESPERA_S, "     empieza en",
                 lambda _: None)
        captura.vaciar()
        golpes = []
        recorrer(captura, analizador, segundos, f"     rasguea {tocado}, faltan",
                 lambda _: None, golpes.append)
        for ataque in golpes:
            if ataque.energias is None:
                continue
            oido, _ = nombrar(ataque.energias, acordes)
            columnas = " | ".join(informe_acorde(ataque.energias, nombre,
                                                 acordes)
                                  for nombre in pedidos)
            print(f"  ~{oido or '?':<5} {columnas}")
            medidos.append({"tocado": tocado, "nivel": round(ataque.nivel, 5),
                            "energias": [float(e) for e in ataque.energias]})
        # Se guarda en cada etapa para que Ctrl+C no pierda lo medido.
        with open(ruta, "w", encoding="utf-8") as archivo:
            json.dump({"acordes": {n: list(acordes[n]) for n in pedidos},
                       "golpes": medidos}, archivo)

    print()
    print(tabla_de_aceptados(medidos, nombres, pedidos, acordes))
    print(f"Energias guardadas en {ruta}")
    if ruta_audio is not None:
        guardar_wav(ruta_audio, captura.audio(), analizador.sr)
        print(f"Audio guardado en {ruta_audio}; para repetir el analisis sin "
              f"tocar: --acordes {','.join(nombres)} --segundos {segundos:g} "
              f"--repetir {ruta_audio}")
    return len(medidos)


def tabla_de_aceptados(medidos, tocados, pedidos, acordes):
    """Cuantas veces aceptaria el juego cada acorde pedido, segun lo tocado.

    Lo correcto es la diagonal llena y el resto en cero: tocando Em, solo
    tiene que pasar cuando se pide Em, y con las cuerdas apagadas, nunca.
    """
    lineas = ["Lo que aceptaria el juego:",
              f"{'tocado':<8} {'golpes':>6}  "
              + "  ".join(f"{'pide ' + n:>8}" for n in pedidos)]
    for tocado in tocados:
        propios = [m for m in medidos if m["tocado"] == tocado]
        celdas = []
        for pedido in pedidos:
            aceptados = sum(
                reconocer(m["energias"], acordes[pedido], nombre=pedido,
                          acordes=acordes).acertado
                for m in propios)
            celdas.append(f"{aceptados:>8}")
        lineas.append(f"{tocado:<8} {len(propios):>6}  " + "  ".join(celdas))
    return "\n".join(lineas)


# Segundos que se tiran al empezar cada etapa: cubren el movimiento de la
# mano y cualquier resto del tramo anterior.
CALENTAMIENTO_S = 0.5


def recorrer(captura, analizador, segundos, etiqueta, recolectar,
             al_atacar=None):
    """Consume unos segundos de audio llamando a recolectar(marco).

    Con al_atacar, tambien le pasa cada ataque detectado pasado el
    calentamiento.

    El reloj es el audio consumido, no el reloj de pared, asi que la cuenta
    regresiva no se desincroniza si el sistema se traba un instante.
    """
    t_inicio = None
    ultimo_aviso = None
    for bloque in captura.bloques():
        ataques = analizador.procesar(bloque)
        marco = analizador.ultimo_marco
        if marco is None:
            continue
        if t_inicio is None:
            t_inicio = analizador.t_actual
        transcurrido = analizador.t_actual - t_inicio
        restante = segundos - transcurrido
        if restante <= 0:
            break
        if int(restante) + 1 != ultimo_aviso:
            ultimo_aviso = int(restante) + 1
            print(f"\r  {etiqueta} {ultimo_aviso:2d}    ", end="", flush=True)
        if transcurrido >= CALENTAMIENTO_S:
            recolectar(marco)
            if al_atacar is not None:
                for ataque in ataques:
                    al_atacar(ataque)
    print(f"\r  {etiqueta} listo      ")


def medir(captura, analizador, segundos, etiqueta):
    """Recolecta nivel y flujo por ventana durante unos segundos de audio."""
    niveles, flujos = [], []

    def recolectar(marco):
        niveles.append(marco.nivel)
        flujos.append(marco.flujo)

    captura.vaciar()   # el audio de la cuenta regresiva no cuenta
    recorrer(captura, analizador, segundos, etiqueta, recolectar)
    return niveles, flujos


ESPERA_S = 4.0     # cuenta regresiva antes de cada etapa


def modo_calibrar(captura, analizador, segundos):
    print(f"Calibracion del microfono. Dos etapas de {segundos:g} s.")
    print()
    print("No uses el teclado durante la medicion: el microfono integrado")
    print("capta el clic y lo contaria como ruido de sala.")
    print()

    print("1) SILENCIO: apoya la guitarra y no toques nada.")
    recorrer(captura, analizador, ESPERA_S, "     empieza en", lambda _: None)
    nivel_silencio, flujo_silencio = medir(
        captura, analizador, segundos, "     midiendo silencio, faltan")

    print()
    print("2) GUITARRA: toca cuerdas al aire, una tras otra, sin apurarte.")
    recorrer(captura, analizador, ESPERA_S, "     empieza en", lambda _: None)
    nivel_tocando, flujo_tocando = medir(
        captura, analizador, segundos, "     midiendo guitarra, faltan")

    silencio_n, tocando_n = estadisticas(nivel_silencio), estadisticas(nivel_tocando)
    silencio_f, tocando_f = estadisticas(flujo_silencio), estadisticas(flujo_tocando)
    recomendacion = recomendar(silencio_n, tocando_n, silencio_f, tocando_f)

    print()
    print(f"{'':<10} {'nivel mediana':>14} {'nivel p95':>10} {'nivel max':>10}"
          f" {'flujo mediana':>14} {'flujo p99':>10}")
    for etiqueta, n, f in (("silencio", silencio_n, silencio_f),
                           ("guitarra", tocando_n, tocando_f)):
        print(f"{etiqueta:<10} {n.mediana:14.4f} {n.p95:10.4f} {n.maximo:10.4f}"
              f" {f.mediana:14.2f} {f.p99:10.2f}")
    print()
    print(f"Separacion de nivel: {recomendacion.separacion_nivel:6.1f}x"
          "   (cuanto sube el volumen al tocar)")
    print(f"Separacion de flujo: {recomendacion.separacion_flujo:6.1f}x"
          "   (cuanto destacan los ataques)")
    print()
    for aviso in recomendacion.avisos:
        print(f"AVISO: {aviso}")
    if not recomendacion.avisos:
        print("El microfono separa bien la guitarra del ruido de sala.")
    print()
    print("Umbral sugerido para este microfono:")
    print(f"    python3 detector_notas.py --umbral {recomendacion.umbral:.4f}")
    if abs(recomendacion.factor - 6.0) > 1.5:
        print(f"Factor de onset sugerido: {recomendacion.factor:.1f} "
              "(el defecto es 6.0). Pasame este numero y lo ajusto.")
    return None


BPM_RASGUEO = 60
PULSOS_CUENTA = 4      # cuenta regresiva antes de cada etapa
PULSOS_ETAPA = 8
# Factores del umbral del detector de ataques a comparar. El primero es el
# que usa el juego; 6.0 es el que usaba antes de medir con la guitarra real.
FACTORES_A_PROBAR = (FACTOR, 6.0, 4.0, 2.5)
# Cuanto se puede alejar un ataque de su golpe, como fraccion de la
# distancia al golpe vecino: a 60 bpm, 0.4 s en la primera etapa y 0.2 s en
# la segunda.
FRACCION_TOLERANCIA = 0.4
# Dos ataques mas cerca que esto son el mismo golpe contado dos veces.
VENTANA_DOBLE_S = 0.25
ARCHIVO_RASGUEO = "medicion_rasgueo.wav"


def programa_rasgueo(bpm=BPM_RASGUEO):
    """Que se muestra y que golpe se pide, en segundos desde que empieza.

    Dos etapas, cada una con su cuenta regresiva: un golpe abajo por pulso,
    y despues abajo en el pulso y arriba a mitad de pulso.

    Devuelve (avisos, esperados, fin). avisos es [(t, texto, linea_nueva)];
    esperados es [(t, direccion, etapa)], con direccion "abajo" o "arriba".
    """
    pulso = 60.0 / bpm
    etapas = (("1) Solo hacia ABAJO, un golpe por pulso.", ("ABAJO",)),
              ("2) ABAJO en el pulso y arriba a mitad de pulso.",
               ("ABAJO", "arriba")))
    avisos, esperados = [], []
    t = 0.0
    for numero, (titulo, golpes) in enumerate(etapas, start=1):
        avisos.append((t, titulo, True))
        for falta in range(PULSOS_CUENTA, 0, -1):
            avisos.append((t, f"     empieza en {falta}", False))
            t += pulso
        for golpe_numero in range(1, PULSOS_ETAPA + 1):
            for orden, golpe in enumerate(golpes):
                t_golpe = t + orden * pulso / len(golpes)
                avisos.append((t_golpe, f"     {golpe_numero} de {PULSOS_ETAPA}"
                               f"   {golpe}", False))
                esperados.append((t_golpe, golpe.lower(), numero))
            t += pulso
        avisos.append((t, "     listo", False))
    return avisos, esperados, t


@dataclass
class Recuento:
    """Como le fue a un ajuste del detector contra los golpes pedidos."""

    conteo: dict      # direccion -> (detectados, pedidos)
    dobles: int       # de mas pegados a otro ataque: un golpe contado dos veces
    sueltos: int      # de mas lejos de todo golpe: un roce de la mano o ruido
    retraso: float    # cuanto despues del aviso toca la persona, en mediana
    pares: list       # (direccion, t del ataque, t del golpe pedido)


def contar_golpes(tiempos, esperados):
    """Empareja los ataques detectados con los golpes pedidos.

    Quien toca va un poco corrido respecto del aviso, y parejo. Ese retraso
    se estima en la primera etapa, donde los golpes estan a un pulso entero
    y no hay con que confundirlos; despues cada golpe pedido se queda con el
    ataque libre mas cercano, dentro de una fraccion de la distancia a sus
    golpes vecinos.
    """
    tiempos = sorted(tiempos)
    instantes = [t for t, _, _ in esperados]
    primera = [t for t, _, etapa in esperados if etapa == 1]
    medio_pulso = (primera[1] - primera[0]) / 2
    distancias = []
    for t in tiempos:
        cercano = min(primera, key=lambda e: abs(t - e))
        if abs(t - cercano) < medio_pulso:
            distancias.append(t - cercano)
    retraso = float(np.median(distancias)) if distancias else 0.0

    libres = list(tiempos)
    conteo, pares = {}, []
    for indice, (t_pedido, direccion, _) in enumerate(esperados):
        vecinos = instantes[max(0, indice - 1):indice] + instantes[indice + 1:
                                                                   indice + 2]
        tolerancia = FRACCION_TOLERANCIA * min(abs(t_pedido - v)
                                               for v in vecinos)
        detectados, pedidos = conteo.get(direccion, (0, 0))
        objetivo = t_pedido + retraso
        candidatos = [t for t in libres if abs(t - objetivo) <= tolerancia]
        if candidatos:
            elegido = min(candidatos, key=lambda t: abs(t - objetivo))
            libres.remove(elegido)
            pares.append((direccion, elegido, t_pedido))
            detectados += 1
        conteo[direccion] = (detectados, pedidos + 1)

    de_mas = [t for t in libres
              if instantes[0] - medio_pulso <= t - retraso
              <= instantes[-1] + medio_pulso]
    dobles = sum(1 for t in de_mas
                 if any(0 < abs(t - otro) < VENTANA_DOBLE_S for otro in tiempos))
    return Recuento(conteo, dobles, len(de_mas) - dobles, retraso, pares)


def guardar_wav(ruta, muestras, sr):
    datos = (np.clip(muestras, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(sr)
        archivo.writeframes(datos.tobytes())


class Grabacion:
    """Envuelve una captura y guarda todo lo que entrega.

    Se guarda lo consumido y no lo que llego: lo que vaciar() tira entre
    etapas no se analizo, y al repetir tiene que faltar igual para que las
    etapas caigan en el mismo lugar.
    """

    def __init__(self, captura):
        self._captura = captura
        self._bloques = []

    def vaciar(self):
        return self._captura.vaciar()

    def bloques(self):
        for bloque in self._captura.bloques():
            self._bloques.append(bloque)
            yield bloque

    def audio(self):
        if not self._bloques:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self._bloques)


class CapturaArchivo:
    """Entrega un .wav grabado por --rasgueo o --acordes como si fuera el
    microfono.

    Asi un ajuste nuevo del detector se prueba sobre los mismos golpes, sin
    volver a tocar. Como el microfono, cada llamada a bloques() sigue donde
    quedo la anterior: --acordes la llama una vez por etapa.
    """

    def __init__(self, ruta):
        with wave.open(str(ruta), "rb") as archivo:
            if archivo.getnchannels() != 1 or archivo.getsampwidth() != 2:
                raise RuntimeError(f"{ruta}: se espera un .wav mono de 16 bits")
            self.sr = archivo.getframerate()
            datos = archivo.readframes(archivo.getnframes())
        self._x = np.frombuffer(datos, dtype="<i2").astype(np.float32) / 32768
        self._posicion = 0
        self.descartes = 0
        self.avisos = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def vaciar(self):
        return 0

    def bloques(self):
        while self._posicion < len(self._x):
            inicio = self._posicion
            self._posicion += BLOQUE
            yield self._x[inicio:inicio + BLOQUE]


def modo_rasgueo(captura, analizador, bpm=BPM_RASGUEO,
                 factores=FACTORES_A_PROBAR, ruta_audio=None):
    """Golpes guiados, juzgados con varios ajustes del detector a la vez.

    Cada ajuste tiene su propio analizador y todos reciben el mismo audio,
    asi la comparacion no depende de haber tocado igual dos veces. El
    analizador recibido es el del primer factor; los demas copian su puerta
    de ruido. Con ruta_audio, el audio de la medicion se guarda ahi.
    """
    analizadores = [analizador] + [
        Analizador(sr=analizador.sr, umbral_ruido=analizador.umbral_ruido,
                   onset=DetectorOnset(analizador.sr, factor=factor))
        for factor in factores[1:]]
    ataques = [[] for _ in factores]
    grabado = []
    avisos, esperados, fin = programa_rasgueo(bpm)

    print(f"Diagnostico de rasgueo, a {bpm:g} pulsos por minuto.")
    print("Pon la mano en G y sigue los avisos: toca cuando cambia el numero.")
    print("No uses el teclado durante la medicion.")
    captura.vaciar()
    siguiente = 0
    for bloque in captura.bloques():
        grabado.append(bloque)
        for cada, propios in zip(analizadores, ataques):
            propios.extend(cada.procesar(bloque))
        t = analizador.t_actual
        while siguiente < len(avisos) and avisos[siguiente][0] <= t:
            _, texto, linea_nueva = avisos[siguiente]
            if linea_nueva:
                print("\n" + texto)
            else:
                print(f"\r{texto:<40}", end="", flush=True)
            siguiente += 1
        # Un segundo de margen: el ultimo ataque se emite con retraso.
        if t >= fin + 1.0:
            break
    print()
    print()
    descartados = [cada.descartados for cada in analizadores]
    print(tabla_rasgueo(factores, ataques, descartados, esperados,
                        analizador.umbral_ruido))
    if ruta_audio is not None:
        guardar_wav(ruta_audio, np.concatenate(grabado), analizador.sr)
        print(f"Audio guardado en {ruta_audio}; para repetir el analisis sin "
              f"tocar: --rasgueo --repetir {ruta_audio}")
    return len(ataques[0])


def tabla_rasgueo(factores, ataques, descartados, esperados, puerta):
    """Una fila por factor, y como tocaste segun el que mas golpes vio.

    descartados: por factor, ataques que el detector vio pero que no
    alcanzaron a medirse (ni nota ni acorde). Esos no los arregla un
    detector mas sensible. puerta: el umbral de ruido del analizador.
    """
    lineas = ["Golpes detectados con cada ajuste del detector:",
              f"{'factor':>6} {'abajo':>6} {'arriba':>6} {'dobles':>6} "
              f"{'sueltos':>7} {'sin medir':>9}"]
    recuentos = [contar_golpes([a.t for a in propios], esperados)
                 for propios in ataques]
    for indice, (factor, recuento, perdidos) in enumerate(
            zip(factores, recuentos, descartados)):
        celdas = [f"{recuento.conteo[d][0]}/{recuento.conteo[d][1]}"
                  for d in ("abajo", "arriba")]
        actual = "   <- el de hoy" if indice == 0 else ""
        lineas.append(f"{factor:6.1f} {celdas[0]:>6} {celdas[1]:>6} "
                      f"{recuento.dobles:>6} {recuento.sueltos:>7} "
                      f"{perdidos:>9}{actual}")

    # El retraso y los niveles salen del factor que mas golpes emparejo:
    # con el de hoy puede haber tan pocos que no dicen nada.
    mejor = max(range(len(factores)), key=lambda i: len(recuentos[i].pares))
    recuento = recuentos[mejor]
    por_t = {a.t: a for a in ataques[mejor]}
    lineas.append("")
    if recuento.pares:
        corridos = [t - pedido for _, t, pedido in recuento.pares]
        bajo, alto = np.percentile(corridos, [25, 75])
        lineas.append(f"Tus golpes respecto del aviso: {recuento.retraso:+.2f}"
                      f" s en mediana, la mitad entre {bajo:+.2f} y "
                      f"{alto:+.2f} s")
    for direccion in ("abajo", "arriba"):
        niveles = [por_t[t].nivel for d, t, _ in recuento.pares
                   if d == direccion]
        if niveles:
            lineas.append(f"Nivel de los golpes {direccion:<6}: "
                          f"{np.median(niveles):.4f} (mediana)")
    lineas.append(f"Puerta de ruido: {puerta:.4f}")
    return "\n".join(lineas)


def modo_afinador(captura, analizador):
    print("Modo afinador. Toca una cuerda y sostenla. Ctrl+C para salir.")
    print("Referencia:", referencia_cuerdas())
    print()
    for bloque in captura.bloques():
        analizador.procesar(bloque)
        marco = analizador.ultimo_marco
        if marco is None:
            continue
        if marco.nivel < analizador.umbral_ruido:
            texto = f"{'(silencio)':<44}"
        elif marco.f0 <= 0.0 or marco.confianza < analizador.conf_minima:
            texto = f"{'(sin tono claro)':<44}"
        else:
            nota = hz_a_nota(marco.f0)
            etiqueta = f"{nota.nombre} ({nota.nombre_es})"
            texto = (f"{etiqueta:<12} {barra_afinacion(nota.cents)} "
                     f"{nota.cents:+6.1f}c  {marco.f0:7.2f} Hz  "
                     f"conf {marco.confianza:.2f}")
        print(f"\r{texto}  nivel {marco.nivel:.4f}   ", end="", flush=True)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lista", action="store_true",
                    help="listar dispositivos de entrada y salir")
    ap.add_argument("--dispositivo", type=int, default=None,
                    help="indice del dispositivo de entrada")
    ap.add_argument("--afinador", action="store_true",
                    help="modo afinador en vez de modo ataques")
    ap.add_argument("--calibrar", action="store_true",
                    help="medir el ruido de sala y sugerir umbrales")
    ap.add_argument("--rasgueo", action="store_true",
                    help="golpes guiados abajo y arriba, con varios ajustes")
    ap.add_argument("--repetir", default=None, metavar="ARCHIVO",
                    help="analizar un .wav guardado por --rasgueo o "
                         "--acordes en vez del microfono")
    ap.add_argument("--acordes", default=None,
                    help="diagnostico de acordes, por ejemplo Em,Am,B7")
    ap.add_argument("--detalle", action="store_true",
                    help="mostrar flujo, umbral y hueco entre ataques")
    ap.add_argument("--segundos", type=float, default=8.0,
                    help="duracion de cada etapa de la calibracion")
    ap.add_argument("--umbral", type=float, default=None,
                    help="puerta de ruido RMS (sube si detecta en silencio)")
    ap.add_argument("--sr", type=int, default=SR,
                    help=f"frecuencia de muestreo (por defecto {SR})")
    args = ap.parse_args()

    try:
        if args.lista:
            print(dispositivos())
            return
        opciones = {} if args.umbral is None else {"umbral_ruido": args.umbral}
        fuente = (CapturaArchivo(args.repetir) if args.repetir
                  else Captura(sr=args.sr, bloque=BLOQUE,
                               dispositivo=args.dispositivo))
        analizador = Analizador(sr=fuente.sr, **opciones)
        with fuente as captura:
            try:
                if args.calibrar:
                    # Sin puerta de ruido: hay que poder medir el silencio.
                    analizador.umbral_ruido = 0.0
                    total = modo_calibrar(captura, analizador, args.segundos)
                elif args.afinador:
                    total = modo_afinador(captura, analizador)
                elif args.rasgueo:
                    total = modo_rasgueo(
                        captura, analizador,
                        ruta_audio=None if args.repetir else ARCHIVO_RASGUEO)
                elif args.acordes:
                    total = modo_acordes(
                        captura, analizador, args.acordes.split(","),
                        args.segundos,
                        ruta_audio=None if args.repetir
                        else ARCHIVO_ACORDES_AUDIO)
                else:
                    total = modo_ataques(captura, analizador, args.detalle)
            except KeyboardInterrupt:
                total = None
            print()
            resumen(analizador, captura, total)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)


def resumen(analizador, captura, total):
    print()
    print(f"Audio analizado: {analizador.t_actual:.1f} s")
    print(f"Nivel maximo registrado: {analizador.pico_nivel:.4f}")
    if total:
        print(f"Ataques detectados: {total}")
    if analizador.descartados:
        print(f"Ataques sin pitch claro (descartados): {analizador.descartados}")
    if captura.descartes:
        print(f"AVISO: {captura.descartes} bloques descartados, el analisis no "
              "alcanzo el ritmo del audio y los timestamps se corrieron.")
    if captura.avisos:
        print(f"AVISO de PortAudio: {sorted(set(captura.avisos))}")
    if analizador.pico_nivel < 0.01:
        print("Con la 6a cuerda el nivel no paso de ~0.01: el microfono esta "
              "cortando los graves. Acerca la laptop a la boca de la guitarra "
              "o sube la ganancia de entrada.")


if __name__ == "__main__":
    main()
