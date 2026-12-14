"""Modo facil: acordes sin cejilla completa y rasgueo solo hacia abajo.

Es la misma pista, mas amable para empezar:

- Los acordes con cejilla que tienen una version corta conocida se tocan
  en las cuerdas agudas. Bm x24432 pasa a xx4432 y Gm 355333 a xx0333 (un
  dedo pisando las tres primeras en el traste 3). Suenan al mismo acorde
  con otra nota en el bajo, y el detector los juzga con sus propias notas.
- Los golpes hacia arriba se sacan: quedan los de abajo en su lugar, asi
  que el ritmo de la cancion se mantiene con menos golpes.

Solo estan los acordes que usan las pistas. Agregar otro es una linea en
FORMAS_FACILES.
"""

from dataclasses import replace

from nucleo.pista import Cejilla, Forma

# Trastes y dedos de la 6a a la 1a, como en Forma. None = no se toca (en
# trastes) o al aire / bajo la cejilla (en dedos).
FORMAS_FACILES = {
    "Bm": Forma(trastes=(None, None, 4, 4, 3, 2),
                dedos=(None, None, 3, 4, 2, 1)),
    "Gm": Forma(trastes=(None, None, 0, 3, 3, 3),
                dedos=(None,) * 6,
                cejillas=(Cejilla(traste=3, desde=1, hasta=3, dedo=1),)),
}


def _notas(forma, pista):
    return tuple(sorted(al_aire + pista.capo + traste
                        for al_aire, traste in zip(pista.afinacion,
                                                   forma.trastes)
                        if traste is not None))


def _facil(evento, pista):
    if evento.tipo == "acorde" and evento.nombre in FORMAS_FACILES:
        forma = FORMAS_FACILES[evento.nombre]
        return replace(evento, forma=forma, notas=_notas(forma, pista))
    return evento


def facilitar(pista):
    """La pista en modo facil."""
    eventos = tuple(_facil(evento, pista) for evento in pista.eventos
                    if not (evento.tipo == "golpe"
                            and evento.golpe.startswith("U")))
    return replace(pista, eventos=eventos)
