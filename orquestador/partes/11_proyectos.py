"""Parte de orquestador.py: pestaña Proyectos (lista los proyectos de programador.json, su plan y sus notas).

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores.
No carga modelos: solo lee archivos. Para trabajar en un proyecto se usa el autopiloto (parte 04)."""
from fastapi import HTTPException

TIPOS_PROYECTO = (("project.godot", "Godot"), ("package.json", "Node"), ("pyproject.toml", "Python"),
                  ("requirements.txt", "Python"), ("Cargo.toml", "Rust"), ("go.mod", "Go"))
IGNORAR_PROYECTO = {".git", ".godot", ".ia", "node_modules", "__pycache__", ".venv", "venv", "build", "dist"}


def _raices_proyectos() -> list[Path]:
    cfg = leer_json(KLEM / "programador.json", {})
    return [Path(c) for c in (cfg.get("carpetas") or [str(Path.home() / "Proyectos")]) if Path(c).is_dir()]


def _carpeta_proyecto(nombre: str) -> Path:
    """Solo nombres de subcarpetas directas de una carpeta permitida (nada de rutas)."""
    if not nombre or "/" in nombre or "\\" in nombre or nombre.startswith("."):
        raise HTTPException(400, "nombre de proyecto no valido")
    for raiz in _raices_proyectos():
        p = raiz / nombre
        if p.is_dir():
            return p
    raise HTTPException(404, "no existe ese proyecto")


def _ultimo_cambio(base: Path, limite: int = 4000) -> float:
    """Fecha del archivo mas nuevo (sin entrar a carpetas pesadas; corta a los `limite` archivos)."""
    mas = base.stat().st_mtime
    n = 0
    for raiz, dirs, archivos in os.walk(base):
        dirs[:] = [d for d in dirs if d not in IGNORAR_PROYECTO]
        for a in archivos:
            try:
                mas = max(mas, os.stat(os.path.join(raiz, a)).st_mtime)
            except OSError:
                pass
            n += 1
            if n >= limite:
                return mas
    return mas


def _plan_resumen(base: Path) -> dict | None:
    plan = leer_json(base / ".ia" / "plan.json", None)
    if not isinstance(plan, dict):
        return None
    t = plan.get("tareas") or []
    cuenta = {}
    for x in t:
        cuenta[x.get("estado", "pendiente")] = cuenta.get(x.get("estado", "pendiente"), 0) + 1
    sig = next((x for x in t if x.get("estado") in ("en curso", "pendiente")), None)
    return {"objetivo": plan.get("objetivo", ""), "total": len(t), "hechas": cuenta.get("hecha", 0),
            "fallidas": cuenta.get("fallida", 0), "aprobado": bool(plan.get("aprobado")),
            "actualizado": plan.get("actualizado", ""), "siguiente": (sig or {}).get("titulo", "")}


JUGAR = "Jugar.bat" if WINDOWS else "Jugar.sh"            # el boton Jugar de un proyecto corre este archivo


def _info_proyecto(base: Path) -> dict:
    tipo = next((t for f, t in TIPOS_PROYECTO if (base / f).exists()), "")
    return {"nombre": base.name, "ruta": str(base), "tipo": tipo,
            "notas": (base / "NOTAS-IA.md").exists(), "jugar": (base / JUGAR).exists(),
            "autonomo": (base / ".ia" / "acceso-completo.json").exists(),
            "git": (base / ".git").is_dir(), "plan": _plan_resumen(base),
            "cambio": time.strftime("%Y-%m-%d %H:%M", time.localtime(_ultimo_cambio(base)))}


@app.get("/api/proyectos")
async def api_proyectos():
    def listar():
        res = []
        for raiz in _raices_proyectos():
            for p in sorted(raiz.iterdir()):
                if p.is_dir() and not p.name.startswith((".", "_")):
                    try:
                        res.append(_info_proyecto(p))
                    except OSError:
                        pass
        res.sort(key=lambda x: x["cambio"], reverse=True)
        return res
    ap = autopiloto.info()
    return {"proyectos": await asyncio.to_thread(listar), "autopiloto": ap}


@app.get("/api/proyectos/{nombre}")
async def api_proyecto(nombre: str):
    base = _carpeta_proyecto(nombre)

    def leer():
        info = _info_proyecto(base)
        notas = base / "NOTAS-IA.md"
        info["texto_notas"] = notas.read_text(encoding="utf-8", errors="replace")[:20000] if notas.exists() else ""
        plan_md = base / "PLAN.md"
        info["texto_plan"] = plan_md.read_text(encoding="utf-8", errors="replace")[:20000] if plan_md.exists() else ""
        return info
    return await asyncio.to_thread(leer)


@app.post("/api/proyectos/{nombre}/abrir")
async def api_proyecto_abrir(nombre: str):
    base = _carpeta_proyecto(nombre)
    if WINDOWS:
        if not plataforma.hay_sesion_grafica():
            return {"ok": False, "mensaje": f"No hay escritorio abierto; la carpeta es {base}"}
        plataforma.abrir(str(base))
        return {"ok": True}
    if not shutil.which("xdg-open"):
        return {"ok": False, "mensaje": f"No hay xdg-open; la carpeta es {base}"}
    popen_libre(["xdg-open", str(base)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True}


@app.post("/api/proyectos/{nombre}/jugar")
async def api_proyecto_jugar(nombre: str):
    base = _carpeta_proyecto(nombre)
    sh = base / JUGAR
    if not sh.exists():
        return {"ok": False, "mensaje": f"Ese proyecto no tiene {JUGAR}"}
    popen_libre(["cmd", "/c", str(sh)] if WINDOWS else ["bash", str(sh)], cwd=str(base), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True}
