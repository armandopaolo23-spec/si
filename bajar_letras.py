"""Baja la letra con acordes de cada cancion para el karaoke.

Uso:
    python3 bajar_letras.py            # las que faltan
    python3 bajar_letras.py --todas    # vuelve a bajar todas

Para cada pista de pistas/canciones/ con su `cancion_id`, abre el link
`letra_con_acordes` de canciones.json (Ultimate Guitar) y guarda la letra
con los acordes arriba en pistas/letras/<nombre de la pista>.txt, que es
donde la busca el karaoke (nucleo/letra.py). Esa carpeta esta en
.gitignore: la letra tiene derechos de autor y se queda en esta compu.

Solo usa la biblioteca estandar. La pagina trae la cancion dentro de un
JSON en el atributo data-content del elemento "js-store".
"""

import argparse
import glob
import html
import json
import pathlib
import re
import sys
import time
import urllib.request

from nucleo import letra
from nucleo.compases import cargar, cargar_canciones

# Algunas paginas rechazan pedidos sin un navegador conocido.
NAVEGADOR = "Mozilla/5.0 (X11; Linux x86_64)"
PAUSA_S = 1.5    # entre pagina y pagina, para no cargar el sitio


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


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--todas", action="store_true",
                    help="vuelve a bajar tambien las que ya estan")
    args = ap.parse_args()

    canciones = cargar_canciones()
    links = {c["id"]: c.get("letra_con_acordes") for c in canciones}
    letra.CARPETA.mkdir(parents=True, exist_ok=True)
    bajadas = fallidas = 0
    for ruta in sorted(glob.glob("pistas/canciones/*.json")):
        destino = letra.ruta_de_letra(ruta)
        if destino.exists() and not args.todas:
            continue
        cancion_id = json.loads(pathlib.Path(ruta).read_text(
            encoding="utf-8")).get("cancion_id")
        url = links.get(cancion_id)
        if not url:
            continue
        try:
            texto = extraer(bajar(url))
        except (OSError, ValueError) as error:
            texto = None
            print(f"{ruta}: no se pudo bajar ({error})", file=sys.stderr)
        if texto is None:
            fallidas += 1
            print(f"{ruta}: la pagina no trae la cancion", file=sys.stderr)
            continue
        destino.write_text(texto, encoding="utf-8")
        _, perdidas = letra.agregar(cargar(ruta, canciones), ruta)
        aviso = f" ({len(perdidas)} lineas sin ubicar)" if perdidas else ""
        print(f"{destino}{aviso}")
        bajadas += 1
        time.sleep(PAUSA_S)
    print(f"Bajadas: {bajadas}. Fallidas: {fallidas}.")


if __name__ == "__main__":
    main()
