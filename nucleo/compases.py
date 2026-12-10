"""Pistas escritas por compases (ver FORMATO.md), traidas al modelo del juego.

Ese formato lo entiende pista.py, en la raiz del proyecto, junto con
canciones.json: la pista dice que acorde va en que compas, y las posiciones,
las notas y el rasgueo salen de la base de canciones. Este modulo no lo
reimplementa: usa pista.py tal cual como libreria y convierte su linea de
tiempo en los eventos que entienden el evaluador y el render.

Los dos formatos conviven. El juego distingue cual es cual por el contenido:
una pista por compases tiene "secciones", una de las de antes tiene
"eventos".

Por ahora se usan los acordes y las notas sueltas. Los golpes de rasgueo y
los silencios se ignoran: calificarlos necesita afinar antes el detector
para golpes seguidos, que es la entrega siguiente.
"""

import pathlib

import pista as formato_compases
from nucleo.pista import (MIDI_MAXIMO, MIDI_MINIMO, Cejilla, EventoAcorde,
                          EventoNota, Forma, Pista, PistaInvalida, leer_json)
from nucleo.pista import desde_dict as desde_dict_por_eventos

CUERDAS = range(6, 0, -1)    # de la 6a a la 1a, el orden de Forma


def es_por_compases(datos):
    """True si el JSON es una pista de FORMATO.md y no una de las de antes."""
    return isinstance(datos, dict) and "secciones" in datos


def cargar_canciones():
    """La base de canciones que esta junto a pista.py."""
    return formato_compases.cargar_canciones()


def forma_de(acorde):
    """Forma de un acorde de canciones.json."""
    trastes = acorde["trastes"]
    dedos = acorde.get("dedos") or {}
    cejillas = tuple(
        Cejilla(traste=c["traste"], desde=c["de_cuerda"], hasta=c["a_cuerda"],
                dedo=c.get("dedo"))
        for c in acorde.get("cejilla") or ())
    return Forma(
        trastes=tuple(trastes.get(f"cuerda_{n}") for n in CUERDAS),
        dedos=tuple(dedos.get(f"cuerda_{n}") for n in CUERDAS),
        cejillas=cejillas)


def desde_dict(datos, canciones, origen=None):
    """Construye una Pista a partir de una pista por compases ya parseada."""
    try:
        linea = formato_compases.expandir(datos, canciones)
    except formato_compases.ErrorPista as error:
        raise PistaInvalida([str(error)], origen)
    except KeyError as error:
        raise PistaInvalida([f"falta el campo {error}"], origen)
    except (TypeError, ValueError) as error:
        raise PistaInvalida([f"la pista no sigue FORMATO.md: {error}"], origen)

    # expandir ya comprobo que la cancion existe, pero no la devuelve, y
    # hace falta para buscar las posiciones igual que lo hace pista.py.
    cancion = next((c for c in canciones
                    if c["id"] == datos.get("cancion_id")), None)
    segundos_por_tiempo = 60.0 / linea["bpm"]

    eventos, errores = [], []
    for crudo in linea["eventos"]:
        t = crudo["ms"] / 1000.0
        if crudo["tipo"] == "acorde":
            acorde = formato_compases.buscar_acorde(crudo["acorde"], cancion,
                                                    canciones)
            notas = tuple(crudo["notas_midi"])
            _revisar_rango(notas, f"{crudo['acorde']} en {t:g} s", errores)
            eventos.append(EventoAcorde(
                t=t, dur=crudo["ms_duracion"] / 1000.0, nombre=crudo["acorde"],
                notas=notas, forma=forma_de(acorde)))
        elif crudo["tipo"] == "nota":
            _revisar_rango((crudo["nota_midi"],),
                           f"la nota de {t:g} s", errores)
            eventos.append(EventoNota(
                t=t, dur=crudo["duracion"] * segundos_por_tiempo,
                midi=crudo["nota_midi"], cuerda=crudo["cuerda"],
                traste=crudo["traste"]))
    if not eventos:
        errores.append("la pista no tiene acordes ni notas que tocar")
    if errores:
        raise PistaInvalida(errores, origen)

    titulo = linea["titulo"] or (pathlib.Path(origen).stem if origen
                                 else "Sin titulo")
    return Pista(titulo=titulo, bpm=float(linea["bpm"]),
                 eventos=tuple(eventos), capo=linea["capo"])


def _revisar_rango(notas, donde, errores):
    """Una nota que el detector no puede oir haria la pista imposible."""
    for midi in notas:
        if not MIDI_MINIMO <= midi <= MIDI_MAXIMO:
            errores.append(f"{donde}: el MIDI {midi} queda fuera de lo que el "
                           f"detector puede oir ({MIDI_MINIMO} a {MIDI_MAXIMO})")


def cargar(ruta, canciones=None):
    """Lee una pista de cualquiera de los dos formatos.

    `canciones` se puede pasar ya cargada para no leer canciones.json una
    vez por pista; si falta y la pista la necesita, se lee aca.
    """
    datos = leer_json(ruta)
    if not es_por_compases(datos):
        return desde_dict_por_eventos(datos, origen=str(ruta))
    if canciones is None:
        canciones = cargar_canciones()
    return desde_dict(datos, canciones, origen=str(ruta))
