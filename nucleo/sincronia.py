"""Los acordes de una cancion en su tiempo real, con una letra sincronizada.

Las pistas de pistas/canciones/ ponen un acorde por compas a un bpm
inventado: dicen que acordes van y en que orden, pero no cuanto dura cada
uno, y por eso la letra se desfasaba. Una letra sincronizada (formato LRC,
la que trae bajar_letras.py de lrclib.net) dice en que segundo de la
grabacion empieza cada linea:

    [00:03.11] Te propongo
    [00:04.83] Que hagamos un trato

Con eso y la hoja de acordes (pistas/letras/<nombre>.txt):

1. Las palabras de la hoja se emparejan en orden con las de la LRC. Dentro
   de una linea de la LRC las palabras se reparten parejo hasta la linea
   que sigue.
2. Cada acorde de la hoja cae cuando se canta la palabra que tiene debajo.
3. Los acordes sin palabra (la entrada, un solo) se reparten entre sus
   vecinos en la proporcion que tienen en la pista.
4. Cada acorde se redondea al pulso mas cercano, con el bpm de la cancion
   si canciones.json lo trae o uno estimado de la misma letra, y la pista
   se rearma con pista.py.

El karaoke usa los tiempos de la LRC palabra por palabra, sin redondear.
La LRC tambien tiene derechos de autor: va en pistas/letras/, que esta en
.gitignore.
"""

import difflib
import math
import pathlib
import re
import statistics
import unicodedata
from dataclasses import replace

import pista as formato_compases
from nucleo import compases, letra
from nucleo.pista import leer_json

# "[01:02.50]" al comienzo de una linea; puede haber varias seguidas si la
# misma linea se canta varias veces.
_MARCAS = re.compile(r"((?:\[\d+:\d+(?:[.:]\d+)?\])+)(.*)")
_MARCA = re.compile(r"\[(\d+):(\d+)(?:[.:](\d+))?\]")

# Una linea seguida de una pausa larga no se estira hasta la que sigue:
# cada palabra dura a lo sumo esto.
SEGUNDOS_POR_PALABRA = 0.6
# Palabras seguidas que tienen que coincidir para confiar en el
# emparejamiento: un "que" o un "y" sueltos aparecen en cualquier lado.
BLOQUE_MINIMO = 2
# El bpm estimado se dobla o se parte hasta caer aca.
BPM_MINIMO, BPM_MAXIMO = 60, 140


def ruta_de_lrc(ruta_pista, carpeta=letra.CARPETA):
    """Donde se busca la letra sincronizada: pistas/letras/<nombre>.lrc."""
    return pathlib.Path(carpeta) / (pathlib.Path(ruta_pista).stem + ".lrc")


def leer_lrc(texto):
    """[(t, linea)] ordenadas por tiempo. Una marca sin texto es una pausa."""
    lineas = []
    for renglon in texto.splitlines():
        encontrado = _MARCAS.match(renglon.strip())
        if not encontrado:
            continue    # [ar:...], [length:...] y otros datos
        for marca in _MARCA.finditer(encontrado.group(1)):
            minutos, segundos, fraccion = marca.groups()
            t = int(minutos) * 60 + int(segundos)
            if fraccion:
                t += int(fraccion) / 10 ** len(fraccion)
            lineas.append((t, encontrado.group(2).strip()))
    return sorted(lineas, key=lambda linea: linea[0])


