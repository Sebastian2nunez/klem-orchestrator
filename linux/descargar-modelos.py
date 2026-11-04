#!/usr/bin/env python3
"""Baja los modelos de modelos-descarga.json (Hugging Face) a la carpeta IA, de a uno, reanudando si se corta.

Uso (normalmente a traves de linux/descargar-modelos.sh):
  descargar-modelos.py                 baja todo lo que falte
  descargar-modelos.py llm imagen      solo esos grupos (llm, imagen, 3d, escalador)
  descargar-modelos.py --estado        que hay y que falta, sin bajar nada
  descargar-modelos.py --probar        comprueba que cada enlace responda (sin bajar)
  descargar-modelos.py --fijar         anota el commit y SHA256 actuales de cada modelo cuyo tamano siga igual
  descargar-modelos.py --datos DIR     carpeta IA (por defecto: <disco D>/IA segun KLEM_DISCOS, o ~/ia)
Si un repo pide aceptar la licencia: exporta HF_TOKEN=hf_... (o aceptala en huggingface.co).
"""
import argparse, hashlib, json, os, shutil, sys, time, urllib.error, urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MANIFIESTO = RAIZ / "modelos-descarga.json"


def carpeta_ia():
    """Igual que los scripts de instalacion: <disco D>/IA si esta montado, si no ~/ia."""
    entorno = Path.home() / ".config/klem/entorno"
    discos = os.environ.get("KLEM_DISCOS", "")
    if not discos and entorno.exists():
        for linea in entorno.read_text().splitlines():
            if linea.startswith("KLEM_DISCOS="):
                discos = linea.split("=", 1)[1].strip()
    d = "/mnt/d"
    for par in discos.replace(";", "\n").splitlines():
        if par.strip().lower().startswith("d="):
            d = par.split("=", 1)[1].strip()
    return Path(d) / "IA" if Path(d).is_dir() else Path.home() / "ia"


def gb(n):
    return f"{n / 1e9:.1f} GB"


def pedir(url, token, rango=0, metodo="GET"):
    cab = {"User-Agent": "klem"}
    if token:
        cab["Authorization"] = f"Bearer {token}"
    if rango:
        cab["Range"] = f"bytes={rango}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=cab, method=metodo), timeout=60)


def enlace(m):
    return f"https://huggingface.co/{m['repo']}/resolve/{m.get('revision') or 'main'}/{m['ruta']}"


def fijar(todos, token):
    """Sin bajar nada. Si el tamano ya no coincide, el archivo de main cambio: se deja sin fijar y se avisa."""
    cache, cambios, raros = {}, 0, []
    for m in todos:
        if m.get("revision"):
            continue
        try:
            if m["repo"] not in cache:
                info = json.load(pedir(f"https://huggingface.co/api/models/{m['repo']}", token))
                arbol = json.load(pedir(f"https://huggingface.co/api/models/{m['repo']}/tree/{info['sha']}?recursive=true", token))
                cache[m["repo"]] = (info["sha"], {x["path"]: x for x in arbol})
            sha, archivos = cache[m["repo"]]
            x = archivos.get(m["ruta"])
            if x and int((x.get("lfs") or {}).get("size") or x.get("size") or 0) == m["bytes"]:
                m["revision"] = sha
                if (x.get("lfs") or {}).get("oid"):
                    m["sha256"] = x["lfs"]["oid"]
                cambios += 1
            else:
                raros.append(f"{m['repo']}/{m['ruta']}")
        except Exception as e:
            raros.append(f"{m['repo']}/{m['ruta']} ({e})")
    return cambios, raros


