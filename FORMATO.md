# Formato de las pistas

Cada canción que armes va en su propio archivo dentro de `pistas/`, por ejemplo `pistas/23-beso.json`.
La pista dice **qué acorde va en qué compás**. Las posiciones, las notas y el rasgueo salen de `canciones.json`.

`pista.py` lee la pista y la convierte en una línea de tiempo (en tiempos y en milisegundos) que tu juego puede seguir.

## Campos

| Campo | Qué es | Obligatorio |
|---|---|---|
| `cancion_id` | El `id` de la canción en `canciones.json`. Quítalo si es un ejercicio tuyo. | No |
| `titulo` | Si no lo pones, usa el de la canción. | No |
| `bpm` | Tiempos por minuto. Si no lo pones, usa el del rasgueo de la canción (solo 18 lo traen). | Casi siempre |
| `compas` | Tiempos por compás. 4 casi siempre; 3 para valses; 6 para algunos boleros y huaynos. | No (4) |
| `capo` | Si no lo pones, usa el capo de la canción. | No |
| `inicio_ms` | Cuánto espera antes del primer tiempo, por si tocas encima de un audio. | No (0) |
| `secciones` | Lista de partes: `nombre`, `compases` y `repetir` (opcional). | Sí |
| `orden` | En qué orden suenan las secciones. Si no lo pones, van en el orden en que las escribiste. | No |
| `rasgueo` | `0` usa el primer rasgueo de la canción, `1` el segundo… o escribe uno propio (ver abajo). | No |
| `notas` | Notas sueltas para riffs o punteos (ver abajo). | No |

## Cómo escribir un compás

- `["Em"]`: Em todo el compás.
- `["Em", "Am"]`: parte el compás en partes iguales (2 tiempos cada uno si el compás es de 4).
- `["Em:3", "B7:1"]`: tiempos exactos (3 de Em y 1 de B7).
- `["-"]`: silencio (ahí no se generan golpes de rasgueo).

El nombre del acorde tiene que ser igual al de `canciones.json` (`"C#m"`, no `"Do# menor"`).
Si la canción no trae ese acorde, `pista.py` busca su posición en las otras canciones.

## Rasgueo propio

```json
"rasgueo": {"subdivision": 8, "golpes": ["D", "-", "D", "U", "-", "U", "D", "U"]}
```

`D` abajo, `U` arriba, `D>`/`U>` más fuerte, `Dx` abajo apagado, `X` golpe apagado, `-` no toques.
Con `subdivision` 8 hay 2 golpes por tiempo; con 16, 4. Agrega `"tresillo": true` para 3 o 6 por tiempo.

## Notas sueltas

```json
"notas": [{"t": 56, "dur": 1, "cuerda": 6, "traste": 0}]
```

`t` es el tiempo donde empieza (contando desde 0), `cuerda` va de 6 (Mi grave) a 1 (Mi agudo) y `traste` se cuenta desde el capo.

## Comandos

```bash
python3 pista.py pistas/ejercicio-em-am-b7.json          # ver la línea de tiempo
python3 pista.py pistas/ejercicio-em-am-b7.json --json   # la línea de tiempo en JSON, para tu app
python3 pista.py --revisar pistas/                        # revisar todas las pistas
```

Desde tu app:

```python
from pista import cargar_canciones, cargar_pista, expandir
linea = expandir(cargar_pista("pistas/ejercicio-em-am-b7.json"), cargar_canciones())
for ev in linea["eventos"]:
    ...  # ev["tipo"] es "acorde", "silencio", "golpe" o "nota"; ev["ms"] es cuándo pasa
```

Cada evento de acorde trae `notas_midi` y `clases`: es lo que tu detector tiene que escuchar en ese momento.

## Cómo armar una pista de una canción

1. Copia `pistas/_plantilla.json` con el nombre de la canción y pon su `cancion_id`.
2. Abre "Letra con acordes" (el link `letra_con_acordes` de la canción) y el tutorial de YouTube.
3. Con el metrónomo o la canción, mira cuántos tiempos dura cada acorde y escríbelo compás por compás.
4. Mide el `bpm`: cuenta los tiempos en 15 segundos y multiplícalos por 4.
5. Corre `python3 pista.py --revisar pistas/` hasta que diga OK.

Los archivos que empiezan con `_` no se revisan: `_plantilla.json` es solo para copiar.
