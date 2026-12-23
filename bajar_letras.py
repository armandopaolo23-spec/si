"""Baja la letra con acordes de cada cancion, y sus tiempos, para el karaoke.

Uso:
    python3 bajar_letras.py            # las que faltan
    python3 bajar_letras.py --todas    # vuelve a bajar todas

Para cada pista de pistas/canciones/ con su `cancion_id`, abre el link
`letra_con_acordes` de canciones.json (Ultimate Guitar) y guarda la letra
con los acordes arriba en pistas/letras/<nombre de la pista>.txt, que es
donde la busca el karaoke (nucleo/letra.py).

Despues busca la misma cancion en lrclib.net, que tiene letras
sincronizadas (en que segundo se canta cada linea), y guarda la que mas se
parece a la letra con acordes en pistas/letras/<nombre de la pista>.lrc.
Con ese archivo cada acorde se toca en su tiempo real (nucleo/sincronia.py).

pistas/letras/ esta en .gitignore: la letra tiene derechos de autor y se
queda en esta compu.

Solo usa la biblioteca estandar. La pagina de acordes trae la cancion
dentro de un JSON en el atributo data-content del elemento "js-store".
"""

import argparse
import glob
import html
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

from nucleo import letra, sincronia
from nucleo.compases import cargar_canciones

# Algunas paginas rechazan pedidos sin un navegador conocido.
NAVEGADOR = "Mozilla/5.0 (X11; Linux x86_64)"
PAUSA_S = 1.5    # entre pagina y pagina, para no cargar el sitio
LRCLIB = "https://lrclib.net/api/search?q="
# Por debajo de esto la letra sincronizada es de otra cancion.
COINCIDENCIA_MINIMA = 0.3


def extraer(pagina):
    """El texto de la cancion (acordes arriba de la letra), o None."""
    encontrado = re.search(r'class="js-store" data-content="([^"]*)"', pagina)
    if not encontrado:
        return None
    datos = json.loads(html.unescape(encontrado.group(1)))
    contenido = (datos.get("store", {}).get("page", {}).get("data", {})
                 .get("tab_view", {}).get("wiki_tab", {}).get("content"))
    if not contenido:
        return None
    # [ch]Am[/ch] marca un acorde y [tab] un bloque; el karaoke lee el
    # texto plano con los acordes en su columna.
    return re.sub(r"\[/?(ch|tab)\]", "", contenido).replace("\r\n", "\n")


def bajar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": NAVEGADOR})
    with urllib.request.urlopen(pedido, timeout=30) as respuesta:
        return respuesta.read().decode("utf-8", errors="replace")


def consulta(datos, canciones):
    """Lo que se busca en lrclib: el nombre y el artista de la cancion."""
    cancion = next((c for c in canciones
                    if c["id"] == datos.get("cancion_id")), None)
    if cancion and cancion.get("busqueda"):
        return cancion["busqueda"]
    return re.sub(r"[(),]", " ", datos.get("titulo", ""))


def elegir(candidatos, hoja):
    """(LRC, coincidencia) de la version que mas se parece a la hoja."""
    mejor = (None, 0.0)
    for candidato in candidatos:
        lrc = candidato.get("syncedLyrics")
        if lrc:
            parecido = sincronia.coincidencia(hoja, lrc)
            if parecido > mejor[1]:
                mejor = (lrc, parecido)
    return mejor


def bajar_hoja(ruta, url):
    """Guarda la letra con acordes. True si la pudo bajar."""
    try:
        texto = extraer(bajar(url))
    except (OSError, ValueError) as error:
        print(f"{ruta}: no se pudo bajar la letra ({error})", file=sys.stderr)
        return False
    if texto is None:
        print(f"{ruta}: la pagina no trae la cancion", file=sys.stderr)
        return False
    letra.ruta_de_letra(ruta).write_text(texto, encoding="utf-8")
    return True


def bajar_lrc(ruta, datos, canciones):
    """Guarda la letra sincronizada. True si encontro una que coincida."""
    hoja = letra.ruta_de_letra(ruta).read_text(encoding="utf-8")
    try:
        candidatos = json.loads(bajar(
            LRCLIB + urllib.parse.quote(consulta(datos, canciones))))
    except (OSError, ValueError) as error:
        print(f"{ruta}: no se pudo buscar en lrclib ({error})",
              file=sys.stderr)
        return False
    lrc, parecido = elegir(candidatos, hoja)
    if parecido < COINCIDENCIA_MINIMA:
        print(f"{ruta}: lrclib no tiene esta letra sincronizada",
              file=sys.stderr)
        return False
    sincronia.ruta_de_lrc(ruta).write_text(lrc, encoding="utf-8")
    return True


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--todas", action="store_true",
                    help="vuelve a bajar tambien las que ya estan")
    args = ap.parse_args()

    canciones = cargar_canciones()
    links = {c["id"]: c.get("letra_con_acordes") for c in canciones}
    letra.CARPETA.mkdir(parents=True, exist_ok=True)
    hojas = sincronizadas = fallidas = 0
    for ruta in sorted(glob.glob("pistas/canciones/*.json")):
        datos = json.loads(pathlib.Path(ruta).read_text(encoding="utf-8"))
        hoja = letra.ruta_de_letra(ruta)
        if not hoja.exists() or args.todas:
            url = links.get(datos.get("cancion_id"))
            if not url:
                continue
            if not bajar_hoja(ruta, url):
                fallidas += 1
                continue
            hojas += 1
            time.sleep(PAUSA_S)
        if not sincronia.ruta_de_lrc(ruta).exists() or args.todas:
            if bajar_lrc(ruta, datos, canciones):
                sincronizadas += 1
            else:
                fallidas += 1
            time.sleep(PAUSA_S)
        _, perdidas = sincronia.cargar(ruta, canciones)
        aviso = f" ({len(perdidas)} lineas sin ubicar)" if perdidas else ""
        print(f"{hoja}{aviso}")
    print(f"Letras con acordes: {hojas}. Sincronizadas: {sincronizadas}. "
          f"Fallidas: {fallidas}.")


if __name__ == "__main__":
    main()
