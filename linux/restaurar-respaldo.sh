#!/usr/bin/env bash
# Restaura un respaldo diario de linux/respaldar.sh (chats, memoria, configuraciones).
#
#   bash linux/restaurar-respaldo.sh [CARPETA]            muestra que haria, sin tocar nada
#   bash linux/restaurar-respaldo.sh [CARPETA] --probar   lo restaura en una carpeta temporal y lo abre con el codigo real
#   bash linux/restaurar-respaldo.sh [CARPETA] --aplicar  lo restaura de verdad (detiene y vuelve a abrir klem)
#
# Sin CARPETA usa el ultimo. Nada se borra: lo que estaba queda en para-borrar/restaurado-<fecha>/.
# KLEM_RESTAURAR_EN: restaurar en otra carpeta (lo usan las pruebas; asi no se toca el servicio real).
set -euo pipefail
KLEM="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$KLEM/.venv/bin/python"; [ -x "$PY" ] || PY="$(command -v python3)"   # sin venv (p. ej. en las pruebas de GitHub)
RESPALDOS="${KLEM_RESPALDOS:-/mnt/d/IA/respaldos-klem}"

MODO=ver; D=""
for a in "$@"; do
  case "$a" in
    --probar) MODO=probar ;;
    --aplicar) MODO=aplicar ;;
    -*) echo "Opcion desconocida: $a"; exit 2 ;;
    *) D="$a" ;;
  esac
done
[ -n "$D" ] || D="$(ls -1d "$RESPALDOS"/20??-??-??_???? 2>/dev/null | tail -1 || true)"
[ -d "$D" ] || { echo "No encuentro el respaldo (${D:-ninguno en $RESPALDOS})."; exit 1; }
[ -f "$D/chats.sqlite3" ] || { echo "$D no trae chats.sqlite3: no es un respaldo diario."; exit 1; }

# archivo del respaldo -> donde va, relativo al repo. CONFIG/ es ~/.config/klem y COMFY/ es ~/ia/ComfyUI.
LISTA=(
  "chats.sqlite3:orquestador/datos/chats.sqlite3"
  "ESTADO.md:ESTADO.md"
  "modelos.json:modelos.json"
  "programador.json:programador.json"
  "orquestador/orquestador.json:orquestador/orquestador.json"
  "orquestador/registros/galeria.json:orquestador/registros/galeria.json"
  "orquestador/registros/series.json:orquestador/registros/series.json"
  "orquestador/registros/curador_modelos.json:orquestador/registros/curador_modelos.json"
  "orquestador/registros/uso_modelos.json:orquestador/registros/uso_modelos.json"
  "orquestador/registros/recortes.json:orquestador/registros/recortes.json"
  "orquestador/registros/encargos:orquestador/registros/encargos"
  "orquestador/cola:orquestador/cola"
  "entorno:CONFIG/entorno"
  "oido.json:CONFIG/oido.json"
  "extra_model_paths.yaml:COMFY/extra_model_paths.yaml"
)

