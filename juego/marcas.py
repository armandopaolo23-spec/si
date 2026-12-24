"""Las mejores marcas de cada pista, guardadas en marcas.json.

Una marca vale para una forma de tocar: el modo, la dificultad y la
velocidad. Tocar al 100 % no se compara con tocar al 60 %. En el modo ritmo
es el porcentaje de aciertos, y gana el mas alto; en el modo espera todo
termina sonando bien, asi que son los segundos que la pista estuvo detenida,
y gana el mas bajo.

El archivo es {titulo: {"ritmo normal 100": 87.5}}.
"""

import json

ARCHIVO = "marcas.json"


def clave(modo, facil, velocidad):
    return f"{modo} {'facil' if facil else 'normal'} {velocidad:.0f}"


def leer(ruta=ARCHIVO):
    """(marcas, avisos). Un archivo roto no traba el juego."""
    try:
        with open(ruta, encoding="utf-8") as archivo:
            datos = json.load(archivo)
    except FileNotFoundError:
        return {}, ()
    except (OSError, ValueError) as error:
        return {}, (f"No se pudo leer {ruta}: {error}. Se empieza sin marcas.",)
    if not _validas(datos):
        return {}, (f"{ruta} no tiene la forma esperada. Se empieza sin "
                    "marcas.",)
    return datos, ()


def guardar(marcas, ruta=ARCHIVO):
    with open(ruta, "w", encoding="utf-8") as archivo:
        json.dump(marcas, archivo, indent=2, ensure_ascii=False)
        archivo.write("\n")


def _validas(datos):
    return isinstance(datos, dict) and all(
        isinstance(de_pista, dict)
        and all(isinstance(valor, (int, float)) and not isinstance(valor, bool)
                for valor in de_pista.values())
        for de_pista in datos.values())