def normal(palabra):
    """La palabra para comparar: sin tildes, signos ni mayusculas."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", palabra)
                         if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", sin_tildes.lower())


def _palabras_lrc(lineas):
    """[(palabra, t, t_fin)] de toda la LRC."""
    palabras = []
    for i, (t, texto) in enumerate(lineas):
        propias = [p for p in map(normal, texto.split()) if p]
        if not propias:
            continue
        hasta = lineas[i + 1][0] if i + 1 < len(lineas) else float("inf")
        largo = min(hasta - t, len(propias) * SEGUNDOS_POR_PALABRA)
        paso = largo / len(propias)
        palabras.extend((p, t + k * paso, t + (k + 1) * paso)
                        for k, p in enumerate(propias))
    return palabras


def _palabras_hoja(texto):
    """[(columna_inicio, columna_fin, palabra)] de una linea de la hoja."""
    return [(m.start(), m.end(), normal(m.group()))
            for m in re.finditer(r"\S+", texto) if normal(m.group())]


def _coincidentes(hoja, lrc):
    """[(i, j)]: la palabra i de la hoja es la j de la LRC."""
    buscador = difflib.SequenceMatcher(None, hoja, [p for p, _, _ in lrc],
                                       autojunk=False)
    return [(a + k, b + k) for a, b, largo in buscador.get_matching_blocks()
            if largo >= BLOQUE_MINIMO for k in range(largo)]


def _emparejar(hoja, lrc):
    """(t, t_fin) de cada palabra de la hoja, o None si no se sabe.

    Las que no coinciden pero quedan entre dos que si, toman un tiempo
    parejo entre esas dos.
    """
    tiempos = [None] * len(hoja)
    for a, b in _coincidentes(hoja, lrc):
        tiempos[a] = lrc[b][1:]
    conocidos = [i for i, t in enumerate(tiempos) if t is not None]
    for i, j in zip(conocidos, conocidos[1:]):
        for k in range(i + 1, j):
            t = tiempos[i][0] + (tiempos[j][0] - tiempos[i][0]) * (k - i) / (j - i)
            tiempos[k] = (t, t)
    for k in range(len(tiempos) - 1):
        # Una palabra interpolada termina donde empieza la siguiente.
        if tiempos[k] is not None and tiempos[k + 1] is not None \
                and tiempos[k][1] <= tiempos[k][0]:
            tiempos[k] = (tiempos[k][0], tiempos[k + 1][0])
    return tiempos


def coincidencia(hoja, lrc):
    """Que parte de las palabras de la hoja aparece en la LRC (de 0 a 1).

    Sirve para elegir entre varias LRC de la misma cancion (versiones en
    vivo, otra cancion con el mismo nombre) y para descartar una que no es.
    """
    palabras = [p for _, texto in letra.leer(hoja)
                for _, _, p in _palabras_hoja(texto)]
    if not palabras:
        return 0.0
    return len(_coincidentes(palabras, _palabras_lrc(leer_lrc(lrc)))) \
        / len(palabras)


def bpm_de(cancion):
    """El bpm del rasgueo de canciones.json, o None si no lo trae."""
    rasgueos = (cancion or {}).get("rasgueo") or [{}]
    return rasgueos[0].get("bpm")


def _estimar_bpm(segundos_por_tiempo):
    """El bpm si la mediana de lo que dura un tiempo de la pista es un pulso.

    Las pistas generadas ponen un acorde por compas, que es lo mas comun en
    una cancion; si la cancion cambia dos veces por compas sale el doble,
    y por eso se lleva a un rango normal.
    """
    bpm = 60.0 / statistics.median(segundos_por_tiempo)
    while bpm >= BPM_MAXIMO:
        bpm /= 2
    while bpm < BPM_MINIMO:
        bpm *= 2
    return round(bpm)


def sincronizar(datos, canciones, pista, hoja, lrc, origen=None):
    """(pista a tiempo real con su karaoke, lineas perdidas), o None.

    `datos` es la pista por compases ya leida y `pista` la misma ya
    convertida; `hoja` y `lrc` los textos de la letra con acordes y de la
    sincronizada. Devuelve None si no hay con que sincronizar: una pista
    con notas sueltas (sus tiempos no se pueden mover con los acordes) o
    una letra que casi no coincide.
    """
    if datos.get("notas"):
        return None
    linea = formato_compases.expandir(datos, canciones)
    # Las piezas de la pista en orden: acordes y silencios, con su lugar y
    # su largo en tiempos. Los acordes de `pista` son las que no son "-".
    piezas = [(e.get("acorde", "-"), e["tiempo"], e["duracion"])
              for e in linea["eventos"] if e["tipo"] in ("acorde", "silencio")]
    de_acorde = [i for i, (nombre, _, _) in enumerate(piezas) if nombre != "-"]

    ubicados = [(inicio, acordes, texto, _palabras_hoja(texto))
                for inicio, acordes, texto
                in letra.ubicar(letra.leer(hoja), pista)]
    hoja_plana = [p for _, _, _, palabras in ubicados for _, _, p in palabras]
    tiempos = iter(_emparejar(hoja_plana, _palabras_lrc(leer_lrc(lrc))))

    anclas = [None] * len(piezas)
    lineas, perdidas = [], []
    for inicio, acordes, texto, palabras in ubicados:
        con_tiempo = [(ci, cf, next(tiempos)) for ci, cf, _ in palabras]
        if inicio is not None:
            for k, (columna, _) in enumerate(acordes):
                debajo = next((t for ci, cf, t in con_tiempo if cf > columna),
                              None)
                if debajo is not None:
                    anclas[de_acorde[inicio + k]] = debajo[0]
        marcas = []
        for ci, _, t in con_tiempo:
            if t is not None and (not marcas or t[0] > marcas[-1][0]):
                marcas.append((t[0], ci))
        if not texto:
            continue
        if inicio is None or not marcas:
            perdidas.append(texto)
            continue
        fin = max(t[1] for _, _, t in con_tiempo if t is not None)
        lineas.append(letra.LineaLetra(texto=texto, marcas=tuple(marcas),
                                       fin=fin))

    tiempos_reales = _rellenar(anclas, piezas)
    if tiempos_reales is None:
        return None
    reales, por_tiempo = tiempos_reales
    paso = statistics.median(por_tiempo)
    cancion = _cancion(datos, canciones)
    bpm = bpm_de(cancion) or _estimar_bpm(por_tiempo)
    pulso = 60.0 / bpm

    # La cancion empieza con el primer acorde en el comienzo del rasgueo, y
    # cada cambio cae en el golpe hacia abajo mas cercano: ahi se verifica
    # el acorde (nucleo/compases.py), asi que no se corre al golpe siguiente.
    abajo, ciclo = _golpes_abajo(datos.get("rasgueo"), cancion)
    origen_real = reales[0]
    lugares = [0.0]
    for t in reales[1:] + [reales[-1] + piezas[-1][2] * paso]:
        lugares.append(_mas_cercano((t - origen_real) / pulso, lugares[-1],
                                    abajo, ciclo))
    largos = [b - a for a, b in zip(lugares, lugares[1:])]
    nombres = [nombre for nombre, _, _ in piezas]

    # La letra que empieza antes del primer acorde (un "Te" de entrada)
    # necesita un silencio delante, de ciclos enteros para no correr el
    # rasgueo.
    primera = min((linea_letra.inicio for linea_letra in lineas),
                  default=origen_real)
    ciclos = max(0, math.ceil((origen_real - primera) / (ciclo * pulso)))
    if ciclos:
        nombres.insert(0, "-")
        largos.insert(0, ciclos * ciclo)
    corrimiento = origen_real - ciclos * ciclo * pulso

    # Toda la cancion en un solo compas largo: asi un acorde de dos compases
    # sigue siendo un acorde y no dos.
    nueva = {clave: datos[clave] for clave in
             ("cancion_id", "titulo", "capo", "rasgueo") if clave in datos}
    nueva.update(bpm=bpm, compas=sum(largos), secciones=[{
        "nombre": "Cancion",
        "compases": [[f"{nombre}:{largo:g}"
                      for nombre, largo in zip(nombres, largos)]]}])
    sincronizada = compases.desde_dict(nueva, canciones, origen)
    lineas = tuple(replace(
        linea_letra,
        marcas=tuple((t - corrimiento, c) for t, c in linea_letra.marcas),
        fin=linea_letra.fin - corrimiento) for linea_letra in lineas)
    return replace(sincronizada, letra=lineas, grupo=pista.grupo), perdidas


def _golpes_abajo(rasgueo, cancion):
    """(donde caen los golpes hacia abajo dentro del ciclo, largo del ciclo).

    En tiempos, igual que los cuenta pista.py. Sin rasgueo, o con uno sin
    golpes hacia abajo, cualquier tiempo sirve.
    """
    if isinstance(rasgueo, int):
        rasgueo = ((cancion or {}).get("rasgueo") or [None] * (rasgueo + 1))[rasgueo]
    if not isinstance(rasgueo, dict):
        return [0.0], 1.0
    golpes = rasgueo["golpes"]
    paso = 4.0 / rasgueo.get("subdivision", 8) / (1.5 if rasgueo.get("tresillo")
                                                  else 1)
    abajo = [k * paso for k, golpe in enumerate(golpes) if golpe.startswith("D")]
    return (abajo or [0.0]), len(golpes) * paso


def _mas_cercano(objetivo, anterior, abajo, ciclo):
    """El golpe abajo mas cercano a `objetivo` que vaya despues de `anterior`."""
    vuelta = math.floor(objetivo / ciclo)
    candidatos = [v * ciclo + lugar for v in (vuelta - 1, vuelta, vuelta + 1)
                  for lugar in abajo]
    despues = [c for c in candidatos if c > anterior + 1e-9]
    if not despues:
        siguiente = math.floor(anterior / ciclo) + 1
        despues = [v * ciclo + lugar for v in (siguiente, siguiente + 1)
                   for lugar in abajo if v * ciclo + lugar > anterior + 1e-9]
    return min(despues, key=lambda c: abs(c - objetivo))


def _cancion(datos, canciones):
    return next((c for c in canciones
                 if c["id"] == datos.get("cancion_id")), None)


def _rellenar(anclas, piezas):
    """(segundo real de cada pieza, segundos por tiempo de la pista), o None.

    Entre dos anclas las piezas se reparten en la proporcion que tienen en
    la pista; antes de la primera y despues de la ultima, al paso tipico.
    Un ancla que va para atras (una palabra mal emparejada) se descarta.
    """
    buenas = []
    for i, t in enumerate(anclas):
        if t is not None and (not buenas or t > buenas[-1][1]):
            buenas.append((i, t))
    if len(buenas) < 2:
        return None
    lugar = [inicio for _, inicio, _ in piezas]
    por_tiempo = [(tb - ta) / (lugar[b] - lugar[a])
                  for (a, ta), (b, tb) in zip(buenas, buenas[1:])]
    paso = statistics.median(por_tiempo)
    reales = [None] * len(piezas)
    for (a, ta), (b, tb) in zip(buenas, buenas[1:]):
        for i in range(a, b):
            reales[i] = ta + (tb - ta) * (lugar[i] - lugar[a]) / (lugar[b] - lugar[a])
    primera, t_primera = buenas[0]
    ultima, t_ultima = buenas[-1]
    for i in range(primera):
        reales[i] = t_primera - (lugar[primera] - lugar[i]) * paso
    for i in range(ultima, len(piezas)):
        reales[i] = t_ultima + (lugar[i] - lugar[ultima]) * paso
    return reales, por_tiempo


def cargar(ruta, canciones, carpeta=letra.CARPETA):
    """(pista con su karaoke, lineas que no se pudieron ubicar).

    Con letra con acordes y letra sincronizada, la pista va a tiempo real;
    con solo la letra con acordes, el karaoke sigue a la pista como esta;
    sin letra, la pista queda igual.
    """
    pista = compases.cargar(ruta, canciones)
    hoja = letra.ruta_de_letra(ruta, carpeta)
    lrc = ruta_de_lrc(ruta, carpeta)
    datos = leer_json(ruta)
    if hoja.is_file() and lrc.is_file() and compases.es_por_compases(datos):
        sincronizada = sincronizar(
            datos, canciones, pista, hoja.read_text(encoding="utf-8"),
            lrc.read_text(encoding="utf-8"), origen=str(ruta))
        if sincronizada is not None:
            return sincronizada
    return letra.agregar(pista, ruta, carpeta)