destino_real() {   # destino_real RAIZ RELATIVO
  case "$2" in
    CONFIG/*) if [ "$1" = "$KLEM" ]; then echo "$HOME/.config/klem/${2#CONFIG/}"; else echo "$1/$2"; fi ;;
    COMFY/*) if [ "$1" = "$KLEM" ]; then echo "$HOME/ia/ComfyUI/${2#COMFY/}"; else echo "$1/$2"; fi ;;
    *) echo "$1/$2" ;;
  esac
}

restaurar_en() {   # restaurar_en RAIZ CARPETA_PARA_LO_QUE_ESTABA
  local raiz="$1" guardar="$2" par o r d
  for par in "${LISTA[@]}"; do
    o="$D/${par%%:*}"; r="${par##*:}"; d="$(destino_real "$raiz" "$r")"
    [ -e "$o" ] || continue
    if [ -e "$d" ]; then mkdir -p "$(dirname "$guardar/$r")"; mv "$d" "$guardar/$r"; fi
    mkdir -p "$(dirname "$d")"
    cp -a "$o" "$d"
  done
  # Un -wal viejo junto a la base restaurada se aplicaria encima de ella y la danaria.
  for r in chats.sqlite3-wal chats.sqlite3-shm; do
    d="$raiz/orquestador/datos/$r"
    if [ -e "$d" ]; then mkdir -p "$guardar/orquestador/datos"; mv "$d" "$guardar/orquestador/datos/$r"; fi
  done
}

comprobar() {      # comprobar RAIZ
  "$PY" -I - "$1" "$KLEM" <<'PY'
import json, runpy, sqlite3, sys
from pathlib import Path
raiz, klem = Path(sys.argv[1]), Path(sys.argv[2])
base = raiz / "orquestador" / "datos" / "chats.sqlite3"
malos = []
con = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
estado = con.execute("PRAGMA integrity_check").fetchone()[0]
print(f"  base de chats: {estado}")
if estado != "ok":
    malos.append("base de chats danada")
tablas = {f[0] for f in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
cuenta = lambda t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] if t in tablas else 0
n = {t: cuenta(t) for t in ("chats", "mensajes", "memoria")}
print(f"  {n['chats']} chats, {n['mensajes']} mensajes, {n['memoria']} recuerdos")
con.close()
for f in sorted(x for x in raiz.rglob("*.json") if x.is_file()):
    try:
        json.loads(f.read_text("utf-8"))
    except Exception as e:
        malos.append(f"{f.relative_to(raiz)}: {e}")
# abrirlo con el mismo codigo que usa el orquestador, no solo con sqlite
sys.path.insert(0, str(klem / "orquestador"))
try:
    g = runpy.run_path(str(klem / "orquestador" / "orquestador.py"), run_name="prueba")["leer_config"].__globals__
    g["CHAT_DB"] = base
    con = g["_db"]()
    fila = con.execute("SELECT id, titulo FROM chats ORDER BY actualizado DESC LIMIT 1").fetchone()
    if n["chats"] and not fila:
        malos.append("el orquestador no ve los chats")
    if fila:
        print(f"  el orquestador abre el ultimo chat: \"{fila['titulo'][:50]}\" ({len(g['chat_mensajes'](fila['id']))} mensajes)")
    print(f"  memoria leida por el orquestador: {len(g['memoria_lista']())} recuerdos")
    if n["memoria"] != len(g["memoria_lista"]()):
        malos.append("la memoria no coincide")
    palabra = con.execute("SELECT contenido FROM mensajes WHERE rol='user' AND length(contenido) > 20 LIMIT 1").fetchone()
    if palabra:
        print(f"  busqueda en chats: {'funciona' if g['buscar_en_chats'](palabra[0], limite=1) else 'SIN RESULTADOS'}")
    con.close()
except Exception as e:
    malos.append(f"el orquestador no pudo abrirlo: {type(e).__name__}: {e}")
for m in malos:
    print(f"  MAL: {m}")
sys.exit(1 if malos else 0)
PY
}

echo "Respaldo: $D"
case "$MODO" in
  ver)
    for par in "${LISTA[@]}"; do
      [ -e "$D/${par%%:*}" ] && echo "  ${par%%:*} -> $(destino_real "$KLEM" "${par##*:}")" || echo "  (no viene: ${par%%:*})"
    done
    echo "No toque nada. Para probarlo: --probar. Para restaurarlo de verdad: --aplicar."
    ;;
  probar)
    T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT   # copia temporal propia (trae el entorno con claves): no se deja
    restaurar_en "$T/raiz" "$T/estaba"
    comprobar "$T/raiz"
    echo "Comparado con lo que hay ahora:"
    for par in "${LISTA[@]}"; do
      o="$D/${par%%:*}"; [ -f "$o" ] || continue
      a="$(destino_real "$KLEM" "${par##*:}")"
      case "$o" in *.sqlite3) continue ;; esac
      if [ ! -e "$a" ]; then echo "  ya no existe: $a"; elif ! cmp -s "$o" "$a"; then echo "  cambio desde el respaldo: ${par##*:}"; fi
    done
    "$PY" -I - "$D/chats.sqlite3" "$KLEM/orquestador/datos/chats.sqlite3" <<'PY' || true
import sqlite3, sys
# immutable en el respaldo: mode=ro igual le deja archivos -shm al lado si la base esta en modo WAL
n = [sqlite3.connect(f"file:{r}?{o}", uri=True).execute("SELECT count(*) FROM mensajes").fetchone()[0]
     for r, o in zip(sys.argv[1:], ("immutable=1", "mode=ro"))]
print(f"  mensajes: {n[0]} en el respaldo, {n[1]} ahora")
PY
    echo "Listo: se puede restaurar. No toque nada real."
    ;;
  aplicar)
    RAIZ="${KLEM_RESTAURAR_EN:-$KLEM}"
    GUARDAR="$RAIZ/para-borrar/restaurado-$(date +%Y%m%d-%H%M%S)"
    if [ -z "${KLEM_RESTAURAR_EN:-}" ]; then
      ACTIVO=0; systemctl --user is-active --quiet klem && ACTIVO=1
      [ "$ACTIVO" = 1 ] && systemctl --user stop klem
    fi
    restaurar_en "$RAIZ" "$GUARDAR"
    comprobar "$RAIZ"
    if [ -z "${KLEM_RESTAURAR_EN:-}" ] && [ "$ACTIVO" = 1 ]; then systemctl --user start klem; fi
    echo "Restaurado. Lo que estaba quedo en $GUARDAR"
    ;;
esac
