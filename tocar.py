#!/usr/bin/env python3
"""Juego: baja la pista en pantalla y escucha la guitarra por el microfono.

Requiere pygame, que no hace falta para las fases anteriores:
    pip install -r requirements.txt

Uso:
    python3 tocar.py                       # todas las pistas
    python3 tocar.py pistas/ejercicio-em-am-b7.json   # solo las indicadas
    python3 tocar.py --modo ritmo          # la pista no espera
    python3 tocar.py --espera-ms 5000      # cuanto espera cada acorde
    python3 tocar.py --dispositivo 3
    python3 tocar.py --umbral 0.004        # el que sugiera --calibrar
    python3 tocar.py --vista 2.0           # segundos de pista en pantalla

Las pistas salen de cuatro lugares: pistas/ejercicios/ (los ejercicios del
juego), pistas/ (las escritas por compases, ver FORMATO.md),
pistas/canciones/ (las canciones de canciones.json) y pistas/generadas/
(las de generar_pista.py). Si hay un archivo
pistas/letras/<nombre de la pista>.txt, la pista se juega con karaoke
(ver nucleo/letra.py), y si ademas esta el .lrc que baja bajar_letras.py,
con cada acorde en su tiempo real (ver nucleo/sincronia.py).

Los ajustes (espera, tolerancias, puerta de ruido, desfases) se cambian en
el juego con A y se guardan en ajustes.json. Una opcion de aca vale por
encima de lo guardado; si despues se cambia algo en la pantalla de
ajustes, se guarda todo lo que se ve ahi, opciones incluidas.

Controles:
    menu         flechas para elegir, Enter para tocar, M para cambiar de
                 modo, B para buscar por titulo, A ajustes,
                 C calibracion, Esc para salir
    ajustes      arriba y abajo eligen, izquierda y derecha cambian,
                 Esc o Enter vuelven al menu
    calibracion  S mide el ruido de la sala, Enter usa la puerta sugerida,
                 Esc vuelve al menu
    jugando      P o espacio para pausar y seguir, Esc para volver al menu;
                 en pausa, R empieza de nuevo
    resultados   Enter para el menu, R para repetir, T para repasar la
                 parte que mas costo
"""

import argparse
import glob
import pathlib
import sys
from dataclasses import replace

from audio.analizador import SR
from juego import marcas as formato_marcas
from juego.ajustes import ARCHIVO, leer
from nucleo import letra, sincronia
from nucleo.compases import cargar_canciones
from nucleo.pista import PistaInvalida


def rutas_de_pistas(argumentos):
    if argumentos:
        return argumentos
    # Primero los ejercicios del juego, despues las pistas por compases, las
    # canciones y al final las que haya hecho generar_pista.py.
    encontradas = (sorted(glob.glob("pistas/ejercicios/*.json"))
                   + sorted(glob.glob("pistas/*.json"))
                   + sorted(glob.glob("pistas/canciones/*.json"))
                   + sorted(glob.glob("pistas/generadas/*.json")))
    if not encontradas:
        raise SystemExit("No hay pistas en pistas/. Indica los archivos a mano.")
    return encontradas


def cargar_con_letra(ruta, canciones):
    """La pista con su karaoke, si hay letra en pistas/letras/, y su grupo."""
    pista, perdidas = sincronia.cargar(ruta, canciones)
    for texto in perdidas:
        print(f"{letra.ruta_de_letra(ruta)}: no encuentro en la pista los "
              f"acordes de \"{texto.strip()}\"", file=sys.stderr)
    if pathlib.Path(ruta).parent.name == "canciones":
        pista = replace(pista, grupo="Canciones")
    return pista


def ajustes_de(argumentos, guardados):
    """Lo guardado, con lo que se haya pedido por linea de comandos encima."""
    opciones = {
        "umbral_ruido": argumentos.umbral,
        "tolerancia_notas_ms": argumentos.tolerancia_ms,
        "tolerancia_cents": argumentos.tolerancia_cents,
        "desfase_notas_ms": argumentos.desfase_ms,
        "desfase_acordes_ms": argumentos.desfase_acorde_ms,
        "espera_s": (None if argumentos.espera_ms is None
                     else argumentos.espera_ms / 1000.0),
    }
    return replace(guardados, **{campo: valor for campo, valor
                                 in opciones.items() if valor is not None})