def bajar(m, destino, token):
    url = enlace(m)
    parcial = destino.with_name(destino.name + ".parcial")
    destino.parent.mkdir(parents=True, exist_ok=True)
    for intento in range(1, 6):
        ya = parcial.stat().st_size if parcial.exists() else 0
        try:
            r = pedir(url, token, ya)
            if ya and r.status != 206:      # el servidor no reanuda: empezar de nuevo
                ya = 0
            t0, base, ultimo = time.time(), ya, 0.0
            fin = "\r" if sys.stdout.isatty() else "\n"
            with open(parcial, "ab" if ya else "wb") as f:
                while True:
                    bloque = r.read(1 << 20)
                    if not bloque:
                        break
                    f.write(bloque)
                    ya += len(bloque)
                    ahora = time.time()
                    if ahora - ultimo >= (1 if fin == "\r" else 15):    # sin terminal (log): una linea cada 15 s
                        ultimo = ahora
                        vel = (ya - base) / max(ahora - t0, 0.1) / 1e6
                        print(f"    {ya / m['bytes'] * 100:5.1f}%  {gb(ya)} / {gb(m['bytes'])}  {vel:6.1f} MB/s   ", end=fin, flush=True)
            print(f"    100.0%  {gb(ya)} / {gb(m['bytes'])}")
            if parcial.stat().st_size != m["bytes"]:
                raise OSError(f"tamano {parcial.stat().st_size} != {m['bytes']}")
            if m.get("sha256"):
                print("    comprobando SHA256...", flush=True)
                h = hashlib.sha256()
                with open(parcial, "rb") as f:
                    while bloque := f.read(1 << 22):
                        h.update(bloque)
                if h.hexdigest() != m["sha256"]:
                    parcial.unlink()
                    raise OSError("el SHA256 no coincide; descarte lo bajado")
            os.replace(parcial, destino)
            return True
        except urllib.error.HTTPError as e:
            print()
            if e.code in (401, 403):
                print(f"    {e.code}: hay que aceptar la licencia de {m['repo']} en huggingface.co y/o usar HF_TOKEN")
                return False
            if e.code == 404:
                print(f"    404: ya no esta {m['repo']}/{m['ruta']}")
                return False
            print(f"    HTTP {e.code}, reintento {intento}/5")
        except (OSError, urllib.error.URLError) as e:
            print(f"\n    {e}, reintento {intento}/5")
        time.sleep(3 * intento)
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("grupos", nargs="*")
    ap.add_argument("--estado", action="store_true")
    ap.add_argument("--probar", action="store_true")
    ap.add_argument("--fijar", action="store_true")
    ap.add_argument("--datos")
    a = ap.parse_args()

    if a.fijar:
        datos = json.loads(MANIFIESTO.read_text())
        cambios, raros = fijar(datos["modelos"], os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN"))
        MANIFIESTO.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n")
        print(f"Fijados {cambios}. Sin fijar: {len(raros)}")
        for x in raros:
            print("  -", x)
        return 0

    modelos = json.loads(MANIFIESTO.read_text())["modelos"]
    grupos = {m["grupo"] for m in modelos}
    for g in a.grupos:
        if g not in grupos:
            sys.exit(f"Grupo desconocido '{g}'. Hay: {', '.join(sorted(grupos))}")
    if a.grupos:
        modelos = [m for m in modelos if m["grupo"] in a.grupos]
    ia = Path(a.datos).expanduser() if a.datos else carpeta_ia()
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    print(f"Carpeta de modelos: {ia}\n")

    faltan = []
    for m in modelos:
        ruta = ia / m["destino"]
        ok = ruta.exists() and ruta.stat().st_size == m["bytes"]
        marca = "ya esta" if ok else ("INCOMPLETO" if ruta.exists() else "falta")
        print(f"  [{m['grupo']:9}] {marca:10} {gb(m['bytes']):>8}  {m['nota']}")
        if not ok:
            faltan.append(m)
    total = sum(m["bytes"] for m in faltan)
    print(f"\nFaltan {len(faltan)} de {len(modelos)} ({gb(total)}).")
    if a.estado or not faltan:
        return 0

    if a.probar:
        malos = 0
        for m in faltan:
            try:
                pedir(enlace(m), token, metodo="HEAD").close()
                print(f"  OK   {m['repo']}/{m['ruta']}")
            except Exception as e:
                malos += 1
                print(f"  FALLA {m['repo']}/{m['ruta']}: {e}")
        return 1 if malos else 0

    ia.mkdir(parents=True, exist_ok=True)
    libre = shutil.disk_usage(ia).free
    if libre < total + 2e9:
        sys.exit(f"No alcanza el espacio en {ia}: hacen falta {gb(total)} y hay {gb(libre)} libres.")

    fallos = []
    for i, m in enumerate(faltan, 1):
        print(f"\n[{i}/{len(faltan)}] {m['nota']} ({gb(m['bytes'])})  <- {m['repo']}")
        if not bajar(m, ia / m["destino"], token):
            fallos.append(m)
    if fallos:
        print("\nNo se pudieron bajar:")
        for m in fallos:
            print(f"  - {m['nota']}: {m['repo']}/{m['ruta']}")
        print("Vuelve a correr el comando: lo ya bajado se conserva y lo parcial se reanuda.")
        return 1
    print("\nTodos los modelos listos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
