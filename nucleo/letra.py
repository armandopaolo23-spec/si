"""Letra tipo karaoke, sincronizada con los acordes de la pista.

La letra no va en el repositorio porque tiene derechos de autor. Cada quien
la pone en pistas/letras/<nombre de la pista>.txt (esa carpeta esta en
.gitignore), pegada tal cual se copia de una pagina de acordes: una linea
con los acordes y debajo la linea de letra.

          G                 Gm
    Pero a obscuras solitos los dos

No hace falta escribir tiempos. Cada linea se busca en la pista por la
secuencia de sus acordes, en orden: la de arriba cae donde la pista tiene
G y despues Gm. La columna de cada acorde dice en que silaba cambia, y
entre un cambio y el siguiente el resaltado avanza parejo.

Una parte sin letra escrita en una linea, como "SOLO DE GUITARRA: 4/4: G -
Gm - D x2", ocupa esos acordes (con sus repeticiones): si no, la letra que
viene despues caeria encima del solo, que tiene los mismos acordes que el
coro. Lo demas que no es letra se ignora solo: los encabezados de la pagina
o una linea que no tiene acordes arriba.
"""

import pathlib
import re
from dataclasses import dataclass, replace

# Una sola carpeta para la letra de todas las pistas, esten donde esten.
CARPETA = pathlib.Path("pistas/letras")

# Un nombre de acorde: Em, F#m, Bb7, Cmaj7, Asus4, D/F#...
_ACORDE = re.compile(r"[A-G][#b]?(m|maj|min|dim|aug|sus|add|M|\d)*"
                     r"(/[A-G][#b]?)?$")


@dataclass(frozen=True)
class LineaLetra:
    """Una linea de la letra con el instante de cada cambio de acorde.

    `marcas` son pares (t, columna): en el instante t empieza a sonar el
    acorde que en el texto esta sobre esa columna.
    """

    texto: str
    marcas: tuple
    fin: float

    @property
    def inicio(self):
        return self.marcas[0][0]


def ruta_de_letra(ruta_pista, carpeta=CARPETA):
    """Donde se busca la letra de una pista: pistas/letras/<nombre>.txt."""
    return pathlib.Path(carpeta) / (pathlib.Path(ruta_pista).stem + ".txt")


def _acordes_de(linea):
    """[(columna, nombre)] si la linea son solo acordes, o None."""
    acordes = [(m.start(), m.group()) for m in re.finditer(r"\S+", linea)]
    if acordes and all(_ACORDE.match(nombre) for _, nombre in acordes):
        return acordes
    return None


def _instrumental(linea):
    """Los acordes de una parte sin letra ("SOLO: G - D x2"), o None.

    Lo que va antes de los dos puntos es el nombre de la parte; despues
    solo puede haber acordes, guiones, barras, una metrica (4/4) y al final
    las repeticiones (x2).
    """
    tokens = linea.rsplit(":", 1)[-1].split()
    vueltas = 1
    # Una o dos cifras: "Dm x57765" es una digitacion, no 57765 vueltas.
    if tokens and re.fullmatch(r"[xX][1-9]\d?", tokens[-1]):
        vueltas = int(tokens.pop()[1:])
    nombres = [t for t in tokens
               if t not in ("-", "|") and not re.fullmatch(r"\d+/\d+", t)]
    if nombres and all(_ACORDE.match(nombre) for nombre in nombres):
        return [(0, nombre) for nombre in nombres] * vueltas
    return None


