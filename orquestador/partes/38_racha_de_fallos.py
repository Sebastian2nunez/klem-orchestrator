"""Parte de orquestador.py: avisa cuando un programa falla seguido, aunque cada error sea distinto.

02-11, chat "Fondos animados": Tiel probo ffmpeg mas de 15 veces adivinando opciones. Cada error era distinto, asi que
avisar_si_bucle (que busca el MISMO error) no dijo nada, y el usuario tuvo que detenerlo dos veces. La nota va al final del
ultimo resultado: no cambia el inicio del prompt. Pedir la ayuda del programa no cuenta ni a favor ni en contra.

No se importa sola: orquestador.py carga todas las partes EN ORDEN en un mismo espacio de
nombres (como si fueran un solo archivo), asi que aqui se usa todo lo definido en las partes anteriores."""

RACHA_AVISO = 4                 # avisa a los 4 fallos seguidos, y a los 8, 12...
RACHA_UTILIDADES = {"cd", "echo", "cat", "ls", "printf", "mkdir", "mv", "cp", "grep", "egrep", "sed", "awk", "head", "tail", "wc",
                    "sort", "uniq", "which", "command", "test", "[", "true", "false", "touch", "chmod", "tee", "cut", "tr", "find",
                    "stat", "file", "du", "df", "pwd", "export", "sleep", "dpkg", "apt-cache", "sudo"}
RACHA_AYUDA = re.compile(r"(^|\s)(-h|--help|-help|--version|-version|-filters|-codecs|-formats|-encoders|-decoders)(\s|$)")
RACHA_CODIGO = re.compile(r"^\[codigo (-?\d+)")
RACHA_TEXTO_FALLO = re.compile(r"Conversion failed|Error (applying|opening|parsing|while)|No such (filter|file or directory)|"
                               r"Option not found|Invalid argument|command not found|Unable to parse|Traceback \(most recent")


def programa_del_comando(comando: str) -> str:
    """El programa que importa de un comando: 'cd x; cat > a <<EOF ...; ffmpeg ... | tail' -> ffmpeg."""
    import shlex
    sin_heredoc = re.sub(r"(?s)<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\s*\1(?=\n|$)", "", comando)     # el cuerpo no son comandos
    for parte in _hc().partes_de_comando(sin_heredoc):
        try:
            t = shlex.split(parte)
        except ValueError:
            t = parte.split()
        while t and (re.fullmatch(r"\w+=.*", t[0]) or t[0] in _hc().ANTEPONER or re.fullmatch(r"-\S*|\d+[smhd]?", t[0])):
            t.pop(0)
        if t and Path(t[0]).name not in RACHA_UTILIDADES and re.fullmatch(r"[\w./+~-]+", t[0]):
            return Path(t[0]).name
    return ""


def racha_de_fallos(msgs: list) -> tuple[str, int] | None:
    """(programa, fallos seguidos) si el ultimo resultado de herramienta fue un fallo de ese programa."""
    inicio = max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=-1) + 1
    comandos = {}
    for m in msgs[inicio:]:
        for tc in (m.get("tool_calls") or []) if m.get("role") == "assistant" else []:
            fn = tc.get("function") or {}
            if fn.get("name") == "ejecutar_comando":
                try:
                    comandos[tc.get("id")] = str(json.loads(fn.get("arguments") or "{}").get("comando") or "")
                except (ValueError, AttributeError):
                    pass
    fallos: collections.Counter = collections.Counter()
    ultimo = None
    for m in msgs[inicio:]:
        if m.get("role") != "tool" or m.get("tool_call_id") not in comandos:
            continue
        comando = comandos[m["tool_call_id"]]
        programa, texto = programa_del_comando(comando), texto_de(m.get("content"))
        ultimo = None
        if not programa or RACHA_AYUDA.search(comando) or texto.startswith(("Bloqueado", "Error: no corri")):
            continue
        codigo = RACHA_CODIGO.match(texto)
        if (codigo and int(codigo.group(1)) != 0) or RACHA_TEXTO_FALLO.search(texto):
            fallos[programa] += 1
            ultimo = programa
        else:
            fallos[programa] = 0
    return (ultimo, fallos[ultimo]) if ultimo else None


_avisar_si_bucle_sin_racha = avisar_si_bucle


def avisar_si_bucle(cuerpo: dict, puede_consultar: bool = True) -> str | None:    # noqa: F811
    nota = _avisar_si_bucle_sin_racha(cuerpo, puede_consultar)
    msgs = cuerpo.get("messages") or []
    if nota or not cuerpo.get("tools") or not msgs or msgs[-1].get("role") != "tool":
        return nota
    racha = racha_de_fallos(msgs)
    if not racha or racha[1] % RACHA_AVISO:
        return None
    nota = (f"[Nota del orquestador: `{racha[0]}` lleva {racha[1]} fallos seguidos en este pedido, con errores distintos. Seguir "
            "probando variantes no esta funcionando. Para y piensa: hay una forma mas simple de lograr lo que el usuario pidio, "
            "aunque no use este programa? Si sigues con el, lee su ayuda real antes de cada opcion. Si no ves salida, cuentale al "
            "usuario en 2 frases que probaste y preguntale.]")
    m = msgs[-1]
    if isinstance(m.get("content"), str):
        m["content"] = m["content"] + "\n\n" + nota
    elif isinstance(m.get("content"), list):
        m["content"] = [*m["content"], {"type": "text", "text": nota}]
    return nota
