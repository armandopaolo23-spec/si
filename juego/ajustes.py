"""Ajustes que se cambian desde el juego y se guardan entre una vez y otra.

Son los mismos valores que aceptan las opciones de tocar.py, en las mismas
unidades, para que el archivo se pueda leer y corregir a mano. Se guardan en
ajustes.json, que no va al repositorio: dependen del microfono y de quien
toca.

Es logica pura: el render dibuja FILAS y la aplicacion guarda el archivo.
"""

import json
from dataclasses import asdict, dataclass, fields, replace

from audio.analizador import UMBRAL_RUIDO
from nucleo.evaluador import (ESPERA_S, TOLERANCIA_CENTS,
                              TOLERANCIA_TEMPORAL_ACORDE_S,
                              TOLERANCIA_TEMPORAL_S, Tolerancias)

ARCHIVO = "ajustes.json"


@dataclass(frozen=True)
class Ajustes:
    espera_s: float = ESPERA_S
    tolerancia_cents: float = TOLERANCIA_CENTS
    tolerancia_notas_ms: float = TOLERANCIA_TEMPORAL_S * 1000
    tolerancia_acordes_ms: float = TOLERANCIA_TEMPORAL_ACORDE_S * 1000
    umbral_ruido: float = UMBRAL_RUIDO
    desfase_notas_ms: float = 0.0
    desfase_acordes_ms: float = 0.0
    # 0 normal, 1 facil (nucleo/facil.py). Es un numero como los demas
    # para que el archivo y la pantalla lo traten igual.
    facil: float = 0.0
    # En porcentaje del tempo de la pista (nucleo/pista.a_velocidad).
    velocidad: float = 100.0

    @property
    def tolerancias(self):
        return Tolerancias(temporal_s=self.tolerancia_notas_ms / 1000.0,
                           cents=self.tolerancia_cents,
                           temporal_acorde_s=self.tolerancia_acordes_ms / 1000.0)


@dataclass(frozen=True)
class Fila:
    """Como se muestra y se cambia un ajuste en la pantalla."""

    campo: str
    titulo: str
    ayuda: str
    paso: float
    minimo: float
    maximo: float
    formato: str
    # La puerta de ruido va en proporcion: de 0.001 a 0.002 es tanto salto
    # como de 0.01 a 0.02, y con un paso fijo seria o muy fino arriba o
    # muy grueso abajo.
    multiplicar: bool = False
    texto_cero: str = None

    def texto(self, valor):
        if valor == 0 and self.texto_cero:
            return self.texto_cero
        return self.formato.format(valor)


FILAS = (
    Fila("espera_s", "Espera por acorde",
         "Modo espera: cuanto espera cada acorde o nota antes de darlo por "
         "fallado y seguir. 0 = espera sin limite.",
         paso=1, minimo=0, maximo=60, formato="{:.0f} s",
         texto_cero="sin limite"),
    Fila("tolerancia_cents", "Tolerancia de afinacion",
         "Cuantos cents puede estar corrida una nota suelta y contar igual.",
         paso=5, minimo=10, maximo=100, formato="{:.0f} cents"),
    Fila("tolerancia_notas_ms", "Tolerancia de tiempo, notas",
         "Cuanto antes o despues de la caja vale una nota suelta.",
         paso=10, minimo=40, maximo=400, formato="{:.0f} ms"),
    Fila("tolerancia_acordes_ms", "Tolerancia de tiempo, acordes",
         "Lo mismo para los rasgueos. En un rasgueo seguido se achica sola "
         "para no tomar el golpe vecino.",
         paso=10, minimo=80, maximo=500, formato="{:.0f} ms"),
    Fila("umbral_ruido", "Puerta de ruido del microfono",
         "Por debajo de este nivel se toma como silencio. Subirla si el "
         "ruido de la sala da notas de mas; bajarla si no oye las cuerdas "
         "suaves. En la calibracion (C en el menu) se ve el nivel en vivo.",
         paso=1.25, minimo=0.0005, maximo=0.05, formato="{:.4f}",
         multiplicar=True),
    Fila("desfase_notas_ms", "Desfase de las notas",
         "Modo ritmo: cuantos ms te adelantas en las notas sueltas. La "
         "pantalla de resultados sugiere el valor.",
         paso=5, minimo=-300, maximo=300, formato="{:+.0f} ms"),
    Fila("desfase_acordes_ms", "Desfase de los acordes",
         "Lo mismo para los rasgueos, que se miden aparte.",
         paso=5, minimo=-300, maximo=300, formato="{:+.0f} ms"),
    Fila("facil", "Dificultad",
         "Facil: Bm y Gm sin cejilla completa y solo los golpes hacia abajo. "
         "Tambien se cambia con F en el menu.",
         paso=1, minimo=0, maximo=1, formato="facil", texto_cero="normal"),
    Fila("velocidad", "Velocidad",
         "Que tan rapido va la pista, en porcentaje de su tempo. Las "
         "canciones sincronizadas van al tempo de la grabacion: bajarla "
         "para aprender. Tambien se cambia con V en el menu.",
         paso=5, minimo=40, maximo=100, formato="{:.0f} %"),
)
FILA = {fila.campo: fila for fila in FILAS}
POR_DEFECTO = Ajustes()