def leer(texto):
    """Lista de (acordes, letra) en el orden del texto.

    `acordes` es [(columna, nombre)]. Una linea de acordes sin letra debajo
    (una introduccion) o una parte sin letra ("SOLO: G - D") quedan con
    letra vacia: no se muestran, pero ocupan sus acordes para que la letra
    que sigue no caiga antes de tiempo.
    """
    lineas = texto.expandtabs().splitlines() + [""]
    pares, i = [], 0
    while i < len(lineas) - 1:
        linea, debajo = lineas[i], lineas[i + 1]
        acordes = _acordes_de(linea)
        i += 1
        if acordes is None:
            solo = _instrumental(linea)
            if solo:
                pares.append((solo, ""))
            continue
        if debajo.strip() and _acordes_de(debajo) is None:
            pares.append((acordes, debajo.rstrip()))
            i += 1
        else:
            pares.append((acordes, ""))
    return pares


def _sin_bajo(nombre):
    # La pista puede traer F#m7 donde la pagina dice F#m7/E, si la base de
    # acordes no tiene la inversion: para ubicar la letra son el mismo.
    return nombre.split("/")[0]


def ubicar(pares, pista):
    """[(indice, acordes, letra)]: donde cae cada par de leer() en la pista.

    `indice` es la posicion en la pista (contando solo los acordes) del
    primer acorde del par, o None si su secuencia no aparece. Cada par se
    busca desde donde termino el anterior, asi que una secuencia que se
    repite (verso y verso) cae en su vuelta correcta.
    """
    nombres = [_sin_bajo(e.nombre) for e in pista.eventos
               if e.tipo == "acorde"]
    ubicados, desde = [], 0
    for columnas_y_nombres, texto in pares:
        buscados = [_sin_bajo(nombre) for _, nombre in columnas_y_nombres]
        largo = len(buscados)
        inicio = next((j for j in range(desde, len(nombres) - largo + 1)
                       if nombres[j:j + largo] == buscados), None)
        if inicio is not None:
            desde = inicio + largo
        ubicados.append((inicio, columnas_y_nombres, texto))
    return ubicados


def alinear(pares, pista):
    """(lineas, perdidas): las lineas ubicadas en la pista y las que no."""
    acordes = [e for e in pista.eventos if e.tipo == "acorde"]
    lineas, perdidas = [], []
    for inicio, columnas_y_nombres, texto in ubicar(pares, pista):
        if not texto:
            continue
        if inicio is None:
            perdidas.append(texto)
            continue
        tramo = acordes[inicio:inicio + len(columnas_y_nombres)]
        marcas = tuple((evento.t, min(columna, len(texto)))
                       for evento, (columna, _) in zip(tramo,
                                                       columnas_y_nombres))
        lineas.append(LineaLetra(texto=texto, marcas=marcas,
                                 fin=tramo[-1].fin))
    return tuple(lineas), perdidas


def agregar(pista, ruta_pista, carpeta=CARPETA):
    """(pista con su letra, lineas que no se pudieron ubicar).

    Sin archivo de letra la pista queda igual.
    """
    ruta = ruta_de_letra(ruta_pista, carpeta)
    if not ruta.is_file():
        return pista, []
    lineas, perdidas = alinear(leer(ruta.read_text(encoding="utf-8")), pista)
    return replace(pista, letra=lineas), perdidas


def momento(letra, t):
    """(linea actual, caracteres ya cantados, linea que sigue) en el instante t.

    La actual es la que esta sonando; entre lineas (un solo, la entrada) no
    hay actual y solo se anuncia la que viene. Los caracteres cantados
    avanzan parejo entre una marca y la siguiente, y en el ultimo acorde
    hasta el final del texto.
    """
    actual = next((linea for linea in letra
                   if linea.inicio <= t < linea.fin), None)
    siguiente = next((linea for linea in letra if linea.inicio > t), None)
    if actual is None:
        return None, 0, siguiente
    puntos = list(actual.marcas) + [(actual.fin, len(actual.texto))]
    cantados = 0
    for (t_a, columna_a), (t_b, columna_b) in zip(puntos, puntos[1:]):
        if t_a <= t < t_b:
            cantados = round(columna_a + (columna_b - columna_a)
                             * (t - t_a) / (t_b - t_a))
            break
    return actual, cantados, siguiente
