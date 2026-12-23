#!/usr/bin/env python3
"""Convierte una pista (pistas/*.json) en una línea de tiempo de eventos para el juego.

Uso:
  python3 pista.py pistas/ejercicio-em-am-b7.json          # muestra la línea de tiempo
  python3 pista.py pistas/ejercicio-em-am-b7.json --json   # la imprime en JSON
  python3 pista.py --revisar pistas/                        # revisa todas las pistas

Formato de las pistas: ver FORMATO.md.
"""
import json
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
AL_AIRE = {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64}  # MIDI de cada cuerda al aire (E2 A2 D3 G3 B3 E4)
NOMBRES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
GOLPES = {"D", "U", "D>", "U>", "Dx", "X", "-"}


class ErrorPista(Exception):
    pass


def cargar_canciones(ruta=None):
    ruta = Path(ruta) if ruta else AQUI / "canciones.json"
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)["canciones"]


def nota(midi):
    return NOMBRES[midi % 12] + str(midi // 12 - 1)


def buscar_acorde(nombre, cancion, canciones):
    """Busca la posición del acorde: primero en la canción, si no en cualquier otra."""
    fuentes = ([cancion] if cancion else []) + canciones
    for c in fuentes:
        for a in c.get("acordes", []):
            if a.get("nombre") == nombre and "trastes" in a:
                return a
    raise ErrorPista(f'No encuentro la posición del acorde "{nombre}" en canciones.json')


def notas_de(acorde, capo):
    out = []
    for cuerda in range(6, 0, -1):
        t = acorde["trastes"].get(f"cuerda_{cuerda}")
        if t is not None:
            out.append(AL_AIRE[cuerda] + capo + t)
    return sorted(set(out))


def leer_compas(compas, tiempos, donde):
    """["Em"] llena el compás; ["Em","Am"] lo parte en partes iguales; ["Em:3","Am:1"] da tiempos exactos."""
    if not compas:
        raise ErrorPista(f"{donde}: compás vacío (usa \"-\" para silencio)")
    partes = []
    for tok in compas:
        if ":" in tok:
            n, d = tok.rsplit(":", 1)
            partes.append((n, float(d)))
        else:
            partes.append((tok, None))
    libres = [p for p in partes if p[1] is None]
    usados = sum(p[1] for p in partes if p[1] is not None)
    if libres:
        resto = (tiempos - usados) / len(libres)
        if resto <= 0:
            raise ErrorPista(f"{donde}: los tiempos no alcanzan")
        partes = [(n, d if d is not None else resto) for n, d in partes]
    total = sum(d for _, d in partes)
    if abs(total - tiempos) > 1e-6:
        raise ErrorPista(f"{donde}: suma {total:g} tiempos y el compás tiene {tiempos}")
    return partes


def expandir(pista, canciones):
    cancion = None
    if pista.get("cancion_id") is not None:
        cancion = next((c for c in canciones if c["id"] == pista["cancion_id"]), None)
        if not cancion:
            raise ErrorPista(f'No hay canción con id {pista["cancion_id"]} en canciones.json')
    capo = pista.get("capo", cancion.get("capo", 0) if cancion else 0) or 0
    tiempos = pista.get("compas", 4)
    bpm = pista.get("bpm")
    if not bpm:
        r = (cancion or {}).get("rasgueo") or [{}]
        bpm = r[0].get("bpm")
    if not bpm:
        raise ErrorPista('Falta "bpm" en la pista (y la canción no trae rasgueo con bpm)')
    ms = 60000.0 / bpm
    inicio = pista.get("inicio_ms", 0)

    secciones = {s["nombre"]: s for s in pista["secciones"]}
    orden = pista.get("orden") or [s["nombre"] for s in pista["secciones"]]
    eventos, t, n_compas = [], 0.0, 0
    for nombre in orden:
        if nombre not in secciones:
            raise ErrorPista(f'"orden" usa la sección "{nombre}", que no existe')
        s = secciones[nombre]
        for vuelta in range(s.get("repetir", 1)):
            for i, compas in enumerate(s["compases"]):
                n_compas += 1
                for acorde, dur in leer_compas(compas, tiempos, f'{nombre}, compás {i + 1}'):
                    ev = {"tipo": "acorde", "compas": n_compas, "seccion": nombre, "tiempo": round(t, 4),
                          "duracion": dur, "ms": round(inicio + t * ms), "ms_duracion": round(dur * ms)}
                    if acorde == "-":
                        ev["tipo"] = "silencio"
                    else:
                        a = buscar_acorde(acorde, cancion, canciones)
                        midi = notas_de(a, capo)
                        ev.update({"acorde": acorde, "notas_midi": midi, "notas": [nota(m) for m in midi],
                                   "clases": sorted({NOMBRES[m % 12] for m in midi}, key=NOMBRES.index)})
                    eventos.append(ev)
                    t += dur
    largo = t

    # Rasgueo: el de la pista, o el número N del rasgueo de la canción ("rasgueo": 0)
    r = pista.get("rasgueo")
    if isinstance(r, int):
        lista = (cancion or {}).get("rasgueo") or []
        if r >= len(lista):
            raise ErrorPista(f"La canción no tiene el rasgueo número {r}")
        r = lista[r]
    if isinstance(r, dict):
        golpes, sub = r["golpes"], r.get("subdivision", 8)
        malos = [g for g in golpes if g not in GOLPES]
        if malos:
            raise ErrorPista(f"Golpes desconocidos en el rasgueo: {malos}")
        paso = 4.0 / sub / (1.5 if r.get("tresillo") else 1)
        mudos = [(e["tiempo"], e["tiempo"] + e["duracion"]) for e in eventos if e["tipo"] == "silencio"]
        k, tt = 0, 0.0
        while tt < largo - 1e-9:
            g = golpes[k % len(golpes)]
            if g != "-" and not any(a - 1e-9 <= tt < b - 1e-9 for a, b in mudos):
                eventos.append({"tipo": "golpe", "golpe": g, "tiempo": round(tt, 4), "ms": round(inicio + tt * ms)})
            k += 1
            tt += paso

    # Notas sueltas (para riffs o punteos que escribas tú)
    for i, nt in enumerate(pista.get("notas", [])):
        midi = AL_AIRE[nt["cuerda"]] + capo + nt["traste"]
        eventos.append({"tipo": "nota", "tiempo": nt["t"], "duracion": nt.get("dur", 1), "ms": round(inicio + nt["t"] * ms),
                        "cuerda": nt["cuerda"], "traste": nt["traste"], "nota_midi": midi, "nota": nota(midi)})

    eventos.sort(key=lambda e: (e["tiempo"], e["tipo"] != "acorde"))
    return {"titulo": pista.get("titulo") or (cancion or {}).get("titulo"), "bpm": bpm, "compas": tiempos, "capo": capo,
            "duracion_tiempos": largo, "duracion_ms": round(inicio + largo * ms), "eventos": eventos}


def cargar_pista(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    canciones = cargar_canciones()
    if argv[0] == "--revisar":
        carpeta = Path(argv[1] if len(argv) > 1 else AQUI / "pistas")
        mal = 0
        for p in sorted(x for x in carpeta.glob("*.json") if not x.name.startswith("_")):
            try:
                r = expandir(cargar_pista(p), canciones)
                print(f"OK   {p.name}: {sum(e['tipo'] == 'acorde' for e in r['eventos'])} acordes, {r['duracion_ms'] / 1000:.1f} s")
            except (ErrorPista, KeyError, ValueError) as e:
                mal += 1
                print(f"MAL  {p.name}: {e}")
        return 1 if mal else 0
    r = expandir(cargar_pista(argv[0]), canciones)
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print(f'{r["titulo"]} · {r["bpm"]} bpm · compás de {r["compas"]} · capo {r["capo"]} · {r["duracion_ms"] / 1000:.1f} s')
    for e in r["eventos"]:
        if e["tipo"] == "acorde":
            print(f'{e["ms"] / 1000:7.2f} s  compás {e["compas"]:>3}  {e["acorde"]:<6} {" ".join(e["notas"])}')
        elif e["tipo"] == "silencio":
            print(f'{e["ms"] / 1000:7.2f} s  compás {e["compas"]:>3}  (silencio)')
        elif e["tipo"] == "nota":
            print(f'{e["ms"] / 1000:7.2f} s  nota: cuerda {e["cuerda"]}, traste {e["traste"]} ({e["nota"]})')
    print(f'Golpes de rasgueo: {sum(e["tipo"] == "golpe" for e in r["eventos"])}')
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except ErrorPista as e:
        print("Error en la pista:", e)
        sys.exit(1)
