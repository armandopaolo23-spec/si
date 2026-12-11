#!/usr/bin/env python3
"""Diagnostico del motor de audio en vivo, antes de montar el juego encima.

Cuatro modos:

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
                         el juego. Guarda las energias medidas (no el audio)
                         para revisar el reconocedor con el microfono real.

Instalacion (Ubuntu):
    sudo apt install libportaudio2
    pip install numpy sounddevice

Uso:
    python3 detector_notas.py --lista           # ver dispositivos de entrada
    python3 detector_notas.py                   # modo ataques
    python3 detector_notas.py --calibrar        # medir umbrales de tu micro
    python3 detector_notas.py --afinador        # modo afinador
    python3 detector_notas.py --acordes Em,Am,B7   # diagnostico de acordes
    python3 detector_notas.py --dispositivo 3   # forzar un dispositivo
    python3 detector_notas.py --umbral 0.006    # subir la puerta de ruido
    python3 detector_notas.py --sr 48000        # si el micro no acepta 44100
"""

import argparse
import json
import sys

from audio.analizador import Analizador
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
    for bloque in captura.bloques():
        for ataque in analizador.procesar(bloque):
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
            t_anterior = ataque.t
    return total


ARCHIVO_ACORDES = "medicion_acordes.json"


def acordes_a_comparar(nombres, canciones):
    """{nombre: midis} con los abiertos de siempre mas los pedidos.

    Es el mismo conjunto contra el que compite un acorde en el juego cuando
    la pista usa esos acordes. Las notas de los pedidos salen de
    canciones.json, igual que en las pistas por compases.
    """
    import pista as formato_compases
    acordes = dict(ACORDES_ABIERTOS)
    for nombre in nombres:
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
                 ruta=ARCHIVO_ACORDES):
    """Una etapa por acorde: cada golpe queda anotado con lo que se toco.

    Sin saber que acorde sono no se puede decir si el reconocedor acerto, y
    eso es lo que hace falta para corregirlo.
    """
    acordes = acordes_a_comparar(nombres, cargar_canciones())
    print(f"Diagnostico de acordes. Una etapa de {segundos:g} s por acorde.")
    print("En cada etapa rasguea SOLO el acorde que se pide: un golpe hacia")
    print("abajo, dejarlo sonar, y otro a los 2 segundos mas o menos.")
    print("No uses el teclado durante la medicion.")
    print("Por cada golpe y cada acorde: si lo aceptaria, que fraccion de sus")
    print("notas sono, cuales faltaron y, si estaban todas, que acorde le gano.")

    medidos = []
    for tocado in nombres:
        print()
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
                                  for nombre in nombres)
            print(f"  ~{oido or '?':<5} {columnas}")
            medidos.append({"tocado": tocado, "nivel": round(ataque.nivel, 5),
                            "energias": [float(e) for e in ataque.energias]})
        # Se guarda en cada etapa para que Ctrl+C no pierda lo medido.
        with open(ruta, "w", encoding="utf-8") as archivo:
            json.dump({"acordes": {n: list(acordes[n]) for n in nombres},
                       "golpes": medidos}, archivo)

    print()
    print(tabla_de_aceptados(medidos, nombres, acordes))
    print(f"Energias guardadas en {ruta}")
    return len(medidos)


def tabla_de_aceptados(medidos, nombres, acordes):
    """Cuantas veces aceptaria el juego cada acorde pedido, segun lo tocado.

    Lo correcto es la diagonal llena y el resto en cero: tocando Em, solo
    tiene que pasar cuando se pide Em.
    """
    lineas = ["Lo que aceptaria el juego:",
              f"{'tocado':<8} {'golpes':>6}  "
              + "  ".join(f"{'pide ' + n:>8}" for n in nombres)]
    for tocado in nombres:
        propios = [m for m in medidos if m["tocado"] == tocado]
        celdas = []
        for pedido in nombres:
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
        analizador = Analizador(sr=args.sr, **opciones)
        with Captura(sr=args.sr, bloque=BLOQUE,
                     dispositivo=args.dispositivo) as captura:
            try:
                if args.calibrar:
                    # Sin puerta de ruido: hay que poder medir el silencio.
                    analizador.umbral_ruido = 0.0
                    total = modo_calibrar(captura, analizador, args.segundos)
                elif args.afinador:
                    total = modo_afinador(captura, analizador)
                elif args.acordes:
                    total = modo_acordes(captura, analizador,
                                         args.acordes.split(","),
                                         args.segundos)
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
