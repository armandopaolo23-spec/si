"""Pistas escritas por compases (ver FORMATO.md), traidas al modelo del juego.

Ese formato lo entiende pista.py, en la raiz del proyecto, junto con
canciones.json: la pista dice que acorde va en que compas, y las posiciones,
las notas y el rasgueo salen de la base de canciones. Este modulo no lo
reimplementa: usa pista.py tal cual como libreria y convierte su linea de
tiempo en los eventos que entienden el evaluador y el render.

Los dos formatos conviven. El juego distingue cual es cual por el contenido:
una pista por compases tiene "secciones", una de las de antes tiene
"eventos".

Con rasgueo, cada acorde se verifica en su primer golpe hacia abajo: ese
golpe tiene que sonar al acorde pedido. Los demas golpes, y los apagados
(X, Dx), quedan como EventoGolpe y se juzgan solo por el tiempo. Los silencios no son eventos: ahi no hay nada que tocar, y lo que
suene en ellos ya cuenta como de mas.
"""

import pathlib

import pista as formato_compases
from nucleo.pista import (GOLPES_APAGADOS, MIDI_MAXIMO, MIDI_MINIMO, Cejilla,
                          EventoAcorde, EventoGolpe, EventoNota, Forma, Pista,
                          PistaInvalida, leer_json)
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

    golpes = [crudo for crudo in linea["eventos"] if crudo["tipo"] == "golpe"]
    eventos, errores = [], []
    for crudo in linea["eventos"]:
        t = crudo["ms"] / 1000.0
        if crudo["tipo"] == "acorde":
            acorde = formato_compases.buscar_acorde(crudo["acorde"], cancion,
                                                    canciones)
            notas = tuple(crudo["notas_midi"])
            _revisar_rango(notas, f"{crudo['acorde']} en {t:g} s", errores)
            fin = (crudo["ms"] + crudo["ms_duracion"]) / 1000.0
            verifica = _golpe_que_verifica(crudo, golpes)
            golpe = None
            if verifica is not None:
                golpes.remove(verifica)
                t, golpe = verifica["ms"] / 1000.0, verifica["golpe"]
            eventos.append(EventoAcorde(
                t=t, dur=fin - t, nombre=crudo["acorde"], notas=notas,
                forma=forma_de(acorde), golpe=golpe))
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
    eventos.extend(EventoGolpe(t=crudo["ms"] / 1000.0, golpe=crudo["golpe"])
                   for crudo in golpes)
    eventos.sort(key=lambda evento: evento.t)

    titulo = linea["titulo"] or (pathlib.Path(origen).stem if origen
                                 else "Sin titulo")
    return Pista(titulo=titulo, bpm=float(linea["bpm"]),
                 eventos=tuple(eventos), capo=linea["capo"])


def _golpe_que_verifica(acorde, golpes):
    """El golpe en el que se verifica el acorde, o None si no tiene.

    Es el primero hacia abajo de su tramo. Un golpe hacia arriba toca solo
    las cuerdas agudas: en Em son 4 de 6 notas, menos de lo que pide
    nucleo/acordes.py, y con el ejercicio simulado los Em que se verificaban
    en un golpe arriba fallaban aunque se tocaran bien. Si el tramo no tiene
    ningun golpe abajo, vale el primero que suene; sin ninguno (una pista
    sin rasgueo, o un tramo de puros apagados o pausas), el acorde se
    verifica en su comienzo, como siempre.
    """
    desde = acorde["tiempo"]
    hasta = desde + acorde["duracion"]
    # Las mismas tolerancias con que pista.py decide si un golpe cae en un
    # silencio: los tiempos vienen redondeados a 4 decimales.
    suenan = [golpe for golpe in golpes
              if desde - 1e-9 <= golpe["tiempo"] < hasta - 1e-9
              and golpe["golpe"] not in GOLPES_APAGADOS]
    abajo = [golpe for golpe in suenan if golpe["golpe"].startswith("D")]
    return (abajo or suenan or [None])[0]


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
