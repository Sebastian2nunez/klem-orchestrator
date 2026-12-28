// Chat propio de Klem Orchestrator (reemplaza a Open WebUI dentro de la app). Habla con /api/chats (partes/14_chat.py).
// Las respuestas se generan en el orquestador: si el celular se desconecta a mitad, al volver se reengancha.
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => Markdown.esc(String(s == null ? "" : s));
  const ic = n => `<svg class="i"><use href="#i-${n}"/></svg>`;
  const ICONO_HERR = { auto: "auto", web: "web", archivos: "archivo", terminal: "terminal", imagen: "imagenes", video: "video", voz: "voz", medios: "medios" };
  const SUGERENCIAS = [
    ["Explícame algo", "¿Cómo funciona la caché KV de un modelo de lenguaje?"],
    ["Programar", "Escribe un script de Python que ordene mis fotos por fecha"],
    ["Investigar", "¿Qué hay de nuevo en Godot esta semana?"],
    ["Revisar código", "Revisa este código y dime qué está mal:\n\n```\n\n```"],
  ];

  const E = {
    chats: [], chat: null, generando: false, ctrl: null, eventoN: 0, adjuntos: [], editando: null,
    grupos: {}, modelos: [], archivados: false, buscar: "",
  };

  // ------------------------------------------------------------ API
  async function api(ruta, datos, metodo) {
    const r = await fetch(ruta, datos === undefined && !metodo ? undefined : {
      method: metodo || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }

  async function* leerSSE(resp) {
    const lector = resp.body.getReader(), dec = new TextDecoder();
    let resto = "";
    while (true) {
      const { value, done } = await lector.read();
      if (done) return;
      resto += dec.decode(value, { stream: true });
      const partes = resto.split("\n\n"); resto = partes.pop();
      for (const p of partes) {
        const l = p.split("\n").find(x => x.startsWith("data: "));
        if (!l || l === "data: [DONE]") continue;
        try { yield JSON.parse(l.slice(6)); } catch (e) {}
      }
    }
  }

  // ------------------------------------------------------------ lista de chats
  function grupoFecha(t) {
    const d = new Date(t * 1000), hoy = new Date(); hoy.setHours(0, 0, 0, 0);
    const dias = (hoy - new Date(d).setHours(0, 0, 0, 0)) / 864e5;
    return dias <= 0 ? "Hoy" : dias === 1 ? "Ayer" : dias < 7 ? "Esta semana" : dias < 31 ? "Este mes" : "Antes";
  }
  async function cargarLista() {
    try {
      const q = new URLSearchParams({ q: E.buscar, archivados: E.archivados ? "true" : "false" });
      E.chats = (await api("/api/chats?" + q)).chats;
    } catch (e) { return; }
    let html = "", grupo = "";
    for (const c of E.chats) {
      const g = grupoFecha(c.actualizado);
      if (g !== grupo) { html += `<div class="chat-grupo">${g}</div>`; grupo = g; }
      html += `<button class="chat-item${E.chat && E.chat.id === c.id ? " activo" : ""}" data-id="${c.id}">`
        + (c.generando ? '<span class="dot carga" style="flex:none"></span>' : "") + `<span>${esc(c.titulo)}</span></button>`;
    }
    $("ch-items").innerHTML = html || `<p class="ayuda" style="padding:10px">${E.buscar ? "Nada coincide." : E.archivados ? "No hay chats archivados." : "Todavía no hay chats."}</p>`;
    $("ch-archivados").innerHTML = E.archivados ? `${ic("chat")} Ver chats` : `${ic("archivar")} Archivados`;
  }
  $("ch-items").addEventListener("click", e => {
    const b = e.target.closest(".chat-item");
    if (b) { abrir(b.dataset.id); lista(false); }
  });
  let tBuscar = null;
  $("ch-buscar").addEventListener("input", () => {
    clearTimeout(tBuscar);
    tBuscar = setTimeout(() => { E.buscar = $("ch-buscar").value.trim(); cargarLista(); }, 300);
  });
  function lista(abierta) { $("chat").classList.toggle("con-lista", !!abierta); }
  function verArchivados() { E.archivados = !E.archivados; cargarLista(); }

  // ------------------------------------------------------------ cabecera del chat (modelo, herramientas, pensar)
  async function cargarOpciones() {
    try {
      const [cfg, g] = await Promise.all([api("/api/config"), api("/api/chats-herramientas")]);
      E.grupos = g.grupos || {}; E.preguntaTodo = !!g.preguntaTodo;
      const roles = Object.keys(cfg.roles || {});
      E.modelos = [["auto", "Automático (elige el rol)"], ...roles.map(r => [r, "Rol: " + r]),
                   ...(cfg.modelos || []).map(m => [m.id, m.nombre])];
    } catch (e) {
      E.modelos = [["auto", "Automático"]];
    }
    $("ch-modelo").innerHTML = E.modelos.map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
    pintarCabecera();
  }
  function pintarCabecera() {
    const c = E.chat;
    if (!c) return;
    $("ch-titulo").value = c.titulo || "Chat nuevo";
    if (![...$("ch-modelo").options].some(o => o.value === c.modelo))
      $("ch-modelo").insertAdjacentHTML("beforeend", `<option value="${esc(c.modelo)}">${esc(c.modelo)}</option>`);
    $("ch-modelo").value = c.modelo || "auto";
    $("ch-pensar").classList.toggle("prim", !!c.pensar);
    $("ch-pensar").classList.toggle("fantasma", !c.pensar);
    $("ch-pensar").style.boxShadow = c.aFondo ? "0 0 0 2px currentColor" : "";
    $("ch-pensar").title = c.aFondo ? "Piensa a fondo siempre (toca para responder directo)"
      : c.pensar ? "Piensa según lo difícil que sea (toca para pensar a fondo siempre)" : "Responde directo (toca para que piense según la tarea)";
    $("ch-auto").classList.toggle("prim", !!c.auto);
    $("ch-auto").classList.toggle("fantasma", !c.auto);
    $("ch-auto").title = c.auto
      ? (E.preguntaTodo ? "Modo automático: edita archivos sin preguntarte. En Windows los comandos siempre piden permiso. Toca para apagarlo."
        : "Modo automático: corre comandos y edita archivos sin preguntarte. Igual pregunta para sudo, instalar en el sistema, git push o apagar; borrar sigue bloqueado. Toca para apagarlo.")
      : "Pide permiso para comandos y cambios de archivos. Toca para el modo automático.";
    $("ch-carpeta").title = "Carpeta del proyecto: " + (c.carpeta || "(la de programador.json)");
    $("ch-carpeta").classList.toggle("prim", !!c.carpeta);
    $("ch-carpeta").classList.toggle("fantasma", !c.carpeta);
    $("ch-archivar").title = c.archivado ? "Sacar de archivados" : "Archivar este chat";
    $("ch-herr").innerHTML = Object.entries(E.grupos).map(([k, t]) =>
      `<button class="${(c.herramientas || []).includes(k) ? "on" : ""}" data-g="${k}" title="${esc(t)}">${ic(ICONO_HERR[k] || "llave")}${esc(k)}</button>`).join("");
    // celular: la fila se cortaba por el borde; va plegada detras de un boton que dice cuales estan activas
    const activas = (c.herramientas || []).filter(k => k in E.grupos);
    $("ch-herr-n").textContent = activas.length ? activas.join(", ") : "Herramientas";     // la llave ya dice que son herramientas
    $("ch-herr-btn").title = "Herramientas de este chat" + (activas.length ? ": " + activas.join(", ") : " (ninguna activa)");
  }
  let colaCambios = Promise.resolve();
  function cambiar(datos) {                              // en fila: dos cambios seguidos llegan en orden
    colaCambios = colaCambios.then(() => cambiarYa(datos)).catch(e => aviso("No pude guardar: " + e.message));
    return colaCambios;
  }
  async function cambiarYa(datos) {
    if (!E.chat) return;
    const nuevo = await api(`/api/chats/${E.chat.id}`, datos);
    delete nuevo.mensajes;
    E.chat = Object.assign(E.chat, nuevo);
    pintarCabecera();
    if ("titulo" in datos || "archivado" in datos) cargarLista();
  }
  $("ch-modelo").addEventListener("change", () => cambiar({ modelo: $("ch-modelo").value }));
  $("ch-pensar").addEventListener("click", async () => {
    await cambiar(E.chat.aFondo ? { pensar: false } : { pensar: true, aFondo: !!E.chat.pensar });
    aviso(E.chat.aFondo ? "Piensa a fondo siempre" : E.chat.pensar ? "Piensa según la tarea" : "Responde directo, sin pensar");
  });
  $("ch-auto").addEventListener("click", () => {
    const auto = !E.chat.auto;
    E.chat.auto = auto; pintarCabecera();                // al tiro, como las herramientas
    cambiar({ auto });
    aviso(auto ? (E.preguntaTodo ? "⚡ Modo automático: ya no te pregunta por archivos (en Windows, por comandos sí)"
        : "⚡ Modo automático: ya no te pregunta por comandos ni archivos (sí por sudo, instalar o git push)")
               : "Modo automático apagado: vuelve a pedir permiso");
  });
  $("ch-carpeta").addEventListener("click", () => {
    const v = prompt("Carpeta del proyecto para las herramientas de archivos y terminal.\nVacío = la carpeta de programador.json.", E.chat.carpeta || "");
    if (v !== null) cambiar({ carpeta: v.trim() });
  });
  $("ch-archivar").addEventListener("click", async () => {
    const arch = !E.chat.archivado;
    await cambiar({ archivado: arch });
    if (arch) { aviso("Chat archivado"); const otro = E.chats.find(c => c.id !== E.chat.id); otro ? abrir(otro.id) : nuevo(); }
  });
  $("ch-borrar").addEventListener("click", async () => {
    if (!E.chat || !confirm(`¿Borrar "${E.chat.titulo}" para siempre?\n\nNo se puede deshacer (archivar sí se deshace).`)) return;
    try { await api(`/api/chats/${E.chat.id}`, undefined, "DELETE"); } catch (e) { aviso("No pude borrarlo: " + e.message); return; }
    aviso("Chat borrado");
    const otro = E.chats.find(c => c.id !== E.chat.id);
    E.chat = null;
    otro ? abrir(otro.id) : nuevo();
  });

  // ------------------------------------------------------------ memoria entre chats (parte 17 del orquestador)
  function cerrarMemoria() { const p = $("ch-mem-panel"); if (p) p.remove(); }
  async function memoria() {
    if ($("ch-mem-panel")) { cerrarMemoria(); return; }
    const p = document.createElement("div"); p.id = "ch-mem-panel";
    const w = Math.min(440, innerWidth - 16);
    p.style.cssText = `position:fixed;z-index:60;left:50%;top:50%;transform:translate(-50%,-50%);width:${w}px;max-height:78vh;` +
      "display:flex;flex-direction:column;gap:10px;padding:16px;font-size:13px;color:var(--texto);background:var(--panel);" +
      "border:1px solid var(--borde2);border-radius:var(--radio);box-shadow:var(--sombra)";
    p.innerHTML = `<div style="display:flex;align-items:center;gap:10px"><b style="font-size:15px;flex:1">Memoria</b>
        <label style="display:flex;gap:6px;align-items:center;color:var(--suave)"><input type="checkbox" id="mem-activa"> Activa</label>
        <button class="btn icono fantasma" id="mem-cerrar" title="Cerrar">✕</button></div>
      <p style="margin:0;color:var(--suave);line-height:1.45">Lo que la IA recuerda de ti en todos los chats. Lo guarda cuando le
        cuentas algo que sirve a futuro (tus proyectos, tu PC, cómo te gustan las respuestas). Aquí lo corriges o lo borras.</p>
      <div style="display:flex;gap:8px"><input class="campo" id="mem-nuevo" placeholder="Agregar algo que quieres que recuerde…" style="flex:1;min-width:0">
        <button class="btn prim" id="mem-agregar">Agregar</button></div>
      <div id="mem-lista" style="overflow:auto;display:grid;gap:6px"></div>`;
    document.body.appendChild(p);
    setTimeout(() => document.addEventListener("click", function fuera(ev) {
      if (!p.isConnected) { document.removeEventListener("click", fuera); return; }
      if (!p.contains(ev.target) && !ev.target.closest("#ch-memoria")) { p.remove(); document.removeEventListener("click", fuera); }
    }));
    $("mem-cerrar").addEventListener("click", cerrarMemoria);

    async function pintar() {
      let d;
      try { d = await api("/api/memoria"); } catch (e) { $("mem-lista").innerHTML = `<p class="ayuda">No pude leer la memoria: ${esc(e.message)}</p>`; return; }
      $("mem-activa").checked = d.activa;
      $("mem-lista").innerHTML = d.recuerdos.length ? d.recuerdos.map(r =>
        `<div style="display:flex;gap:6px;align-items:flex-start;padding:8px 10px;border:1px solid var(--borde);border-radius:9px;background:var(--bg2)">
          <span style="flex:1;line-height:1.4">${esc(r.texto)}</span>
          <button class="btn icono fantasma" data-editar="${r.id}" title="Editar">✎</button>
          <button class="btn icono fantasma peligro" data-borrar="${r.id}" title="Olvidar">✕</button></div>`).join("")
        : `<p class="ayuda" style="margin:4px 0">${d.activa ? "Todavía no recuerda nada. Cuéntale algo de ti en un chat o agrégalo aquí." : "La memoria está apagada: la IA no recuerda ni guarda nada entre chats."}</p>`;
      p._recuerdos = d.recuerdos;
    }
    async function agregar() {
      const t = $("mem-nuevo").value.trim();
      if (!t) return;
      try { await api("/api/memoria", { texto: t }); $("mem-nuevo").value = ""; } catch (e) { aviso(e.message); }
      pintar();
    }
    $("mem-agregar").addEventListener("click", agregar);
    $("mem-nuevo").addEventListener("keydown", e => { if (e.key === "Enter") agregar(); });
    $("mem-activa").addEventListener("change", async () => {
      await api("/api/opciones", { clave: "memoria", valor: $("mem-activa").checked }).catch(e => aviso(e.message));
      pintar();
    });
    $("mem-lista").addEventListener("click", async e => {
      const b = e.target.closest("button[data-editar],button[data-borrar]");
      if (!b) return;
      if (b.dataset.borrar) {
        await api(`/api/memoria/${b.dataset.borrar}`, undefined, "DELETE").catch(err => aviso(err.message));
      } else {
        const r = (p._recuerdos || []).find(x => String(x.id) === b.dataset.editar);
        const t = prompt("Corrige el recuerdo:", r ? r.texto : "");
        if (t !== null && t.trim()) await api(`/api/memoria/${b.dataset.editar}`, { texto: t.trim() }).catch(err => aviso(err.message));
      }
      pintar();
    });
    pintar();
    $("mem-nuevo").focus();
  }

  $("ch-titulo").addEventListener("change", () => cambiar({ titulo: $("ch-titulo").value.trim() || "Chat nuevo" }));
  $("ch-titulo").addEventListener("keydown", e => { if (e.key === "Enter") e.target.blur(); });
  $("ch-herr-btn").addEventListener("click", () => {
    const cab = $("ch-herr").closest(".conv-cab");
    cab.classList.toggle("herr-abierta");
    $("ch-herr-btn").classList.toggle("on", cab.classList.contains("herr-abierta"));
  });
  $("ch-herr").addEventListener("click", e => {
    const b = e.target.closest("button[data-g]");
    if (!b) return;
    const lista = new Set(E.chat.herramientas || []);
    lista.has(b.dataset.g) ? lista.delete(b.dataset.g) : lista.add(b.dataset.g);
    E.chat.herramientas = [...lista];                    // al tiro: si tocan otra antes de que responda, no se pisa
    pintarCabecera();
    cambiar({ herramientas: E.chat.herramientas });
  });

  // ------------------------------------------------------------ pintar mensajes
  const cont = () => $("ch-in");
  function cercaDelFinal() { const m = $("ch-mensajes"); return m.scrollHeight - m.scrollTop - m.clientHeight < 140; }
  function alFinal(forzar) { const m = $("ch-mensajes"); if (forzar || cercaDelFinal()) m.scrollTop = m.scrollHeight; }

  function htmlAdjuntos(lista) {
    if (!lista || !lista.length) return "";
    return `<div class="adjuntos">${lista.map(a => {
      const u = esc(a.url || "");
      // "descargar" en cada resultado: en el celular el reproductor no siempre deja guardar el archivo
      const bajar = a.url ? `<a class="adj-bajar" href="${u}" download="${esc(a.nombre || "")}">⤓ Descargar</a>` : "";
      if (a.tipo === "imagen") return `<figure class="adj-medio"><img src="${u}" alt="${esc(a.nombre)}" data-ver="${u}" loading="lazy">${bajar}</figure>`;
      if (a.tipo === "video") return `<figure class="adj-medio"><video controls playsinline src="${u}"></video>${bajar}</figure>`;
      if (a.tipo === "audio") return `<figure class="adj-medio"><audio controls src="${u}"></audio>${bajar}</figure>`;
      if (a.url) return `<a class="adj-chip" href="${u}" download="${esc(a.nombre || "")}" title="Descargar">${ic("archivo")}${esc(a.nombre)}</a>`;
      return `<span class="adj-chip">${ic("archivo")}${esc(a.nombre)}</span>`;
    }).join("")}</div>`;
  }

  function burbujaUsuario(m) {
    const d = document.createElement("div");
    d.className = "msg tu";
    d.dataset.id = m.id || "";
    d.innerHTML = `<div class="cuerpo">${htmlAdjuntos((m.extra || {}).adjuntos)}<div class="texto">${Markdown.render(m.contenido)}</div></div>`;
    const meta = document.createElement("div");
    meta.className = "meta";
    if (m.id) meta.innerHTML = `<button data-acc="editar" title="Editar y volver a preguntar">${"Editar"}</button>`;
    d.querySelector(".cuerpo").appendChild(meta);
    d._texto = m.contenido;
    return d;
  }

  // Una respuesta de la IA = varios pasos (texto, herramientas, resultados) hasta el texto final
  function burbujaIA() {
    const d = document.createElement("div");
    d.className = "msg ia";
    d.innerHTML = `<div class="av">W</div><div class="cuerpo"><div class="pasos"></div><div class="meta"></div></div>`;
    d._pasos = d.querySelector(".pasos");
    d._meta = d.querySelector(".meta");
    d._herr = {};
    return d;
  }
  function pasoTexto(b) {
    const ult = b._pasos.lastElementChild;
    if (ult && ult.classList.contains("texto")) return ult;
    const t = document.createElement("div"); t.className = "texto"; t._md = "";
    b._pasos.appendChild(t);
    return t;
  }
  function pasoRazon(b, abierto) {
    const ult = b._pasos.lastElementChild;
    if (ult && ult.classList.contains("razon")) return ult;
    const r = document.createElement("details"); r.className = "razon"; r.open = !!abierto;
    r.innerHTML = `<summary>${ic("cerebro")}<span>Razonamiento</span></summary><div class="razon-txt"></div>`;
    b._pasos.appendChild(r);
    return r;
  }
  function pasoHerramienta(b, id, nombre, args) {
    const h = document.createElement("details"); h.className = "herr-uso";
    const a = args && Object.keys(args).length ? JSON.stringify(args) : "";
    h.innerHTML = `<summary><span class="estado-h"></span>${ic("llave")}<b>${esc(nombre)}</b><span class="arg">${esc(a)}</span></summary>`
      + `<pre>${esc(a ? JSON.stringify(args, null, 2) : "(sin argumentos)")}</pre>`;
    b._pasos.appendChild(h);
    b._herr[id] = h;
    return h;
  }
  function resultadoHerramienta(b, id, texto, adjuntos) {
    const h = b._herr[id];
    if (h) {
      h.classList.add("listo");
      const pre = document.createElement("pre"); pre.textContent = texto || "(sin salida)";
      h.appendChild(pre);
    }
    if (adjuntos && adjuntos.length) b._pasos.insertAdjacentHTML("beforeend", htmlAdjuntos(adjuntos));
  }
  function pintarMeta(b, ev) {
    const st = ev.stats || {};
    const partes = [];
    if (ev.modelo) partes.push(esc(ev.modelo));
    if (ev.segundos) partes.push(`${ev.segundos} s`);
    if (st.predicted_per_second) partes.push(`${Math.round(st.predicted_per_second)} t/s`);
    if (ev.detenido) partes.push("detenido");
    b._meta.innerHTML = `<span>${partes.join(" · ")}</span><button data-acc="copiar">Copiar</button><button data-acc="leer" title="Leer esta respuesta en voz alta">🔊 Leer</button><button data-acc="regenerar">Regenerar</button>`;
  }

  function pintarHistorial(mensajes, hasta) {
    const c = cont();
    c.innerHTML = "";
    let b = null;
    for (const m of mensajes) {
      if (hasta !== undefined && m.id > hasta) break;
      const ex = m.extra || {};
      if (m.rol === "user") { b = null; c.appendChild(burbujaUsuario(m)); continue; }
      if (!b) { b = burbujaIA(); c.appendChild(b); }
      if (m.rol === "assistant") {
        if (ex.razonamiento) pasoRazon(b).querySelector(".razon-txt").textContent = ex.razonamiento;
        if (m.contenido) { const t = pasoTexto(b); t._md = m.contenido; t.innerHTML = Markdown.render(m.contenido); }
        if (ex.error) b._pasos.insertAdjacentHTML("beforeend", `<div class="error-chat">${esc(ex.error)}</div>`);
        for (const tc of ex.tool_calls || []) {
          let args = {}; try { args = JSON.parse(tc.function.arguments || "{}"); } catch (e) {}
          pasoHerramienta(b, tc.id, tc.function.name, args);
        }
        if (!(ex.tool_calls || []).length) pintarMeta(b, { modelo: ex.modelo, stats: ex.stats, detenido: ex.detenido });
      } else if (m.rol === "tool") {
        resultadoHerramienta(b, ex.tool_call_id, m.contenido, ex.adjuntos);
      }
    }
    if (!c.children.length) pintarVacio();
    alFinal(true);
  }

  function pintarVacio() {
    cont().innerHTML = `<div class="vacio"><div class="logo">K</div><h2>${esc(Diseno.t("vacioTitulo", "¿En qué te ayudo?"))}</h2>
      <p>${esc(Diseno.t("vacioTexto", "Todo corre en tu PC. Activa herramientas arriba (web, archivos, terminal, imagen, voz) según lo que necesites."))}</p>
      <div class="sugerencias">${SUGERENCIAS.map(([t, s]) => `<button data-sug="${esc(s)}">${esc(t)}<small>${esc(s.split("\n")[0])}</small></button>`).join("")}</div></div>`;
  }
  cont().addEventListener("click", e => {
    const s = e.target.closest("[data-sug]");
    if (s) { $("ch-texto").value = s.dataset.sug; autoAlto(); $("ch-texto").focus(); return; }
    const img = e.target.closest("[data-ver]");
    if (img) {
      const v = document.createElement("div"); v.className = "visor";
      v.innerHTML = `<img src="${img.dataset.ver}"><div class="botones"><a href="${img.dataset.ver}" download style="flex:1"><button style="width:100%">Descargar</button></a><button onclick="this.closest('.visor').remove()">Cerrar</button></div>`;
      v.onclick = ev => { if (ev.target === v) v.remove(); };
      document.body.appendChild(v); return;
    }
    const acc = e.target.closest("[data-acc]");
    if (!acc) return;
    const msg = acc.closest(".msg");
    if (acc.dataset.acc === "copiar") {
      const txt = [...msg.querySelectorAll(".pasos > .texto")].map(t => t._md || t.textContent).join("\n\n");
      window.copiarTexto(txt).then(ok => window.marcarCopia(acc, ok, "Copiar"));
    } else if (acc.dataset.acc === "leer") leerVoz(msg, acc);
    else if (acc.dataset.acc === "regenerar") regenerar();
    else if (acc.dataset.acc === "editar") {
      E.editando = +msg.dataset.id;
      $("ch-texto").value = msg._texto || ""; autoAlto(); $("ch-texto").focus();
      estado("Editando un mensaje: al enviar, se responde de nuevo desde ahí. Esc para cancelar.");
    }
  });
  // ------------------------------------------------------------ leer respuestas en voz alta
  // Tres motores a eleccion (panel del boton de altavoz en la cabecera):
  //   navegador  voz integrada del navegador/sistema. CPU, sin instalar nada, no toca el modelo de texto.
  //   kokoro     servicio "habla" (/v1/audio/speech). CPU, no toca el modelo de texto. Hay que tenerlo instalado.
  //   qwen       Qwen3-TTS (la del Estudio, con tus voces). Usa la tarjeta: descarga el modelo de texto un momento.
  const MOTORES = {
    navegador: "Navegador · CPU, sin instalar nada",
    kokoro: "Kokoro · CPU, servidor local",
    qwen: "Qwen3-TTS · tarjeta gráfica (descarga el modelo de texto)",
  };
  const VOZ = { corte: 0, audio: null, boton: null, etiqueta: "" };
  const lsGet = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
  const motorVoz = () => { const m = lsGet("chatVozMotor"); return MOTORES[m] ? m : "qwen"; };
  const vozDe = m => lsGet("chatVoz_" + m);
  function kokoroVoz() {
    let q = ""; try { q = JSON.parse(lsGet("questOpc") || "{}").voz || ""; } catch (e) {}
    return vozDe("kokoro") || q || "ef_dora";
  }
  function leerAuto() { return lsGet("chatLeerAuto") === "1"; }
  function pintarVozAuto() {
    const b = $("ch-voz"); if (!b) return;
    b.classList.toggle("prim", leerAuto()); b.classList.toggle("fantasma", !leerAuto());
    b.title = "Voz del chat: motor, voz y lectura automática" + (leerAuto() ? " (leyendo al terminar)" : "");
  }
  pintarVozAuto();
  if (window.speechSynthesis) speechSynthesis.getVoices();     // las voces del navegador cargan perezosas: se pide una vez al abrir

  function textoParaVoz(md) {
    return String(md || "")
      .replace(/```[\s\S]*?```/g, " (código omitido). ")
      .replace(/`([^`]*)`/g, "$1")
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/https?:\/\/\S+/g, "")
      .replace(/^[#>\-*+\s]+/gm, "")
      .replace(/[*_|~]/g, "")
      .replace(/[ \t]+\n/g, "\n").trim();
  }
  function trozosVoz(txt) {            // frases juntas hasta ~280 letras
    const frases = txt.split(/(?<=[.!?…:])\s+|\n+/).map(f => f.trim()).filter(Boolean);
    const out = []; let acc = "";
    for (const f of frases) {
      if (acc && (acc + " " + f).length > 280) { out.push(acc); acc = f; } else acc = acc ? acc + " " + f : f;
    }
    if (acc) out.push(acc);
    return out;
  }
  function pararVoz() {
    VOZ.corte++;
    if (VOZ.audio) { VOZ.audio.pause(); VOZ.audio = null; }
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (VOZ.boton) { VOZ.boton.textContent = VOZ.etiqueta || "🔊 Leer"; VOZ.boton = null; }
  }
  const sonar = a => new Promise(fin => { a.onended = a.onerror = a.onpause = fin; a.play().catch(fin); });

  // ---- motor: navegador
  function vocesNavegador() {
    const S = window.speechSynthesis;
    return S ? S.getVoices().filter(v => /^es/i.test(v.lang) && v.localService) : [];
  }
  function leerConNavegador(txt, corte, boton) {
    return new Promise(res => {
      const S = window.speechSynthesis;
      if (!S) { pararVoz(); aviso("Este navegador no trae voz integrada. Elige otro motor en el altavoz."); return res(); }
      const locales = vocesNavegador();
      const v = locales.find(x => x.voiceURI === vozDe("navegador")) || locales[0];
      if (!v) { pararVoz(); aviso("No hay voces locales en español en este navegador. Elige otro motor en el altavoz."); return res(); }
      S.cancel();
      const trozos = trozosVoz(txt);
      let i = 0;
      if (boton) boton.textContent = "⏹ Parar";
      const siguiente = () => {
        if (corte !== VOZ.corte) return res();
        if (i >= trozos.length) { pararVoz(); return res(); }
        const u = new SpeechSynthesisUtterance(trozos[i++]);
        u.voice = v; u.lang = v.lang;
        u.onend = siguiente;
        u.onerror = ev => {
          if (corte === VOZ.corte && ev.error !== "canceled" && ev.error !== "interrupted") { pararVoz(); aviso("La voz del navegador falló: " + ev.error); }
          res();
        };
        S.speak(u);
      };
      siguiente();
    });
  }

  // ---- motor: kokoro (servicio "habla")
  async function leerConKokoro(txt, corte, boton) {      // "ok" | "no" (no esta instalado) | "error"
    const voz = kokoroVoz(), trozos = trozosVoz(txt);
    const pedir = t => fetch("/v1/audio/speech", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: "kokoro", input: t, voice: voz, response_format: "mp3" }) })
      .then(async r => {
        if (!r.ok) { const j = await r.json().catch(() => ({})); throw new Error((j.error && j.error.message) || r.statusText); }
        return r.blob();
      });
    let sig = pedir(trozos[0]); sig.catch(() => {});
    for (let i = 0; i < trozos.length; i++) {
      const actual = sig;
      if (i + 1 < trozos.length) { sig = pedir(trozos[i + 1]); sig.catch(() => {}); }
      let blob;
      try { blob = await actual; }
      catch (e) {
        if (i === 0) return "no";
        if (corte === VOZ.corte) { pararVoz(); aviso("No pude leer en voz alta: " + e.message); }
        return "error";
      }
      if (corte !== VOZ.corte) return "ok";
      const a = new Audio(URL.createObjectURL(blob)); VOZ.audio = a;
      if (boton) boton.textContent = "⏹ Parar";
      await sonar(a);
      URL.revokeObjectURL(a.src);
      if (corte !== VOZ.corte) return "ok";
    }
    if (corte === VOZ.corte) pararVoz();
    return "ok";
  }

  // ---- motor: Qwen3-TTS (una sola llamada por respuesta: descarga el modelo de texto y lo vuelve a cargar)
  async function leerConQwen(txt, corte, boton) {
    let t = txt.replace(/\s*\n+\s*/g, " ");
    if (t.length > 2000) {
      t = t.slice(0, 2000);
      const p = Math.max(t.lastIndexOf(". "), t.lastIndexOf("? "), t.lastIndexOf("! "));
      if (p > 800) t = t.slice(0, p + 1);
      aviso("Respuesta larga: leo solo el comienzo (la voz Qwen es lenta).");
    }
    if (boton) boton.textContent = "⏳ Generando voz… (toca para cancelar)";
    let j;
    try {
      const r = await fetch("/api/voz/leer", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ texto: t, voz: vozDe("qwen") }) });
      j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || r.statusText);
    } catch (e) { if (corte === VOZ.corte) { pararVoz(); aviso("No pude generar la voz: " + e.message); } return; }
    if (corte !== VOZ.corte) return;
    const a = new Audio(j.url); VOZ.audio = a;
    if (boton) boton.textContent = "⏹ Parar";
    await sonar(a);
    if (corte === VOZ.corte) pararVoz();
  }

  async function hablar(txt, boton, auto) {
    const motor = motorVoz();
    if (auto && motor === "qwen") {                        // con Qwen cada respuesta descargaria el modelo de texto
      lsSet("chatLeerAuto", "0"); pintarVozAuto();
      aviso("La lectura automática solo va con motores de CPU (Navegador o Kokoro). Con Qwen usa 🔊 Leer en la respuesta que quieras.");
      return;
    }
    const corte = VOZ.corte;
    VOZ.boton = boton; VOZ.etiqueta = boton ? boton.textContent : "";
    if (boton) boton.textContent = "⏳ Preparando…";
    if (motor === "navegador") await leerConNavegador(txt, corte, boton);
    else if (motor === "kokoro") {
      if (await leerConKokoro(txt, corte, boton) === "no" && corte === VOZ.corte) {
        pararVoz(); aviso("Kokoro no está instalado: elige otro motor en el altavoz de la cabecera.");
      }
    } else await leerConQwen(txt, corte, boton);
  }
  async function leerVoz(msg, boton, auto) {
    const eraEste = VOZ.boton === boton;
    pararVoz();
    if (eraEste) return;                                   // segundo toque = parar / cancelar
    const txt = textoParaVoz([...msg.querySelectorAll(".pasos > .texto")].map(t => t._md || t.textContent).join("\n\n"));
    if (txt) await hablar(txt, boton, auto);
  }

  // ---- panel del altavoz: motor, voz, lectura automatica, probar
  async function opcionesVoz(motor) {                      // { opciones: [[valor, texto, grupo]], nota, ausente }
    if (motor === "navegador") {
      const S = window.speechSynthesis;
      if (!S) return { opciones: [], nota: "Este navegador no trae voz integrada.", ausente: true };
      if (!S.getVoices().length) await new Promise(r => { S.onvoiceschanged = r; setTimeout(r, 800); });
      const l = vocesNavegador();
      return { opciones: l.map(v => [v.voiceURI, `${v.name} (${v.lang})`, ""]), ausente: !l.length,
        nota: l.length ? "Corre en tu equipo, sin instalar nada. La calidad depende del sistema."
          : "No hay voces locales en español. En Linux instala speech-dispatcher + espeak-ng; en Windows, una voz en Configuración > Hora e idioma > Voz (o usa Kokoro o Qwen). Las voces \"Google\" de Chrome no se listan porque mandan el texto a internet." };
    }
    if (motor === "kokoro") {
      try {
        const r = await fetch("/v1/audio/voices"); if (!r.ok) throw new Error();
        const v = await r.json();
        const es = (v.voices || []).map(x => x.id).filter(x => /^e[fm]_/.test(x));
        if (!es.length) throw new Error();
        return { opciones: es.map(x => [x, x, ""]), nota: "Corre en la CPU: no descarga el modelo de texto." };
      } catch (e) {
        return { opciones: [], ausente: true, nota: "Kokoro (servicio \"habla\") no está instalado o no arrancó." };
      }
    }
    try {
      const v = await (await fetch("/api/voz/voces")).json();
      const o = [["", "(predeterminada)", ""]];
      (v.propias || []).forEach(p => o.push([p.nombre, p.nombre, "Tus voces"]));
      (v.predefinidas || []).forEach(p => o.push([p, p, "Predefinidas"]));
      return { opciones: o, ausente: !v.instalada,
        nota: v.instalada ? "Usa la tarjeta gráfica: descarga el modelo de texto un momento y lo vuelve a cargar. Con tus voces clonadas."
          : "Qwen3-TTS no está instalado." };
    } catch (e) { return { opciones: [], ausente: true, nota: "No pude leer la lista de voces." }; }
  }
  function htmlOpciones(o, actual) {
    let html = "", grupo = null;
    for (const [v, t, g] of o) {
      if (g !== grupo) { if (grupo) html += "</optgroup>"; if (g) html += `<optgroup label="${esc(g)}">`; grupo = g; }
      html += `<option value="${esc(v)}"${v === actual ? " selected" : ""}>${esc(t)}</option>`;
    }
    return html + (grupo ? "</optgroup>" : "");
  }
  function cerrarPanelVoz() { const p = $("ch-voz-panel"); if (p) p.remove(); }
  async function abrirPanelVoz() {
    if ($("ch-voz-panel")) { cerrarPanelVoz(); return; }
    const p = document.createElement("div"); p.id = "ch-voz-panel";
    p.style.cssText = "position:fixed;z-index:60;display:grid;gap:10px;padding:14px;font-size:13px;color:var(--texto);" +
      "background:var(--panel);border:1px solid var(--borde2);border-radius:var(--radio);box-shadow:var(--sombra)";
    p.innerHTML = `<b>Voz del chat</b>
      <label style="display:grid;gap:4px">Motor<select id="vp-motor" style="width:100%">${Object.entries(MOTORES).map(([k, t]) => `<option value="${k}">${esc(t)}</option>`).join("")}</select></label>
      <label style="display:grid;gap:4px">Voz<select id="vp-voz" style="width:100%"></select></label>
      <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="vp-auto"> Leer las respuestas al terminar</label>
      <p id="vp-nota" style="margin:0;color:var(--suave);line-height:1.4"></p>
      <button class="btn" id="vp-probar">🔊 Probar voz</button>`;
    document.body.appendChild(p);
    const r = $("ch-voz").getBoundingClientRect(), w = Math.min(330, innerWidth - 16);
    p.style.width = w + "px"; p.style.top = (r.bottom + 8) + "px";
    p.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + "px";
    setTimeout(() => document.addEventListener("click", function fuera(ev) {
      if (!p.isConnected) { document.removeEventListener("click", fuera); return; }
      if (!p.contains(ev.target) && !ev.target.closest("#ch-voz")) { p.remove(); document.removeEventListener("click", fuera); }
    }));

    let info = { ausente: false };
    async function pintarMotor() {
      const m = $("vp-motor").value;
      $("vp-voz").innerHTML = ""; $("vp-nota").textContent = "Cargando voces…";
      info = await opcionesVoz(m);
      if (!p.isConnected) return;
      $("vp-voz").innerHTML = htmlOpciones(info.opciones, vozDe(m));
      $("vp-voz").disabled = !info.opciones.length;
      $("vp-nota").textContent = info.nota || "";
      const sinAuto = m === "qwen";
      $("vp-auto").disabled = sinAuto;
      $("vp-auto").checked = !sinAuto && leerAuto();
      if (sinAuto && leerAuto()) { lsSet("chatLeerAuto", "0"); pintarVozAuto(); }
      $("vp-probar").disabled = !!info.ausente;
    }
    $("vp-motor").value = motorVoz();
    $("vp-motor").addEventListener("change", () => { pararVoz(); lsSet("chatVozMotor", $("vp-motor").value); pintarMotor(); });
    $("vp-voz").addEventListener("change", () => { pararVoz(); lsSet("chatVoz_" + $("vp-motor").value, $("vp-voz").value); });
    $("vp-auto").addEventListener("change", () => { lsSet("chatLeerAuto", $("vp-auto").checked ? "1" : "0"); pintarVozAuto(); });
    $("vp-probar").addEventListener("click", () => {
      const b = $("vp-probar"), eraEste = VOZ.boton === b;
      pararVoz();
      if (!eraEste) hablar("Hola, así suena esta voz.", b, false);
    });
    pintarMotor();
  }
  $("ch-voz").addEventListener("click", abrirPanelVoz);

  function copiar(txt) {
    return window.copiarTexto(txt);
  }

  // ------------------------------------------------------------ abrir / nuevo
  async function abrir(id) {
    if (E.ctrl) { try { E.ctrl.abort(); } catch (e) {} }
    let c;
    try { c = await api(`/api/chats/${id}`); } catch (e) { aviso("No pude abrir el chat: " + e.message); return; }
    E.chat = c; E.editando = null;
    try { localStorage.setItem("chatActual", id); } catch (e) {}
    pintarCabecera();
    cargarLista();
    if (c.generando) {
      const ultUser = Math.max(0, ...c.mensajes.filter(m => m.rol === "user").map(m => m.id));
      pintarHistorial(c.mensajes, ultUser);
      escuchar(fetch(`/api/chats/${id}/seguir?desde=0`), null);
    } else {
      pintarHistorial(c.mensajes);
      modoEnviar(false);
    }
  }
  async function nuevo() {
    const base = E.chat || {};
    try {
      // los chats nuevos empiezan con herramientas automaticas (se eligen segun cada pedido)
      const c = await api("/api/chats", { modelo: base.modelo || "auto", herramientas: ["auto"],
                                         pensar: base.pensar !== false, carpeta: base.carpeta || "" });   // automatico: lo decide el servidor (chatAutomatico)
      c.mensajes = [];
      E.chat = c; E.editando = null;
      pintarCabecera(); pintarVacio(); cargarLista(); lista(false);
      $("ch-texto").focus();
    } catch (e) { aviso("No pude crear el chat: " + e.message); }
  }

  // ------------------------------------------------------------ enviar y escuchar la respuesta
  function estado(t) { $("ch-estado").textContent = t || ""; }
  function modoEnviar(generando) {
    E.generando = generando;
    const b = $("ch-enviar");
    b.classList.toggle("parar", generando);
    b.innerHTML = generando ? ic("parar") : ic("enviar");
    b.title = generando ? "Detener" : "Enviar";
    b.disabled = !generando && !$("ch-texto").value.trim() && !E.adjuntos.length;
    if (!generando) estado("");
  }

  async function enviar() {
    if (E.generando) { detener(); return; }
    const texto = $("ch-texto").value.trim();
    if (!texto && !E.adjuntos.length) return;
    pararVoz();                                   // si estaba leyendo una respuesta, se calla al preguntar de nuevo
    if (!E.chat) await nuevo();
    const adjuntos = E.adjuntos.slice();
    $("ch-texto").value = ""; E.adjuntos = []; pintarAdjuntos(); autoAlto();
    if (cont().querySelector(".vacio")) cont().innerHTML = "";
    let resp;
    if (E.editando) {
      const id = E.editando; E.editando = null;
      const nodo = cont().querySelector(`.msg.tu[data-id="${id}"]`);
      if (nodo) { while (nodo.nextSibling) nodo.nextSibling.remove(); nodo.replaceWith(burbujaUsuario({ id, contenido: texto, extra: {} })); }
      resp = fetch(`/api/chats/${E.chat.id}/editar`, { method: "POST", headers: { "Content-Type": "application/json" },
                                                         body: JSON.stringify({ id, texto }) });
    } else {
      cont().appendChild(burbujaUsuario({ contenido: texto, extra: { adjuntos } }));
      resp = fetch(`/api/chats/${E.chat.id}/enviar`, { method: "POST", headers: { "Content-Type": "application/json" },
                                                        body: JSON.stringify({ texto, adjuntos }) });
    }
    alFinal(true);
    escuchar(resp, texto);
  }

  async function regenerar() {
    if (E.generando || !E.chat) return;
    const tus = cont().querySelectorAll(".msg.tu");
    const ult = tus[tus.length - 1];
    if (ult) while (ult.nextSibling) ult.nextSibling.remove();
    escuchar(fetch(`/api/chats/${E.chat.id}/regenerar`, { method: "POST" }), null);
  }

  async function escuchar(promesa, textoEnviado) {
    const cid = E.chat.id;
    const b = burbujaIA();
    cont().appendChild(b);
    const cargando = document.createElement("div");
    cargando.className = "aviso-chat"; cargando.innerHTML = `<span class="pensando-luz">Pensando…</span>`;
    b._pasos.appendChild(cargando);
    modoEnviar(true);
    E.eventoN = 0;
    let terminado = false, intentos = 0;
    while (!terminado) {
      try {
        const r = await promesa;
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          throw Object.assign(new Error(j.error || r.statusText), { fatal: true });
        }
        for await (const ev of leerSSE(r)) {
          if (!E.chat || E.chat.id !== cid) return;            // cambiaron de chat: la respuesta sigue en el servidor
          if (typeof ev.n === "number") E.eventoN = ev.n + 1;
          intentos = 0;
          if (cargando.isConnected && !["aviso", "latido"].includes(ev.t)) cargando.remove();
          procesar(b, ev, cargando);
          if (ev.t === "fin" || ev.t === "error") terminado = true;
        }
        terminado = true;
      } catch (e) {
        if (e.fatal || ++intentos > 20 || !E.chat || E.chat.id !== cid) {
          cargando.remove();
          b._pasos.insertAdjacentHTML("beforeend", `<div class="error-chat">${esc(e.message)}</div>`);
          terminado = true; break;
        }
        estado("Conexión cortada; reconectando…");
        await new Promise(ok => setTimeout(ok, 1500));
        promesa = fetch(`/api/chats/${cid}/seguir?desde=${E.eventoN}`);
      }
    }
    for (const t of b._pasos.querySelectorAll(".texto.cursor")) t.classList.remove("cursor");
    if (E.chat && E.chat.id === cid) {
      modoEnviar(false);
      await cargarLista();
      const fila = E.chats.find(c => c.id === cid);         // el titulo lo pone el servidor con el primer mensaje
      if (fila && E.chat.titulo !== fila.titulo) { E.chat.titulo = fila.titulo; $("ch-titulo").value = fila.titulo; }
    }
  }

  let tPintar = 0;
  function procesar(b, ev, cargando) {
    switch (ev.t) {
      case "titulo": {                                   // el modelo le puso nombre al chat nuevo
        if (E.chat) { E.chat.titulo = ev.titulo; $("ch-titulo").value = ev.titulo; }
        cargarLista();
        break;
      }
      case "aviso": {
        const t = String(ev.texto || "").replace(/\.\.\.$/, "…");
        if (cargando.isConnected) cargando.innerHTML = `<span class="pensando-luz">${esc(t.charAt(0).toUpperCase() + t.slice(1))}</span>`;
        estado(t);
        break;
      }
      case "pensando": {
        const r = pasoRazon(b, false);
        const txt = r.querySelector(".razon-txt");
        txt.textContent += ev.texto;
        r.querySelector("summary span").innerHTML = `<span class="pensando-luz">Pensando…</span>`;
        if (r.open) txt.scrollTop = txt.scrollHeight;
        break;
      }
      case "texto": {
        for (const s of b._pasos.querySelectorAll(".razon summary span .pensando-luz")) s.parentElement.textContent = "Razonamiento";
        const t = pasoTexto(b);
        t._md += ev.texto;
        t.classList.add("cursor");
        const ahora = performance.now();
        if (ahora - tPintar > 60) { tPintar = ahora; t.innerHTML = Markdown.render(t._md); alFinal(); }
        else clearTimeout(t._t), (t._t = setTimeout(() => { t.innerHTML = Markdown.render(t._md); alFinal(); }, 70));
        estado("");
        break;
      }
      case "herramienta":
        for (const t of b._pasos.querySelectorAll(".texto")) { t.classList.remove("cursor"); t.innerHTML = Markdown.render(t._md || ""); }
        for (const s of b._pasos.querySelectorAll(".razon summary span .pensando-luz")) s.parentElement.textContent = "Razonamiento";
        pasoHerramienta(b, ev.id, ev.nombre, ev.args);
        estado(`Usando ${ev.nombre}…`);
        alFinal();
        break;
      case "resultado":
        resultadoHerramienta(b, ev.id, ev.texto, ev.adjuntos);
        alFinal();
        break;
      case "aprobacion": {
        const a = document.createElement("div");
        a.className = "aprob"; a.id = "ap-" + ev.id;
        a.innerHTML = `<b>⚠ ${esc(ev.titulo)}</b><span class="ayuda">${esc(Diseno.t("permiso", "El modelo necesita tu permiso (también llegó al celular)."))}</span>`
          + `<pre>${esc(ev.mensaje)}</pre><div class="acc"><button class="btn prim" data-r="si">${esc(Diseno.t("permitir", "Permitir"))}</button>`
          + `<button class="btn peligro" data-r="no">${esc(Diseno.t("rechazar", "Rechazar"))}</button></div>`;
        a.addEventListener("click", async e => {
          const btn = e.target.closest("button[data-r]");
          if (!btn) return;
          a.querySelectorAll("button").forEach(x => (x.disabled = true));
          try { await api(`/api/aprobaciones/${ev.id}/${btn.dataset.r}`, {}); } catch (err) { aviso("No pude responder: " + err.message); }
        });
        b._pasos.appendChild(a);
        estado("Esperando tu permiso…");
        alFinal(true);
        break;
      }
      case "aprobada": case "rechazada": {
        const a = $("ap-" + ev.id);
        if (a) { a.classList.add("listo"); a.querySelector(".acc").innerHTML = `<span class="ayuda">${ev.t === "aprobada" ? "✓ Permitido" : ev.vencida ? "Nadie respondió: rechazado" : "✕ Rechazado"}</span>`; }
        break;
      }
      case "error":
        b._pasos.insertAdjacentHTML("beforeend", `<div class="error-chat">${esc(ev.texto)}</div>`);
        break;
      case "fin":
        for (const t of b._pasos.querySelectorAll(".texto")) { t.classList.remove("cursor"); t.innerHTML = Markdown.render(t._md || ""); }
        for (const s of b._pasos.querySelectorAll(".razon summary span .pensando-luz")) s.parentElement.textContent = "Razonamiento";
        pintarMeta(b, ev);
        alFinal();
        if (leerAuto() && !ev.detenido) leerVoz(b, b._meta.querySelector('[data-acc="leer"]'), true);
        break;
    }
  }

  async function detener() {
    if (!E.chat) return;
    try { await api(`/api/chats/${E.chat.id}/detener`, {}); } catch (e) {}
    estado("Deteniendo…");
  }

  // ------------------------------------------------------------ redactor y adjuntos
  const ta = $("ch-texto");
  if (matchMedia("(max-width: 760px)").matches) ta.placeholder = "Escribe un mensaje…";
  function autoAlto() { ta.style.height = "auto"; ta.style.height = Math.min(240, ta.scrollHeight) + "px"; modoEnviar(E.generando); }
  ta.addEventListener("input", autoAlto);
  ta.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(max-width: 760px)").matches) { e.preventDefault(); enviar(); }
    if (e.key === "Escape" && E.editando) { E.editando = null; ta.value = ""; autoAlto(); estado(""); }
  });
  $("ch-enviar").addEventListener("click", enviar);
  $("ch-archivo").addEventListener("change", e => { subir([...e.target.files]); e.target.value = ""; });
  ta.addEventListener("paste", e => {
    const archivos = [...(e.clipboardData || {}).files || []];
    if (archivos.length) { e.preventDefault(); subir(archivos); }
  });
  $("ch-mensajes").addEventListener("dragover", e => e.preventDefault());
  $("ch-mensajes").addEventListener("drop", e => { e.preventDefault(); subir([...e.dataTransfer.files]); });

  const RE_MEDIO = /\.(mp4|mkv|webm|mov|avi|m4v|flv|wmv|3gp|ts|mpeg|mpg|mp3|wav|ogg|flac|m4a|aac|opus|wma)$/i;
  async function subir(archivos) {
    for (const f of archivos) {
      if (/^(audio|video)\//.test(f.type) || RE_MEDIO.test(f.name)) {   // audio/video: crudo, sin pasar por base64
        if (f.size > 4e9) { aviso(`${f.name} es muy grande (máx. 4 GB)`); continue; }
        estado("Subiendo " + f.name + "…");
        try {
          const r = await fetch("/api/chat-adjuntos-medio?nombre=" + encodeURIComponent(f.name), { method: "POST", body: f });
          const d = await r.json();
          if (!r.ok) throw new Error(d.error || r.status);
          E.adjuntos.push(d);
        } catch (e) { aviso("No pude adjuntar " + f.name + ": " + e.message); }
        continue;
      }
      if (f.size > 15e6) { aviso(`${f.name} es muy grande (máx. 15 MB)`); continue; }
      estado("Subiendo " + f.name + "…");
      try {
        const datos = await new Promise((ok, mal) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = mal; r.readAsDataURL(f); });
        E.adjuntos.push(await api("/api/chat-adjuntos", { nombre: f.name, datos }));
      } catch (e) { aviso("No pude adjuntar " + f.name + ": " + e.message); }
    }
    estado(""); pintarAdjuntos(); modoEnviar(E.generando);
  }
  function pintarAdjuntos() {
    $("ch-adj").innerHTML = E.adjuntos.map((a, i) => `<span class="adj-chip">${ic(a.tipo === "imagen" ? "imagenes" : a.tipo === "video" ? "video" : a.tipo === "audio" ? "voz" : "archivo")}${esc(a.nombre)}<button data-quitar="${i}" title="Quitar">✕</button></span>`).join("");
  }
  $("ch-adj").addEventListener("click", e => {
    const b = e.target.closest("[data-quitar]");
    if (b) { E.adjuntos.splice(+b.dataset.quitar, 1); pintarAdjuntos(); modoEnviar(E.generando); }
  });

  // ------------------------------------------------------------ arranque
  let listo = false;
  async function alMostrar() {
    if (listo) { cargarLista(); return; }
    listo = true;
    await cargarOpciones();
    await cargarLista();
    let id = "";
    try { id = new URLSearchParams(location.search).get("chat") || localStorage.getItem("chatActual") || ""; } catch (e) {}   // /app?chat=ID abre ese
    if (id && E.chats.some(c => c.id === id)) abrir(id);
    else if (E.chats.length) abrir(E.chats[0].id);
    else nuevo();
  }

  function repintarVacio() { if (cont().querySelector(".vacio")) pintarVacio(); }      // al cambiar de diseno (disenos.js)
  window.Chat = { alMostrar, nuevo, lista, verArchivados, abrir, memoria, repintarVacio };
  if (document.querySelector("#v-chat.activa")) alMostrar();
})();