def cambiar(ajustes, campo, pasos):
    """Mueve un ajuste tantos pasos como diga `pasos`, sin salir del rango."""
    fila = FILA[campo]
    # Primero se lleva al rango: un valor que vino de una opcion de tocar.py
    # puede estar afuera, y una puerta en 0 no se moveria multiplicando.
    valor = _acotar(fila, getattr(ajustes, campo))
    if fila.multiplicar:
        valor *= fila.paso ** pasos
    else:
        valor += fila.paso * pasos
    # El redondeo saca el ruido de coma flotante: 0.0030000000000000005 no
    # es un valor que alguien quiera ver en el archivo.
    return replace(ajustes, **{campo: round(_acotar(fila, valor), 6)})


def con_valor(ajustes, campo, valor):
    """El ajuste puesto en un valor dado, dentro de su rango."""
    return replace(ajustes, **{campo: round(_acotar(FILA[campo], valor), 6)})


def leer(ruta=ARCHIVO):
    """Ajustes guardados y avisos de lo que no se pudo usar.

    Sin archivo valen los de por defecto. Un archivo roto o un valor raro no
    traban el juego: se avisa y se usa el valor por defecto para eso.
    """
    try:
        with open(ruta, encoding="utf-8") as archivo:
            datos = json.load(archivo)
    except FileNotFoundError:
        return Ajustes(), ()
    except (OSError, ValueError) as error:
        return Ajustes(), (f"No se pudo leer {ruta} ({error}); se usan los "
                           "ajustes por defecto.",)
    if not isinstance(datos, dict):
        return Ajustes(), (f"{ruta} no tiene la forma esperada; se usan los "
                           "ajustes por defecto.",)

    ajustes, avisos = Ajustes(), []
    conocidos = {campo.name for campo in fields(Ajustes)}
    for clave, valor in datos.items():
        if clave not in conocidos:
            avisos.append(f"{ruta}: '{clave}' no es un ajuste, se ignora.")
        elif isinstance(valor, bool) or not isinstance(valor, (int, float)):
            avisos.append(f"{ruta}: '{clave}' tiene que ser un numero, se "
                          "usa el valor por defecto.")
        else:
            ajustes = con_valor(ajustes, clave, valor)
    return ajustes, tuple(avisos)


def guardar(ajustes, ruta=ARCHIVO):
    with open(ruta, "w", encoding="utf-8") as archivo:
        json.dump(asdict(ajustes), archivo, indent=2)
        archivo.write("\n")


def _acotar(fila, valor):
    return min(max(valor, fila.minimo), fila.maximo)