def avisar_falta_pygame(error):
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    print(f"No se pudo cargar pygame: {error}", file=sys.stderr)
    print(file=sys.stderr)
    print("Con el entorno virtual activo:", file=sys.stderr)
    print("    python3 -m venv .venv", file=sys.stderr)
    print("    source .venv/bin/activate", file=sys.stderr)
    print("    pip install -r requirements.txt", file=sys.stderr)
    print(file=sys.stderr)
    print(f"Estas usando Python {version}. Si pip falla con "
          "'externally-managed-environment' es que falta activar el entorno "
          "virtual: Ubuntu no deja instalar con pip en el Python del sistema.",
          file=sys.stderr)
    if sys.version_info >= (3, 14):
        print(file=sys.stderr)
        print(f"Ojo: pygame 2.6.1 publica wheels hasta CPython 3.13, asi que "
              f"en Python {version} habria que compilarlo. requirements.txt "
              "usa pygame-ce, que si tiene wheel y es reemplazo directo.",
              file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rutas", nargs="*", help="archivos .json de pista")
    ap.add_argument("--dispositivo", type=int, default=None,
                    help="indice del dispositivo de entrada")
    ap.add_argument("--sr", type=int, default=SR,
                    help=f"frecuencia de muestreo (por defecto {SR})")
    ap.add_argument("--umbral", type=float, default=None,
                    help="puerta de ruido RMS; usa el valor de --calibrar")
    ap.add_argument("--vista", type=float, default=None,
                    help="segundos de pista visibles (por defecto 3)")
    ap.add_argument("--tolerancia-ms", type=float, default=None,
                    help="ventana temporal de las notas sueltas, en ms")
    ap.add_argument("--tolerancia-cents", type=float, default=None,
                    help="ventana de afinacion en cents")
    ap.add_argument("--etiquetas", choices=("digitacion", "notas"),
                    default="digitacion",
                    help="que escribir sobre cada nota: la cuerda y el "
                         "traste (por defecto) o el nombre de la nota")
    ap.add_argument("--desfase-ms", type=float, default=None,
                    help="cuantos ms te adelantas en las notas sueltas; "
                         "la pantalla de resultados sugiere el valor")
    ap.add_argument("--desfase-acorde-ms", type=float, default=None,
                    help="lo mismo para los rasgueos, que se miden aparte "
                         "porque el barrido adelanta la primera cuerda")
    ap.add_argument("--modo", choices=("espera", "ritmo"), default="espera",
                    help="espera (por defecto): la pista se detiene en cada "
                         "acorde o nota hasta que suene bien; ritmo: sigue "
                         "sola y califica el tiempo. En el menu se cambia "
                         "con M")
    ap.add_argument("--espera-ms", type=float, default=None,
                    help="en el modo espera, cuanto espera cada evento antes "
                         "de saltarlo como fallo (0 = sin limite)")
    ap.add_argument("--ajustes", default=ARCHIVO,
                    help=f"archivo de ajustes (por defecto {ARCHIVO})")
    args = ap.parse_args()

    try:
        canciones = cargar_canciones()
        pistas = [cargar_con_letra(ruta, canciones)
                  for ruta in rutas_de_pistas(args.rutas)]
    except PistaInvalida as error:
        print(error, file=sys.stderr)
        sys.exit(1)

    guardados, avisos = leer(args.ajustes)
    for aviso in avisos:
        print(aviso, file=sys.stderr)
    ajustes = ajustes_de(args, guardados)
    marcas, avisos = formato_marcas.leer()
    for aviso in avisos:
        print(aviso, file=sys.stderr)

    # Se importa aca y no arriba para que --help funcione sin pygame puesto.
    try:
        from juego.aplicacion import ejecutar
    except ImportError as error:
        avisar_falta_pygame(error)
        sys.exit(1)
    try:
        analizador, sesion = ejecutar(
            pistas, ajustes, ruta_ajustes=args.ajustes,
            dispositivo=args.dispositivo, sr=args.sr,
            ventana_vista_s=args.vista, etiquetas=args.etiquetas,
            modo=args.modo, marcas=marcas)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)

    print(f"Audio analizado: {analizador.t_actual:.1f} s")
    print(f"Nivel maximo registrado: {analizador.pico_nivel:.4f}")
    if analizador.pico_nivel < 0.01:
        print("El nivel no paso de 0.01: el microfono esta cortando los "
              "graves. Mira la calibracion del juego (C en el menu) o corre  "
              "python3 detector_notas.py --calibrar")


if __name__ == "__main__":
    main()
