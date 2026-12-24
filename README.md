# Tutor de guitarra tipo juego ritmico

Aplicacion de escritorio que baja una pista de notas en pantalla, escucha la
guitarra acustica por el microfono de la laptop y solo avanza si la nota suena
correcta.

Este repositorio tambien contiene `NodoAlertaTempranaMultiriesgo/`, un
proyecto distinto y sin relacion con el tutor.

Estado: **fases 1 a 5 terminadas y la 6A** (generador procedural de
escalas y progresiones). Queda la 6B, generar pistas con un modelo de IA,
que necesita sumar una dependencia y una API key.

En curso: pistas escritas por compases (`FORMATO.md`, `pista.py`,
`canciones.json`). La entrega 1 juega el ejercicio Em-Am-B7 acorde por
acorde, en un modo que espera a que suene bien; la entrega 2 suma el
rasgueo, golpe por golpe. La pantalla de calibracion con ajustes (entrega 3)
viene despues.

## Instalacion

Ubuntu 23.04 y posteriores no dejan instalar con pip en el Python del
sistema (PEP 668, "externally-managed-environment"), asi que hace falta un
entorno virtual:

```bash
sudo apt install libportaudio2 python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Cada vez que abras una terminal nueva hay que volver a hacer
`source .venv/bin/activate`, y correr todo con ese entorno activo.

### Cuidado con la version de Python

Comprobar con `python3 -V`. Las fases 1 a 3 solo necesitan numpy y
sounddevice, que andan en cualquier version reciente. **pygame es otra
cosa**: la version 2.6.1 publica wheels hasta CPython 3.13, asi que en
Python 3.14 o mas nuevo `pip install pygame` intenta compilar desde el
codigo fuente, necesita las cabeceras de SDL2 y puede fallar.

Por eso `requirements.txt` pide **pygame-ce** y no pygame: es el mismo
proyecto forkeado por parte de sus mantenedores, publica wheels para CPython
3.14 y es reemplazo directo, `import pygame` no cambia. La suite entera de
pruebas corre igual con uno o con otro, asi que si algun dia se vuelve a
pygame no hay que tocar codigo, solo esa linea.

## Como verificar la fase 1

Las pruebas no usan microfono ni audio grabado: todas las señales se
sintetizan dentro de `tests/sintesis.py`.

```bash
python3 -m pytest tests/ -q          # 886 pruebas, ~45 s
```

Con la guitarra, una linea por cada pulsacion detectada:

```bash
python3 detector_notas.py --lista        # ver dispositivos de entrada
python3 detector_notas.py                # modo ataques
```

Si falla al abrir el dispositivo, el error dice a que frecuencia lo declara
el sistema; en ese caso `python3 detector_notas.py --sr 48000`.

```
   t (s)  nota            Hz    cents   conf    nivel
   1.243  E2 (Mi2)     82.35     -1.3   0.98   0.0412
   1.836  A2 (La2)    110.12     +1.9   0.97   0.0388
```

Al salir con Ctrl+C imprime el nivel maximo registrado. **Si con la 6a cuerda
no pasa de ~0.01, el microfono esta cortando los graves**: acerca la laptop a
la boca de la guitarra, sube la ganancia de entrada, o baja la puerta de ruido
con `--umbral 0.0015`.

Para entender **por que** disparo cada ataque:

```bash
python3 detector_notas.py --detalle
```

Agrega tres columnas: `dt` (hueco desde el ataque anterior), `flujo` y
`umbral`, y el `margen` entre los dos. Una nota que arranca desde el silencio
dispara con varias veces el umbral; con una nota sola, un margen cerca de 1x
es un falso positivo al filo del umbral. Es la unica forma de distinguir "el
detector dispara de mas" de "se toco de mas".

Debajo de cada ataque va la lectura de pitch de cada ventana, desde la que
disparo hasta que el ataque se emite (~190 ms), y el nivel al principio y al
final. Sirve para ver si la nota cambia mientras se mide:

```
   0.508  E4 (Mi4)      329.63     +0.0   1.00   0.0435       -      7.58      1.00     7.6x
          Hz por ventana: 330 330 329 330 330 330 330 330 330 330 330 330 330 330 330 330 330   nivel 0.044 -> 0.029
```

Con rasgueos no vale esa regla: un golpe sobre un acorde que todavia suena
queda cerca del umbral. El acorde que sigue sonando mueve el flujo todo el
tiempo (sus armonicos baten entre si) y el umbral sube con el; el golpe
nuevo, ademas, reparte su energia en los ~90 ms que tarda la mano en cruzar
las cuerdas. Por eso el factor del umbral (`FACTOR` en `audio/onset.py`)
bajo de 6.0 a 3.0. Medido con la guitarra real, 16 golpes abajo y 8 arriba
en G a 60 pulsos por minuto:

| factor | abajo | arriba | ataques de mas |
|---|---|---|---|
| 6.0 (antes) | 7/16 | 0/8 | 1 |
| 3.0 (ahora) | 13/16 | 4/8 | 2 |
| 2.5 | 13/16 | 4/8 | 3 |

Bajarlo tiene un costo con las notas sueltas: el detector tambien ve el
click de una nota que se corta en seco. Ese ataque se descarta porque no
tiene nota, y desde este cambio ya no tapa a la nota que entra justo detras.

Para repetir la medicion golpe a golpe:

```bash
python3 detector_notas.py --umbral 0.004 --rasgueo
```

La terminal marca el pulso: primero 8 golpes hacia abajo, despues 8 de
abajo-arriba. Al final dice cuantos de cada tipo vio el detector con varios
factores a la vez sobre el mismo audio. Con rasgueos sintetizados:

```
factor  abajo arriba dobles sueltos sin medir
   3.0  16/16    3/8      0       0         0   <- el de hoy
   6.0   3/16    0/8      0       0         0
