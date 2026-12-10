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

Las pistas salen de tres lugares: pistas/ejercicios/ (los ejercicios del
juego), pistas/ (las escritas por compases, ver FORMATO.md) y
pistas/generadas/ (las de generar_pista.py).

Controles:
    menu        flechas para elegir, Enter para tocar, M para cambiar de
                modo, Esc para salir
    jugando     Esc para volver al menu
    resultados  Enter para el menu, R para repetir
"""

import argparse
import glob
import sys

from audio.analizador import SR
from nucleo.compases import cargar, cargar_canciones
from nucleo.evaluador import ESPERA_S, Tolerancias
from nucleo.pista import PistaInvalida


def rutas_de_pistas(argumentos):
    if argumentos:
        return argumentos
    # Primero los ejercicios del juego, despues las pistas por compases y al
    # final las que haya hecho generar_pista.py.
    encontradas = (sorted(glob.glob("pistas/ejercicios/*.json"))
                   + sorted(glob.glob("pistas/*.json"))
                   + sorted(glob.glob("pistas/generadas/*.json")))
    if not encontradas:
        raise SystemExit("No hay pistas en pistas/. Indica los archivos a mano.")
    return encontradas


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
                    help="ventana temporal en milisegundos")
    ap.add_argument("--tolerancia-cents", type=float, default=None,
                    help="ventana de afinacion en cents")
    ap.add_argument("--etiquetas", choices=("digitacion", "notas"),
                    default="digitacion",
                    help="que escribir sobre cada nota: la cuerda y el "
                         "traste (por defecto) o el nombre de la nota")
    ap.add_argument("--desfase-ms", type=float, default=0.0,
                    help="cuantos ms te adelantas en las notas sueltas; "
                         "la pantalla de resultados sugiere el valor")
    ap.add_argument("--desfase-acorde-ms", type=float, default=0.0,
                    help="lo mismo para los rasgueos, que se miden aparte "
                         "porque el barrido adelanta la primera cuerda")
    ap.add_argument("--modo", choices=("espera", "ritmo"), default="espera",
                    help="espera (por defecto): la pista se detiene en cada "
                         "acorde o nota hasta que suene bien; ritmo: sigue "
                         "sola y califica el tiempo. En el menu se cambia "
                         "con M")
    ap.add_argument("--espera-ms", type=float, default=ESPERA_S * 1000,
                    help="en el modo espera, cuanto espera cada evento antes "
                         "de saltarlo como fallo (por defecto "
                         f"{ESPERA_S * 1000:.0f}; 0 = sin limite)")
    args = ap.parse_args()

    try:
        canciones = cargar_canciones()
        pistas = [cargar(ruta, canciones)
                  for ruta in rutas_de_pistas(args.rutas)]
    except PistaInvalida as error:
        print(error, file=sys.stderr)
        sys.exit(1)

    por_defecto = Tolerancias()
    tolerancias = Tolerancias(
        temporal_s=(por_defecto.temporal_s if args.tolerancia_ms is None
                    else args.tolerancia_ms / 1000.0),
        cents=(por_defecto.cents if args.tolerancia_cents is None
               else args.tolerancia_cents))

    # Se importa aca y no arriba para que --help funcione sin pygame puesto.
    try:
        from juego.aplicacion import ejecutar
    except ImportError as error:
        avisar_falta_pygame(error)
        sys.exit(1)
    try:
        analizador, sesion = ejecutar(
            pistas, dispositivo=args.dispositivo, sr=args.sr,
            umbral_ruido=args.umbral, tolerancias=tolerancias,
            ventana_vista_s=args.vista,
            desfase_s=args.desfase_ms / 1000.0,
            desfase_acorde_s=args.desfase_acorde_ms / 1000.0,
            etiquetas=args.etiquetas, modo=args.modo,
            espera_s=args.espera_ms / 1000.0)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)

    print(f"Audio analizado: {analizador.t_actual:.1f} s")
    print(f"Nivel maximo registrado: {analizador.pico_nivel:.4f}")
    if analizador.pico_nivel < 0.01:
        print("El nivel no paso de 0.01: el microfono esta cortando los "
              "graves. Corre  python3 detector_notas.py --calibrar")


if __name__ == "__main__":
    main()
