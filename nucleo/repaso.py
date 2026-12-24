"""Que fue lo que mas costo de una pista, y el tramo para repasarlo.

Trabaja sobre los costos que junta la sesion: {indice de evento: costo}. En
el modo ritmo el costo de un evento es 1 si se fallo; en el modo espera son
los segundos que hubo que esperarlo. La cuenta es la misma para los dos.
"""

import math
from dataclasses import replace

from audio.notas import nombre_midi

# Cuanto dura el tramo que se repasa: alcanza para tres o cuatro cambios de
# acorde y es corto para repetirlo varias veces seguidas.
LARGO_TRAMO_S = 15.0


def lo_que_mas_costo(pista, costos, cantidad=3):
    """[(nombre, costo total)] de los acordes o notas mas dificiles."""
    totales = {}
    for indice, costo in costos.items():
        evento = pista.eventos[indice]
        nombre = (evento.nombre if evento.tipo == "acorde"
                  else nombre_midi(evento.midi))
        totales[nombre] = totales.get(nombre, 0) + costo
    return sorted(totales.items(), key=lambda par: -par[1])[:cantidad]


def tramo_dificil(pista, costos, largo_s=LARGO_TRAMO_S):
    """(primero, ultimo) evento del tramo que junta mas costo, o None.

    Entre los tramos que empatan gana el que tiene lo dificil en el medio:
    lo que cuesta suele ser el cambio, asi que hay que practicarlo viniendo
    del acorde anterior. None si no costo nada o si la pista entera entra en
    un tramo: ahi repasar es repetirla.
    """
    if not costos or pista.duracion <= largo_s:
        return None
    mejor, tramo = None, None
    for primero, evento in enumerate(pista.eventos):
        if evento.tipo == "golpe":
            continue
        fin = evento.t + largo_s
        dentro = [i for i in sorted(costos)
                  if i >= primero and pista.eventos[i].t < fin]
        if not dentro:
            continue
        total = math.fsum(costos[i] for i in dentro)
        centro = math.fsum(costos[i] * pista.eventos[i].t
                           for i in dentro) / total
        puntaje = (total, -abs(centro - (evento.t + fin) / 2))
        if mejor is None or puntaje > mejor:
            mejor = puntaje
            tramo = (primero, max(i for i, e in enumerate(pista.eventos)
                                  if e.t < fin))
    return tramo


def recortar(pista, primero, ultimo):
    """La pista con solo esos eventos, y el primero corrido a t = 0."""
    eventos = pista.eventos[primero:ultimo + 1]
    inicio = eventos[0].t
    fin = max(evento.fin for evento in eventos)
    letra = tuple(
        replace(linea, fin=linea.fin - inicio,
                marcas=tuple((t - inicio, columna)
                             for t, columna in linea.marcas))
        for linea in pista.letra if linea.fin > inicio and linea.inicio < fin)
    return replace(pista, letra=letra,
                   eventos=tuple(replace(e, t=e.t - inicio) for e in eventos))