```

`dobles` son ataques de mas pegados a otro (un golpe contado dos veces);
`sueltos`, ataques de mas lejos de todo golpe pedido (un roce de la mano al
volver, o ruido); `sin medir`, ataques que el detector vio pero que se
cortaron antes de poder medir nota o acorde. Los golpes hacia arriba, mas
suaves y de menos cuerdas, son los que todavia se pierden.

El audio de la medicion queda en `medicion_rasgueo.wav` (fuera de git). Un
ajuste nuevo del detector se prueba sobre esos mismos golpes, sin tocar:

```bash
python3 detector_notas.py --umbral 0.004 --rasgueo --repetir medicion_rasgueo.wav
```

Para comprobar que el microfono capta bien cada cuerda y para afinar:

```bash
python3 detector_notas.py --afinador
```

Que conviene probar a mano:

- Las seis cuerdas al aire: deben salir E2, A2, D3, G3, B3, E4.
- Una nota sostenida 3 segundos: **una sola linea**, no una por ventana.
- Repicar la misma cuerda sin dejarla apagar: una linea por golpe.
- Guitarra en silencio con ruido de ambiente: ninguna linea. Si aparecen,
  sube `--umbral`.
- Un golpe en la caja: no debe salir nota; se cuenta como descartado.

## Como verificar la fase 2

```bash
python3 mostrar_pista.py pistas/ejercicios/01_cuerdas_al_aire.json
python3 mostrar_pista.py pistas/ejercicios/*.json   # revisar todas
```

Imprime la linea de tiempo de la pista: instante, pulso, duracion, notas y
digitacion sugerida de cada evento.

Si la pista tiene errores, los informa **todos** de una vez con el numero de
evento, y sale con codigo 1. Las pistas se escriben a mano, asi que se valida:
tipos de cada campo, rango de notas que el detector puede oir, digitaciones
que de verdad produzcan el pitch pedido, orden temporal, y acordes con nombre
y al menos dos notas.

## Como verificar la fase 3

El evaluador es logica pura, asi que se prueba con `pytest`. Para verlo
funcionando, `--simular` toca una pista con detecciones inventadas y muestra
como la calificaria, sin microfono:

```bash
python3 mostrar_pista.py pistas/ejercicios/02_escala_do_mayor.json --simular todos
python3 mostrar_pista.py pistas/ejercicios/01_cuerdas_al_aire.json --simular tarde
python3 mostrar_pista.py pistas/ejercicios/02_escala_do_mayor.json --simular tarde \
    --tolerancia-ms 50          # apretar la ventana y ver que ya no pasa
```

Perfiles: `perfecto`, `tarde` (80 ms tarde de forma sistematica),
`desafinado` (25 cents bajo, como la 4a cuerda real) y `desprolijo`.

La simulacion corre el evaluador como lo hara el juego: bucle de 60 fps y
detecciones que llegan con el retardo real del motor. Eso es lo que prueba
que el retardo no inventa fallos cuando se toca bien.

## Tolerancias del evaluador

| | Defecto | Que significa |
|---|---|---|
| Temporal | +-120 ms | Cuanto antes o despues del `t` esperado vale el golpe. |
| Afinacion | +-35 cents | Cuanta desviacion se perdona. +-50 seria "cualquier cosa que redondee a la nota correcta". |

Ambas configurables en `nucleo/evaluador.py` (`Tolerancias`), desde la CLI
y en la pantalla de ajustes del juego (A en el menu), que tambien separa la
ventana temporal de los acordes (+-250 ms).
35 cents es generoso a proposito: una guitarra acustica con las cuerdas algo
bajas da desviaciones de 15 a 25 cents constantes, y con una ventana mas
estrecha el juego marcaria fallo por la afinacion del instrumento en vez de
por como se toca.

La desviacion se mide en cents contra la frecuencia pedida, no comparando
nombres de nota. Una nota 55 cents alta de E2 se lee como F2 a -45 cents:
comparando nombres parece estar a 45 y pasaria, medida contra lo pedido esta
a 55 y no pasa.

Cuando una deteccion no acierta, el resultado dice por que: `sin_evento` (no
habia nada pedido en ese momento) o `afinacion` (habia un evento ahi mismo y
solo fallo la desviacion, con el numero de evento y por cuantos cents). Son
dos errores que se corrigen de forma distinta, y confundirlos hace parecer
que el juego esta roto.

## Como verificar la fase 4

```bash
python3 tocar.py                    # todas las pistas
python3 tocar.py --umbral 0.004     # el valor que sugiera --calibrar
python3 tocar.py --vista 2.0        # menos segundos en pantalla
python3 tocar.py --desfase-acorde-ms 109   # compensar el barrido del rasgueo
python3 tocar.py --etiquetas notas  # nombres de nota en vez de cuerda/traste
```

La pantalla de resultados informa el desfase de las notas sueltas y el de
los rasgueos por separado, y si alguno es sistematico sugiere el valor que
lo centra; con D queda puesto en los ajustes (ver "ajustes y calibracion"
mas abajo). Por linea de comandos son `--desfase-ms` para las notas y
`--desfase-acorde-ms` para los acordes. Van separados porque se midieron distintos con la guitarra real:
las notas sueltas salian 8-26 ms adelantadas y los rasgueos 109 ms. En un
rasgueo el detector marca la primera cuerda del barrido, y si la intencion es
que el golpe caiga en la caja, esa cuerda suena antes. Un desfase unico
calibrado con acordes dejaria las notas unos 90 ms tarde.

Solo se sugiere cuando hay al menos 5 aciertos de ese tipo y el sesgo pasa de
40 ms: el detector ya tiene unos 20 ms de error propio y una pasada corta suma
jitter, asi que por debajo de eso seria ajustar ruido.

Es una compensacion personal, distinta de `retardo_onset_s` del analizador,
que corrige un sesgo de medicion del detector y se calibra contra señales con
instante conocido. Confundirlas seria falsear los timestamps del detector
para tapar un efecto de como se toca.

Las notas de mas se desglosan por motivo: no sonaron claras (cuerda mal
pisada, traste que zumba), desafinadas, acordes incompletos o fuera de lugar.
Sin el desglose el numero no dice que corregir.

Controles: en el menu, arriba y abajo eligen, izquierda y derecha (o Tab)
cambian de pestana entre Ejercicios y Canciones, Enter toca, M cambia de
modo, F pasa a facil y V baja la velocidad (de a 10 % hasta 50 %, despues
vuelve a 100 %). B busca una pista por titulo en todas las pestanas, sin
que importen tildes ni mayusculas. Jugando, P o espacio pausan y Esc vuelve al menu; en
resultados, Enter va al menu, R repite y T repasa la parte que mas costo.
A la derecha del menu va la ficha de la pista elegida: sus acordes,
cuanto dura y si tiene karaoke.

En el juego las notas bajan por un mastil: cada carril es una cuerda de su
color (mas gruesa la 6a), las lineas que lo cruzan son los pulsos y en la
linea de golpe hay un aro por cuerda. Un acierto deja una onda verde en las
cuerdas que sonaron. Si dos avisos caen en la misma cuerda se muestra solo
el ultimo.

La nota hay que tocarla cuando **llena la caja** de la linea de golpe. La caja
mide lo mismo que una nota a proposito: con solo una linea no se sabia si el
objetivo era el borde de la nota o su centro, y como el highway baja a unos
139 px/s, el borde de abajo llega 94 ms antes que el centro. Eso se medio en
la practica como un adelanto sistematico de 73 ms.

Cada nota que baja dice **que cuerda y que traste** tocar, no el nombre de la
nota: "E2" no dice que hacer con las manos y "6a 0" si. El traste va grande y
la cuerda chica, porque en que carril esta la nota ya indica la cuerda pero el
traste no se deduce de ningun lado. Con `--etiquetas notas` se muestran los
nombres, para cuando ya se conocen.

Para rasguear, el bloque del acorde lleva solo el nombre y **a la derecha
aparece su diagrama**: la grilla con los dedos, las cuerdas al aire marcadas
con `o` y las que no suenan con `x`, como en un cancionero. Un texto como
`x02210` sobre una barra que esta bajando hay que descifrarlo; la grilla se
lee de un golpe. El diagrama muestra el acorde que viene y sigue un rato
despues de tocarlo, para poder comprobar la mano. Una pista de solo punteo
no lo dibuja.

La digitacion no esta escrita a mano: se busca la asignacion de notas a
cuerdas que respete el orden de alturas -la nota mas grave en la cuerda mas
grave de las que suenan- y entre las validas gana la que menos trastes
abarca. Eso da las posiciones de siempre tanto en acordes abiertos
(Em 022000, Am x02210, C x32010, G 320003) como con cejilla (F 133211,
Bm x24432). Si un acorde tiene mas notas distintas que cuerdas no hay
digitacion posible y el diagrama no se dibuja, en vez de inventar una.

Las notas bajan por seis carriles, uno por cuerda, con la 6a a la izquierda
como en una tablatura mirada de frente. Los acordes ocupan los carriles de
sus notas con un color neutro. Un acierto pinta la nota de verde y dice
como fue: PERFECTO, BIEN, PRONTO o TARDE segun el tiempo, en proporcion a la
tolerancia de su tipo (con las de siempre, perfecto es hasta 30 ms en una
nota y 62 en un acorde; bien, hasta el doble), o los cents si sono a tiempo
pero desafinada. Si al acorde le falto una cuerda lo agrega despues, por
ejemplo "TARDE, falta 6a". En el modo espera el tiempo no se califica y dice
BIEN (o solo lo que falto). Un
fallo pinta la nota de roja; una nota de mas avisa si estuvo alta o baja.

El marcador de pulso late con el compas. Es visual y no sonoro a proposito:
un clic por los parlantes lo captaria el microfono y el detector lo contaria
como notas.

El render se prueba sin pantalla con el driver dummy de SDL, asi que
`pytest` recorre las pistas completas dibujando cada cuadro.

```json
{
  "titulo": "Ejercicio 1 - cuerdas al aire",
  "bpm": 60,
  "afinacion": ["E2", "A2", "D3", "G3", "B3", "E4"],
  "eventos": [
    {"t": 0.0, "dur": 1.5, "tipo": "nota", "midi": 40, "cuerda": 6, "traste": 0},
    {"t": 2.0, "dur": 1.8, "tipo": "acorde", "nombre": "Em",
     "notas": [40, 47, 52, 55, 59, 64]}
  ]
}
```

- `t` y `dur` en segundos. `t` es el instante del ataque y es lo que califica
  el evaluador; `dur` es cuanto deberia sonar y sirve para dibujar la nota.
- La `dur` de un evento **puede** pisar el `t` del siguiente: una cuerda sigue
  sonando mientras se toca la que viene. Lo que no se permite es que dos
  eventos compartan el mismo `t`; dos notas simultaneas son un `acorde`.
- `cuerda` (1 = la mas aguda) y `traste` son opcionales y solo sugieren una
  digitacion. La deteccion por frecuencia no distingue en que cuerda se toco,
  asi que el evaluador acepta cualquier digitacion que produzca el pitch. Si
  se incluyen, tienen que ser coherentes con `midi` y con `afinacion`.
- `afinacion` es opcional; por defecto la estandar.
- Rango valido de notas: D2 (MIDI 38) a D6 (MIDI 86), derivado de los limites
  del detector. Una nota fuera de ahi seria imposible de acertar.

## Como verificar la entrega 1 de las pistas por compases

```bash
python3 pista.py --revisar pistas/          # valida con la libreria tal cual
python3 mostrar_pista.py pistas/ejercicio-em-am-b7.json
python3 tocar.py --umbral 0.004             # arranca en modo espera
python3 tocar.py --espera-ms 5000           # cuanto espera cada acorde
python3 tocar.py --espera-ms 0              # espera sin limite
python3 tocar.py --modo ritmo               # la pista no se detiene
python3 detector_notas.py --acordes Em,Am,B7 --segundos 12   # que acepta
python3 detector_notas.py --acordes X,C,G --segundos 12    # X: cuerdas apagadas
python3 detector_notas.py --acordes X,C,G --segundos 12 --repetir medicion_acordes.wav
```

Las pistas nuevas se escriben por compases (`FORMATO.md`) y las carga
`pista.py`, que se usa como libreria sin modificarla. `nucleo/compases.py`
las traduce al mismo modelo de pista que ya usaban el evaluador y el render:
cada acorde pasa a ser un evento con su instante en segundos, sus notas y la
**forma** que trae `canciones.json` (trastes, dedos y cejilla). Las pistas
viejas, por eventos, se movieron a `pistas/ejercicios/` y siguen andando; el
juego distingue el formato por la clave `secciones`.

**Modo espera** (el de defecto): cuando un acorde llega a la linea, la pista
se detiene y no sigue hasta que suena bien. Arriba aparece "Toca Em" y,
si hay limite, cuantos segundos faltan para saltarlo; al vencer cuenta como
fallo. Tocar un poco antes de que llegue vale con la ventana de siempre. Lo
que suena con la pista detenida y no es lo pedido avisa igual ("falta 6a",
"20c BAJO"), pero no cuenta como nota de mas: los resultados lo muestran
aparte, en "Intentos esperando". En este modo no se califica el tiempo, asi que los resultados no muestran
desfases ni sugieren corregirlos. **Modo ritmo**: el comportamiento de la
fase 4. Se cambia con M en el menu o con `--modo`.

El diagrama de la derecha sale de los datos y no de la digitacion calculada:
dedos numerados, cejilla como barra, "capo en el N" si la pista lo tiene, y
abajo el acorde que sigue.

Como se decide si sono el acorde pedido: tienen que sonar al menos el 70 %
de sus notas, y ningun otro acorde (los abiertos de siempre mas los de la
pista) puede explicar lo que sono tanto o mejor. Contra cada uno se miran
solo las notas que los distinguen: de Em contra Am, el si y el sol de Em
contra el la y el do de Am. Es una regla **estricta** a proposito: a veces
hace repetir un acorde bien tocado, pero casi nunca acepta uno equivocado.

Se llego a ella midiendo con la guitarra real (`detector_notas.py --acordes`):
con el microfono de la laptop casi todos los semitonos tienen algo de
energia y la caja resuena en La2-La#2 y Sol#3-La3, asi que la regla anterior
(por croma) aceptaba Em cuando se pedia Am. Con 43 rasgueos reales de Em, Am,
B7, C, G y D, cada uno juzgado contra los seis:

| | correctos aceptados | equivocados aceptados |
|---|---|---|
| regla anterior, por croma | 30 de 43 | 14 de 215 |
| notas que distinguen | 29 de 43 | 1 de 215 |

Con rasgueos sinteticos de los 61 temas de `canciones.json`, cada uno contra
los acordes de su tema, acepta el 94.0 % de los correctos (antes 99.5 %) y
rechaza el 99.81 % de los equivocados (antes 98.3 %). Casi todo lo que rechazaba
de los correctos era un acorde contra otro que lo contiene: G por Gmaj7, E
por E9 o Emaj7. La nota de mas la ponia el propio acorde: el si de un G trae
de tercer armonico el fa sostenido de Gmaj7. Ahora una nota que las pedidas
pueden producir solas no cuenta en contra. En otra medicion, cada acorde de
las 53 canciones contra los de su cancion y con tres microfonos simulados,
los correctos pasaron de 96.1 % a 99.5 %. A cambio los equivocados
aceptados pasaron de 0.25 % a 0.35 %: tocar Gmaj7 donde se pide G ahora
vale. Con los golpes reales de la medicion no se acepta ninguno de mas.

Em sigue siendo el que mas cuesta con ese microfono (1 de 5 golpes
aceptados): E2 no llega nunca y la nota que lo separa de B7 cae en una
resonancia de la caja. Una calibracion que mida el color de la guitarra y
lo descuente (entrega 3) lo mejoraria: con esos mismos golpes subiria a 32
de 43 correctos sin mas equivocados.

Despues se midio mejor y no fue asi. Las resonancias de esa guitarra estan
en 115.5 y 216 Hz, a menos de un semitono de La2 y La3, y en la ventana de
186 ms no se separan de las notas: ignorarlas casi no cambio nada con 76
rasgueos reales, y restarlas se llevaba los La de un Am. Lo que si sirvio
fue medir la energia de cada nota por picos del espectro (ver
`audio/croma.py`): antes una nota fuerte le prestaba energia a la vecina, y
tocando C el juego oia un Am. Con 76 rasgueos reales de C, G, Em y Am:

| | correctos aceptados | equivocados aceptados | C tomado por Am |
|---|---|---|---|
| maximo de cada banda | 45 de 76 | 8 | 7 de 17 |
| por picos | 42 de 76 | 5 | 2 de 17 |

Con los rasgueos sinteticos de `canciones.json` acepta el 96.9 % de los
correctos (antes 94.5 %) y rechaza el 99.85 % de los equivocados.

Con audio simulado, tocando un rasgueo por acorde, el ejercicio daba 21 de
23 en modo ritmo: en los cambios rapidos el detector de ataques no veia el
golpe nuevo con el acorde anterior aun sonando. Con el factor de onset que
salio de la guitarra real (entrega 2) y el rasgueo completo da 23 de 23.

Limitacion conocida con notas sueltas: con esta guitarra y el microfono de la
laptop, la primera cuerda (E4) sale como A2. La traza de `--detalle` muestra
~150 ms de `110 110 110 ...` antes de que aparezca `331`: cada pulsacion
excita el aire de la caja, que resuena a ~110.8 Hz, y E4 mezclado con eso
repite cada 1/110 s. Quitarle a YIN lo que suena por debajo de 200 Hz lo
arreglaba con audio simulado, pero con la guitarra real E2 paso a leerse B3,
A2 como A3 y D3 como D4 (un armonico en vez de la nota), asi que se
descarto. Tampoco sirve filtrar solo los 110 Hz: es la misma frecuencia que
la quinta cuerda al aire.

## Como verificar la entrega 2: el rasgueo

```bash
python3 mostrar_pista.py pistas/ejercicio-em-am-b7.json        # 65 golpes mas
python3 mostrar_pista.py pistas/ejercicio-em-am-b7.json --simular todos
python3 tocar.py --umbral 0.004             # modo espera, M cambia a ritmo
python3 -m pytest tests/test_rasgueo_tocado.py -v
```

Ahora la pista trae el rasgueo de `FORMATO.md` golpe por golpe. En el
ejercicio son 84 golpes: 19 verifican un acorde y los otros 65 se juzgan
solo por el tiempo.

**El acorde se verifica en su primer golpe hacia abajo**, que tiene que
sonar al acorde pedido. Un golpe hacia arriba toca solo las cuerdas
agudas: en Em son 4 de 6 notas, menos del 70 % que pide el reconocedor, y
con el primer golpe a secas los Em de los cambios rapidos (que empiezan con
un golpe arriba despues de la pausa del tiempo 3) fallaban aunque se
tocaran bien. Ese golpe arriba sigue contando, por el tiempo.

**Los demas golpes cuentan por el tiempo y de forma suave**: el resultado
dice "Golpes a tiempo 50 de 65", pero uno perdido no es un fallo, no corta
la racha y no muestra cartel; en pantalla la flecha queda verde o roja
apagada. La ventana de cada golpe llega hasta la mitad del camino al golpe
vecino (a 80 bpm, +-190 ms), asi un golpe tocado no cuenta por dos y
rasguear en una pausa del patron (`-`) o en un compas de silencio cuenta
como "rasgueo de mas". `X` y `Dx` tambien se juzgan solo por el tiempo.

**En pantalla**, a la izquierda del highway baja una columna de flechas
hasta su propia caja: abajo, arriba, mas grandes las acentuadas (`>`) y una
x las apagadas. Las rayitas marcan cada pulso, asi que un pulso sin flecha
es una pausa del patron.

**Modo espera**: con rasgueo se detiene solo en los acordes; los demas
golpes pasan y se califican por el tiempo. Al aceptar el acorde, la pista
sigue desde el instante del golpe y no desde que llego la deteccion (unos
200 ms despues): si no, todos los golpes de detras quedarian adelantados
para quien sigue el ritmo. Por eso, al aceptar, la pista da un saltito.
Mientras espera es natural seguir rasgueando a ritmo; esos golpes son
intentos y no notas de mas (con la guitarra real, cada golpe hacia arriba
sumaba un "acorde incompleto" porque no toca los bajos).

`tests/test_rasgueo_tocado.py` toca el ejercicio entero con audio
sintetizado en los dos modos: 23 de 23, los 23 golpes abajo a tiempo y los
de arriba alrededor de la mitad.

**Pistas de practica de rasgueo.** Cuatro pistas cortas (31 s, 70 bpm) que
suben de a un paso, para practicar el patron antes del ejercicio. Salen en
el menu despues de los ejercicios:

| Pista | Acordes | Patron por compas |
|---|---|---|
| `rasgueo-1-abajo.json` | Em, Am | `D D D D`, uno por pulso |
| `rasgueo-2-abajo-arriba.json` | C, G | `D U D U D U D U` |
| `rasgueo-3-con-pausas.json` | G, D, Em, C | `D - D U - U D U`, el clasico |
| `rasgueo-4-acentos.json` | Am, C, G, Em | `D> U D U D> U D U` |

La misma prueba toca cada una entera en los dos modos con audio
sintetizado: todos los acordes aciertan.

Limitacion conocida: los golpes arriba. Cuatro cuerdas que se vuelven a
pulsar mientras suenan casi no cambian el espectro, y el detector de
ataques ve mas o menos la mitad (20 de 42 en la prueba sintetica; con la
guitarra real, `--rasgueo` midio 4 de 8 con el factor 3.0). Como el golpe
perdido es suave, no traba la pista, pero el numero de "golpes a tiempo"
va a quedar por debajo de lo que de verdad se toco. Afinar el detector para
eso se puede probar contra `medicion_rasgueo.wav` con
`detector_notas.py --repetir`.

## Como verificar los ajustes y la calibracion

```bash
python3 tocar.py                  # A en el menu: ajustes; C: calibracion
cat ajustes.json                  # aparece al cambiar el primer ajuste
python3 -m pytest tests/test_ajustes.py tests/test_escucha.py \
    tests/test_aplicacion.py -v
```

**Ajustes (A en el menu).** Siete valores que antes solo se cambiaban por
linea de comandos: espera por acorde (0 = sin limite), tolerancia de
afinacion, tolerancia de tiempo de notas y de acordes, puerta de ruido del
microfono y los dos desfases. Arriba y abajo eligen, izquierda y derecha
cambian, y abajo se explica cada uno con su valor por defecto. Valen desde
ya: la puerta de ruido le llega al analizador en el mismo cuadro.

Se guardan solos en `ajustes.json`, en la carpeta desde donde se corre el
juego, y no van al repositorio porque dependen del microfono y de quien
toca. El archivo se puede corregir a mano; si tiene algo raro, el juego
avisa en la terminal y usa el valor por defecto para eso. Las opciones de
`tocar.py` (`--umbral`, `--espera-ms`, `--tolerancia-ms`,
`--tolerancia-cents`, `--desfase-ms`, `--desfase-acorde-ms`) van por encima
de lo guardado para esa vez; si despues se cambia algo en la pantalla, se
guarda lo que se ve, opciones incluidas. `--ajustes otro.json` usa otro
archivo.

**Calibracion (C en el menu).** Muestra lo que el microfono escucha:

- el nivel de entrada en vivo con la puerta de ruido marcada en ambar: en
  silencio la barra tiene que quedar a la izquierda de la marca, y al tocar
  pasarla de largo;
- la nota que suena, como un afinador, con su desvio en cents;
- las seis cuerdas al aire con la ultima lectura de cada una: verde si esta
  afinada (5 cents), ambar si alcanza para el juego (la tolerancia de
  afinacion) y rojo si no. Si al tocar la 1a se enciende otra, el detector
  la esta confundiendo;
- el ultimo golpe: la nota, o el acorde al que se parecio el rasgueo y que
  cuerdas no se oyeron ("suenan 5 de 6, falta 6a (E2)").

S mide la sala igual que `detector_notas.py --calibrar`: 3 s de silencio y
5 s tocando cuerdas al aire, con un segundo de preparacion antes de cada
etapa para que no cuente el clic de la tecla. Sugiere una puerta y dice
cuanto se separa la guitarra del ruido; la puerta se cambia recien con
Enter, nunca sola.

Para probarlo con la guitarra: abrir la calibracion, tocar cada cuerda al
aire y ver que se encienda la que corresponde; despues S, medir, y Enter si
la sugerencia tiene sentido. En los ajustes tiene que aparecer la nueva
puerta.

## Como verificar la cancion: "Complice eterno" con karaoke

`pistas/canciones/complice-eterno.json` es la cancion de Glup! con los acordes de
LaCuerda: D, A, Bm, Em, G y Gm, un acorde por compas, a 70 bpm. Bm y Gm
salen de canciones.json con cejilla (x24432 y 355333). El rasgueo es el
clasico de balada, D - D U - U D U en corcheas: no encontre publicado el
de la grabacion (las paginas de acordes no lo dicen), asi que es una
suposicion para corregir de oido.

Modo facil (F en el menu, o Dificultad en los ajustes; se guarda): Bm pasa
a xx4432 y Gm a xx0333, y se sacan los golpes hacia arriba. En la cancion
quedan tres golpes abajo por compas, en el 1, el 2 y el 4. Vale para todas
las pistas, asi que en facil "Rasgueo 2" queda como "Rasgueo 1".

La letra no va en el repositorio porque tiene derechos de autor. Para el
karaoke se pega tal cual se copia de la pagina, con los acordes arriba de
cada linea, en `pistas/letras/complice-eterno.txt` (la carpeta esta en
.gitignore):

```bash
mkdir -p pistas/letras
nano pistas/letras/complice-eterno.txt    # pegar, Ctrl+O, Enter, Ctrl+X
python3 tocar.py --modo espera
```

No hace falta poner tiempos: cada linea se ubica en la pista por la
secuencia de sus acordes, y una linea como "SOLO DE GUITARRA: G - Gm x2"
ocupa los suyos para que el coro no caiga encima del solo. Abajo de la
pantalla va la linea que se canta, celeste hasta donde va, y debajo la que
sigue. Si alguna linea no se pudo ubicar, tocar.py lo dice al arrancar.
Cualquier pista puede tener karaoke: pistas/letras/<nombre de la pista>.txt.

## Practicar: pausa, repaso y marcas

```bash
python3 tocar.py                             # P pausa; T en los resultados
python3 -m pytest tests/test_repaso.py -v
```

**Pausa (P o espacio).** Detiene todo, en los dos modos: tampoco corre el
limite del modo espera, y lo que suene mientras tanto no cuenta. Para
seguir hay una cuenta de 3 s, que da tiempo de volver a la guitarra. En
pausa, R empieza la pista de nuevo.

**Repaso (T en los resultados).** Los resultados dicen que acordes costaron
mas: en el modo ritmo son los fallados, y en el modo espera los que hubo que
esperar medio segundo o mas. T toca solo los 15 s donde mas se juntan, con
lo dificil en el medio para practicarlo viniendo del acorde anterior; R
repite ese tramo y Enter vuelve al menu. No aparece si nada costo o si la
pista entera dura menos que eso.

**Marcas.** La mejor pasada de cada pista queda en `marcas.json` (no va al
repositorio) y se ve en la ficha del menu. Hay una por cada modo, dificultad
y velocidad, porque no son comparables. En el modo ritmo es el porcentaje de
aciertos; en el modo espera todo termina sonando bien, asi que es el tiempo
total que la pista estuvo detenida, y gana el menor. Los repasos no cuentan.

## Las canciones de canciones.json

`pistas/canciones/` tiene 52 canciones mas, armadas con los acordes de su
pagina de Ultimate Guitar (el link `letra_con_acordes` de canciones.json),
leidos con el mismo lector que el karaoke: cada linea de acordes en orden,
un acorde por compas, y las partes sin letra con sus repeticiones. Faltan
las 8 que no tienen link y "Conflicto de amor", cuya pagina ya no existe.
En "Y solo se me ocurre amarte" el F#m7/E va como F#m7, que es el que esta
en canciones.json.

Lo que es aproximado:

- Sin letra sincronizada (ver abajo), un acorde por compas a 70 bpm como
  maximo. La pagina dice en que silaba cambia, no cuanto dura.
- Las que traen rasgueo en canciones.json lo usan (y su compas si es de 3
  o 6); las demas, el clasico D - D U - U D U.

Tocadas con rasgueos simulados perfectos se aceptan los 4008 acordes, tambien
los que se parecen mucho a otro de la misma cancion (G y Gmaj7, E y E9).
En "Lo hice, te deje" los acordes caen en golpes hacia arriba, que no llegan
a los bajos: ahi se piden solo las cuatro notas mas agudas.

Para el karaoke, la letra va con el nombre del archivo de la pista: la de
`pistas/canciones/beso-de-josean-log.json` en
`pistas/letras/beso-de-josean-log.txt`. `bajar_letras.py` las baja todas
de su pagina (solo las que faltan; `--todas` las vuelve a bajar) y avisa
si alguna linea no se pudo ubicar en la pista. Con las 52 de ahora se
ubican las 1592 lineas. Para comparar la pagina con la pista no cuenta el
bajo del acorde: F#m7/E en la pagina es el F#m7 de la pista.

```bash
python3 bajar_letras.py
```

### Letra sincronizada: los acordes en su tiempo real

`bajar_letras.py` tambien busca cada cancion en lrclib.net, que tiene letras
sincronizadas (en que segundo de la grabacion se canta cada linea), y
guarda la version que mas se parece a la letra con acordes en
`pistas/letras/<nombre>.lrc`. Con ese archivo el juego arma la pista de
nuevo al cargarla (nucleo/sincronia.py):

1. Empareja en orden las palabras de la hoja con las de la LRC.
2. Cada acorde cae cuando se canta la palabra que tiene debajo; los que no
   tienen palabra (la entrada, un solo) se reparten entre sus vecinos.
3. Cada cambio se corre al golpe hacia abajo mas cercano del rasgueo, al
   bpm de canciones.json o, si no lo trae, a uno estimado de la letra.

Asi la cancion dura lo que la grabacion y la letra va a su ritmo, palabra
por palabra. Las canciones van al tempo real, muchas mas rapido que los 70
bpm de antes: la **velocidad** (V en el menu, o en los ajustes) las estira
toda por igual, letra incluida. Hoy hay letra sincronizada para 51 de las
53 canciones; Desolado y Kawaii Babydoll no estan en lrclib y quedan como
antes. El bpm estimado no siempre acierta (a veces sale el doble o la
mitad): los cambios de acorde igual caen donde van, pero el rasgueo queda
mas apretado o mas suelto que el de la grabacion. Tocadas perfectas, las
canciones sincronizadas aceptan 3903 de 4008 acordes (97.4 %), con los
mismos acordes casi iguales de arriba.

## Estructura

```
audio/
  notas.py       frecuencia <-> MIDI <-> nombre de nota, cents
  yin.py         deteccion de pitch (YIN sobre numpy)
  onset.py       deteccion de ataques por flujo espectral
  analizador.py  canalizacion pura: bloques de muestras -> ataques con nota
  captura.py     envoltorio de sounddevice (unico modulo que lo importa)
  calibracion.py medida de umbrales contra el microfono real
  croma.py       energia por semitono, la entrada del detector de acordes
nucleo/
  acordes.py     reconocimiento de acordes: presencia y notas que lo distinguen
  generador.py   escalas y progresiones generadas
  pista.py       modelo de pista: carga, validacion y ritmo
  compases.py    carga de las pistas por compases al modelo de pista
  letra.py       karaoke: lee la letra pegada y la ubica en la pista
  sincronia.py   con la letra sincronizada, los acordes en su tiempo real
  facil.py       modo facil: acordes sin cejilla completa, solo golpes abajo
  evaluador.py   decide acierto, fallo o nota de mas
  repaso.py      lo que mas costo de una pista y el tramo para repasarlo
  puntaje.py     puntos de un acierto segun la racha
  simulacion.py  toca una pista con detecciones inventadas, para probar
juego/
  sesion.py      maquina de estados menu / ajustes / calibracion / jugando /
                 resultados (pura)
  ajustes.py     los ajustes de la pantalla y su archivo (pura)
  marcas.py      la mejor marca de cada pista y su archivo (pura)
  escucha.py     lo que muestra la calibracion: nivel, afinador, cuerdas (pura)
  geometria.py   en que carril y a que altura va cada nota (pura)
  render.py      dibujo con pygame
  aplicacion.py  bucle principal: audio, sesion y render
pistas/
  ejercicio-em-am-b7.json      por compases (FORMATO.md)
  rasgueo-*.json               cuatro pistas cortas para practicar el rasgueo
  canciones/                   53 canciones, una por archivo
  letras/                      la letra de cada cancion (no se sube)
  ejercicios/
    01_cuerdas_al_aire.json    seis cuerdas al aire, una cada 2.5 s
    02_escala_do_mayor.json    escala de Do mayor, una nota por segundo
    03_acordes_basicos.json    solo acordes, 7 s entre cambio y cambio
    04_acordes_y_melodia.json  Em Am C G con melodia entre medio
  generadas/                   las que escribe generar_pista.py
tests/
  sintesis.py    generador de pulsaciones de guitarra para las pruebas
detector_notas.py  CLI de diagnostico (ataques, afinador, calibrar,
                   acordes, rasgueo)
mostrar_pista.py   CLI que imprime la linea de tiempo de una pista
tocar.py           el juego
generar_pista.py   CLI que genera escalas y progresiones
bajar_letras.py    baja la letra (con acordes y sincronizada) de las canciones
pista.py           libreria del formato por compases (no se modifica)
canciones.json     base de acordes con su forma (no se modifica)
FORMATO.md         como se escribe una pista por compases
```

`sounddevice` se importa solo en `audio/captura.py` y `pygame` solo en
`juego/render.py` y `juego/aplicacion.py`. Todo lo demas es logica pura que
corre sin tarjeta de sonido ni pantalla, y hay una prueba
(`tests/test_capas.py`) que lo verifica para que no se rompa sin querer.

## Numeros medidos

| | |
|---|---|
| Exactitud de pitch, seis cuerdas al aire | < 0.2 cents |
| Exactitud con el fundamental ausente (E2 sin 82 Hz) | octava correcta, < 1 cent |
| Error de timestamp del ataque | < 20 ms (sesgo ~ -5 ms) |
| Retraso entre el golpe y la emision del evento | ~70 ms |
| CPU | 4.7 % de un nucleo (0.54 ms por ventana de 11.6 ms) |

## Parametros ajustables

En `audio/analizador.py` y `audio/onset.py`, todos como argumentos del
constructor:

| Parametro | Defecto | Que hace |
|---|---|---|
| `umbral_ruido` | 0.003 | Puerta de ruido RMS. Bajar si el micro entrega poco nivel. En el juego se cambia en los ajustes y la calibracion la sugiere. |
| `factor` (onset) | 3.0 | Cuantas veces la mediana reciente del flujo hay que superar. Bajar si pierde pulsaciones suaves, subir si dispara de mas. |
| `refractario_s` | 0.08 | Minimo entre dos ataques. Subir si un golpe cuenta doble. |
| `retardo_onset_s` | 0.014 | Correccion del timestamp. Recalibrar contra un metronomo en la fase 4. |
| `saltos_espera` / `saltos_pitch` | 3 / 3 | Cuanto esperar y cuantas lecturas promediar. Bajar da feedback mas rapido y pitch menos estable. |
