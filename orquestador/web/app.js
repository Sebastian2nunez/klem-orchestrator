const escT = x => String(x == null ? "" : x).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const $ = id => document.getElementById(id);
const host = location.hostname || "localhost";
const PROTO = location.protocol === "https:" ? "https:" : "http:";
// Por HTTPS (Tailscale, fuera de la casa) cada servicio va en su propio puerto seguro: ver la parte "tailscale" de linux/instalar-extras.sh o windows/instalar-extras.cmd
const URLS = PROTO === "https:"
  ? { openwebui: `https://${host}:8443/`, imagenes: `https://${host}:10000/`, sistema: "/panel", entrenar: `http://${host}:4990/` }
  : { openwebui: `http://${host}:3000/`, imagenes: `http://${host}:8188/`, sistema: "/panel", entrenar: `http://${host}:4990/` };
// El chat ahora es propio (web/chat.js). Open WebUI sigue disponible como servicio opcional (Control > Servicios).
const SERV = { imagenes: "comfyui", entrenar: "loralab" };
let EST = null, actual = "chat", iniciando = {};

function mostrar(v) {
  actual = v;
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("activa", t.dataset.v === v));
  document.querySelectorAll(".vista").forEach(x => x.classList.toggle("activa", x.id === "v-" + v));
  try { localStorage.setItem("pestana", v); } catch (e) {}
  if (v === "sistema" && !$("f-sistema").src) $("f-sistema").src = URLS.sistema;
  cerrarHoja();
  if (v === "imagenes" && EST && !EST.servicios.comfyui && !iniciando.comfyui) iniciar("comfyui");
  if (v === "galeria") galeria(false);
  if (v === "proyectos") proyectos();
  if (v === "quest") qIniciar();
  if (v === "trabajos") { AVI = null; OPC = null; pintarTrabajos(); cargarCola(); cargarEncargos(); }
  if (v === "estudio") cargarSeries();
  if (v === "chat" && window.Chat) Chat.alMostrar();
  pintar();
}

// ---------------------------------------------------------------- tema y hoja "Mas" (celular)
function cambiarTema() {
  const r = document.documentElement;
  const oscuroAhora = r.dataset.tema ? r.dataset.tema === "oscuro" : !matchMedia("(prefers-color-scheme: light)").matches;
  r.dataset.tema = oscuroAhora ? "claro" : "oscuro";
  try { localStorage.setItem("tema", r.dataset.tema); } catch (e) {}
  const f = $("f-sistema");
  if (f && f.contentDocument) try { f.contentDocument.documentElement.dataset.tema = r.dataset.tema; } catch (e) {}
}
function abrirHoja() { $("hoja").classList.remove("oculto"); }
function cerrarHoja() { $("hoja").classList.add("oculto"); }
document.querySelectorAll(".tab[data-v]").forEach(t => t.onclick = () => mostrar(t.dataset.v));

async function iniciar(nombre) {
  iniciando[nombre] = Date.now();
  pintar();
  try {
    await fetch("/api/servicio", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre, accion: "iniciar", abrir: false }) });
  } catch (e) {}
}

async function subirImagen(archivo) {
  const fd = new FormData();
  fd.append("image", archivo, "estudio_" + Date.now() + "_" + archivo.name.replace(/[^\w.]/g, "_"));
  fd.append("type", "input");
  fd.append("overwrite", "true");
  const r = await fetch("/comfy/upload/image", { method: "POST", body: fd });
  if (!r.ok) throw new Error("no pude subir la imagen");
  const j = await r.json();
  return (j.subfolder ? j.subfolder + "/" : "") + j.name;
}

const CALIDADES_VIDEO = {
  h3: [["rapida", "Rápida (960x544)"], ["normal", "Normal (1344x768)", true], ["alta", "Alta (1344x768 en una pasada, lenta)"]],
  wan: [["rapida", "Rápida (832x480)", true], ["media", "Media (960x544)"], ["alta", "Alta (1280x704, lenta)"]],
};
function motorVideo() {
  const m = $("e-vmotor").value;
  $("e-vcal").innerHTML = CALIDADES_VIDEO[m].map(([v, t, sel]) => `<option value="${v}"${sel ? " selected" : ""}>${t}</option>`).join("");
  $("e-vopwan").style.display = m === "wan" ? "" : "none";
  $("e-vescl").style.display = m === "h3" ? "" : "none";
  $("e-vvoz").style.display = m === "h3" ? "" : "none";
  $("e-vh3extra").style.display = m === "h3" ? "" : "none";
  $("e-vprefl").style.display = m === "h3" ? "" : "none";
  document.querySelectorAll("#e-vseg .soloh3").forEach(o => { o.hidden = m !== "h3"; });
  if (m !== "h3" && +$("e-vseg").value > 5) $("e-vseg").value = "5";
}
document.addEventListener("DOMContentLoaded", motorVideo);
if (document.readyState !== "loading") motorVideo();

async function cargarLorasH3() {
  const caja = $("e-vloras");
  try {
    const j = await (await fetch("/api/h3/loras")).json();
    const extra = j.loras.filter(n => !/vr180|swap/i.test(n));
    caja.innerHTML = extra.length
      ? "<p class='ayuda'>LoRAs extra (la del VR180 y la de cambio de personaje se ponen solas):</p>" + extra.map((n, i) =>
        `<div class="fila"><label style="flex-direction:row;align-items:center;gap:6px;flex:2"><input type="checkbox" class="e-vlora" data-n="${n}"> ${n.split("/").pop().replace(".safetensors", "")}</label>`
        + `<label style="flex:1">Fuerza<select class="e-vlfz" data-n="${n}">${[0.4, 0.6, 0.8, 1].map(f => `<option${f === (/motion/i.test(n) ? 0.6 : 1) ? " selected" : ""}>${f}</option>`).join("")}</select></label></div>`).join("")
      : "<p class='ayuda'>No hay LoRAs extra. Se instalan con la parte <b>loras-h3</b> (linux/instalar-extras.sh, o windows\\instalar-extras.cmd).</p>";
  } catch (e) { caja.innerHTML = "<p class='ayuda'>No pude leer las LoRAs.</p>"; }
}
document.addEventListener("DOMContentLoaded", cargarLorasH3);
if (document.readyState !== "loading") cargarLorasH3();

function leerComoDataURL(archivo) {
  return new Promise((ok, mal) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = mal; r.readAsDataURL(archivo); });
}

async function crearEstudio(tipo, extra) {
  extra = extra || {};
  if (extra.borrador && $("e-vmotor").value !== "h3") { alert("El borrador rápido es solo con MiniMax H3."); return; }
  if (extra.borrador && +$("e-vseg").value > 15) { alert("El borrador es para videos de hasta 15 s."); return; }
  let imagen = "", orientacion = "", imagen_b64 = "";
  const motor = tipo === "video" ? $("e-vmotor").value : "";
  if (tipo === "video" && $("e-vimg").files.length) {
    try {
      const bmp = await createImageBitmap($("e-vimg").files[0]);
      orientacion = bmp.height > bmp.width * 1.1 ? "vertical" : bmp.height > bmp.width * 0.9 ? "cuadrada" : "horizontal";
    } catch (e) {}
    if (motor === "h3") { try { imagen_b64 = await leerComoDataURL($("e-vimg").files[0]); } catch (e) {} }
    else try { imagen = await subirImagen($("e-vimg").files[0]); }
    catch (e) { alert("No pude subir la imagen. ¿Esta ComfyUI encendido? (pestana Imagenes)"); return; }
  }
  let video_b64 = "", video_nombre = "", loras = [];
  if (motor === "h3") {
    if ($("e-vvid").files.length) {
      if (!$("e-vimg").files.length) { alert("Para cambiar un personaje sube tambien su imagen en 'Imagen inicial'."); return; }
      if ($("e-vvid").files[0].size > 200e6) { alert("El video es muy pesado (maximo ~200 MB). Recortalo a unos segundos."); return; }
      video_b64 = await leerComoDataURL($("e-vvid").files[0]); video_nombre = $("e-vvid").files[0].name;
    }
    document.querySelectorAll(".e-vlora:checked").forEach(c => loras.push({ nombre: c.dataset.n,
      fuerza: +document.querySelector(`.e-vlfz[data-n="${c.dataset.n}"]`).value }));
  }
  const d = tipo === "video"
    ? { prompt: $("e-vprompt").value.trim() || (video_b64 ? " " : ""), video_b64, video_nombre, loras,
        vr180: motor === "h3" && $("e-vvr").checked, reemplazar: $("e-vquien").value.trim(), segundos: +$("e-vseg").value, calidad: $("e-vcal").value,
        turbo: $("e-vturbo").checked, escalar: $("e-vesc").checked, imagen, orientacion, motor, imagen_b64,
        escenas: motor === "h3" ? $("e-vesc2").value : "",
        voz_personajes: motor === "h3" ? $("e-vvper").value : "", narracion: motor === "h3" ? $("e-vnar").value.trim() : "",
        voz_narrador: $("e-vvnar").value, volumen_fondo: +$("e-vvol").value, pasos_refinado: +$("e-vpref").value }
    : { estilo: $("e-mest").value.trim(), letra: $("e-mlet").value, segundos: +$("e-mseg").value, idioma: $("e-midi").value,
        bpm: +$("e-mbpm").value, tonalidad: $("e-mton").value };
  if (!(d.prompt || d.estilo)) { alert("Escribe primero que quieres generar (con imagen: describe como se mueve)."); return; }
  Object.assign(d, extra);
  if ($("e-noche").checked) { await aCola(tipo, d); return; }
  try { await fetch("/api/estudio/" + tipo, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) }); } catch (e) {}
  refrescar();
}

async function remasterizar(ruta, vr180, titulo) {
  const d = { motor: "h3", remasterizar: ruta, vr180: !!vr180, titulo: (titulo || "").slice(0, 120), prompt: " ",
              pasos_refinado: +(($("e-vpref") || {}).value || 3) };
  if ($("e-noche") && $("e-noche").checked) { await aCola("video", d, "Remasterizar: " + (titulo || ruta).slice(0, 80)); return; }
  try {
    const r = await fetch("/api/estudio/video", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) });
    if (!r.ok) throw new Error(await r.text());
    aviso("✨ Remasterizando (sale en el Estudio)");
  } catch (e) { alert("No pude remasterizar: " + e.message); }
  document.querySelectorAll(".visor").forEach(v => v.remove());
  refrescar();
}

async function cargarVoces() {
  try {
    const v = await (await fetch("/api/voz/voces")).json();
    const sel = $("e-zvoz"), antes = sel.value;
    sel.innerHTML = (v.propias.length ? `<optgroup label="Tus voces">${v.propias.map(p => `<option value="${p.nombre}">${p.nombre}${p.descripcion && p.descripcion !== "clonada" ? " (creada)" : ""}</option>`).join("")}</optgroup>` : "")
      + `<optgroup label="Predefinidas">${v.predefinidas.map(p => `<option>${p}</option>`).join("")}</optgroup>`
      + `<optgroup label="Otra"><option value="descrita">Voz descrita (escribe como es en Tono)</option></optgroup>`;
    if (antes) sel.value = antes;
    const propias = v.propias.map(p => `<option value="${p.nombre}">${p.nombre}</option>`).join("");
    $("e-vvlista").textContent = v.propias.length ? "Tus voces: " + v.propias.map(p => p.nombre).join(", ")
      : "Todavia no tienes voces guardadas: clona o crea una en la tarjeta de Voz.";
    const vn = $("e-vvnar"), vna = vn.value;
    vn.innerHTML = (propias ? `<optgroup label="Tus voces">${propias}</optgroup>` : "") + `<optgroup label="Predefinidas">${v.predefinidas.map(p => `<option>${p}</option>`).join("")}</optgroup>`;
    if (vna) vn.value = vna;
    if (!v.instalada) $("e-vozaviso").innerHTML = "⚠️ La voz no esta instalada: instala la parte <b>voz</b> (linux/instalar-multimedia.sh, o windows\\instalar-extras.cmd).";
  } catch (e) {}
}
document.addEventListener("DOMContentLoaded", cargarVoces);
if (document.readyState !== "loading") cargarVoces();

async function postEstudio(datos) {
  if ($("e-noche").checked && !datos.accion) { await aCola("voz", datos); return { ok: true }; }
  const r = await fetch("/api/estudio/voz", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) });
  refrescar();
  return r;
}
async function crearVoz() {
  const texto = $("e-ztexto").value.trim();
  if (!texto) { alert("Escribe el texto que quieres que diga."); return; }
  await postEstudio({ texto, voz: $("e-zvoz").value, idioma: $("e-zidi").value, estilo: $("e-zest").value.trim() });
}
async function subirVoz() {
  const nombre = $("e-znom").value.trim(), f = $("e-zarch").files[0];
  if (!nombre || !f) { alert("Pon un nombre y elige el audio."); return; }
  const audio_b64 = await leerComoDataURL(f);
  const r = await fetch("/api/voz/subir", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nombre, audio_b64, texto: $("e-zref").value.trim() }) });
  const j = await r.json();
  if (!r.ok) { alert(j.error || "No pude guardar la voz"); return; }
  alert("Voz '" + j.nombre + "' guardada. Ya puedes elegirla en la lista.");
  await cargarVoces();
  $("e-zvoz").value = j.nombre;
}
async function disenarVoz() {
  const nombre = $("e-dnom").value.trim(), descripcion = $("e-ddesc").value.trim();
  if (!nombre || !descripcion) { alert("Pon un nombre y describe la voz."); return; }
  await postEstudio({ accion: "disenar", nombre, descripcion, idioma: $("e-zidi").value });
  setTimeout(cargarVoces, 60000);
}

let firmaEstudio = "";
function pintarEstudio(lista) {
  const firma = JSON.stringify(lista.map(t => [t.id, t.estado, t.mensaje, t.archivos.length]));
  if (firma === firmaEstudio) return;
  firmaEstudio = firma;
  if (lista.some(t => t.tipo === "voz" && t.estado === "listo")) cargarVoces();
  if (!lista.length) return;
  const esc = x => String(x || "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  $("e-lista").innerHTML = lista.map(t => {
    const medios = t.archivos.map(a => /\.(mp4|webm)$/i.test(a.nombre)
      ? `<video controls loop playsinline src="${a.url}"></video><a href="${a.url}" download="${esc(a.nombre)}">Descargar ${esc(a.nombre)}</a>`
        + (a.remaster ? `<button onclick="remasterizar('${esc(a.remaster)}', ${t.vr180 ? "true" : "false"}, '${esc(t.texto.replace(/^\[H3 borrador\] /, "")).replace(/'/g, "")}')">✨ Remasterizar este</button>` : "")
      : `<audio controls src="${a.url}"></audio><a href="${a.url}" download="${esc(a.nombre)}">Descargar ${esc(a.nombre)}</a>`).join("");
    const icono = t.tipo === "video" ? "🎬" : t.tipo === "voz" ? "🗣️" : "🎵";
    return `<div class="trabajo"><div>${icono} <b>${esc(t.texto)}</b></div>
            <div class="est">${esc(t.hora)} · ${esc(t.estado)}${t.mensaje ? " · " + esc(t.mensaje) : ""}</div>${medios}`
            + ((t.estado === "trabajando" || t.estado === "en cola") && t.tipo !== "voz"
               ? `<button class="peligro" onclick="detenerEstudio('${esc(t.id)}')">⏹ Detener</button>` : "") + `</div>`;
  }).join("");
}

async function prepararEntreno() {
  iniciando.loralab = Date.now();
  pintar();
  try {
    const r = await (await fetch("/api/entrenar/preparar", { method: "POST" })).json();
    if (!r.ok) { delete iniciando.loralab; alert(r.resultado); pintar(); }
  } catch (e) {}
}

async function cambiarModo(modo) {
  modo = modo || "ia";
  const b = $(modo === "juego" ? "b-juego" : "b-modo");
  const activar = !(EST && EST.modo === modo);
  const avisos = {
    ia: "Modo IA: cierra Discord, Steam y Spotify, apaga el compositor y pone el perfil de rendimiento para dejarle recursos a la IA.\nTu navegador no se cierra. ¿Seguir?",
    juego: "Modo juego: descarga el modelo y apaga ComfyUI, voz y video para dejarle toda la tarjeta al juego.\nLa IA no cargará nada hasta que salgas del modo. ¿Seguir?",
  };
  if (activar && !confirm(avisos[modo])) return;
  b.disabled = true; b.textContent = activar ? "Liberando…" : "Restaurando…";
  try {
    const r = await fetch("/api/modo", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ modo: activar ? modo : "normal" }) });
    const j = await r.json();
    if (activar && j.liberado !== undefined) b.title = `Liberó ${j.liberado} MiB de VRAM`;
    if (activar && j.avisos && j.avisos.length) alert(j.avisos.join("\n"));
  } catch (e) {}
  b.disabled = false;
  refrescar();
}

async function apagarTodo() {
  if (!confirm("¿Apagar el modelo, los servicios (ComfyUI, voz...) y el orquestador? La tarjeta queda libre.")) return;
  document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;width:100%;color:var(--suave)">Apagando todo...</div>';
  try { await fetch("/api/apagar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ todo: true }) }); } catch (e) {}
  setTimeout(() => document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;width:100%;color:var(--suave)">Todo apagado. Puedes cerrar esta ventana.</div>', 800);
}

function medidor(tubo, num, usadoGB, totalGB) {
  if (!totalGB) { $(num).textContent = "—"; return; }
  const p = Math.min(100, usadoGB / totalGB * 100);
  $(tubo).firstElementChild.style.width = p + "%";
  $(tubo).classList.toggle("alto", p > 92);
  $(num).textContent = `${usadoGB.toFixed(1)}/${Math.round(totalGB)}G`;
}

async function cambiarNgram() {
  if (!EST || !EST.modelo) return;
  const activo = !EST.modelo.ngram;
  $("b-ngram").textContent = "Ngram: recargando…";
  try {
    await fetch("/api/ngram", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ activo }) });
  } catch (e) {}
  setTimeout(refrescar, 1500);
}

// ---------------------------------------------------------------- Galeria
let GAL = { tipo: "", q: "", items: [], total: 0, sel: false, elegidos: new Set(), ultimo: -1, prop: {} }, galTimer = null;
// Proporcion real de cada miniatura (ancho/alto): el mosaico arma filas justificadas con ella. Se recuerda para no saltar al recargar.
function propGal(el, i, w, h) {
  if (!w || !h) return;
  const r = Math.max(.4, Math.min(2.6, w / h)).toFixed(3), it = GAL.items[i];
  if (it) GAL.prop[claveGal(it)] = r;
  el.closest(".gal-item").style.setProperty("--r", r);
}
async function galeria(mas) {
  if (!mas) GAL.items = [];
  const p = new URLSearchParams({ tipo: GAL.tipo, q: GAL.q, desde: GAL.items.length, cuantos: 60, dias: ($("g-dias") || {}).value || 0 });
  try {
    const j = await (await fetch("/api/galeria?" + p)).json();
    GAL.items = GAL.items.concat(j.items); GAL.total = j.total;
  } catch (e) {}
  const esc = x => String(x || "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const ico = n => `<svg class="i"><use href="#${n}"/></svg>`;
  $("g-grilla").innerHTML = GAL.items.length ? GAL.items.map((it, i) => `<div class="gal-item${GAL.elegidos.has(claveGal(it)) ? " elegido" : ""}${
    it.tipo === "imagen" || it.tipo === "video" ? "" : " sin-vista"}" style="--r:${GAL.prop[claveGal(it)] || 1}" onclick="clicGaleria(event, ${i})" oncontextmenu="return mantenerGaleria(event, ${i})"><span class="marca">✓</span>${
    it.tipo === "imagen" ? `<img loading="lazy" src="${it.url}?mini=1" alt="" onload="propGal(this, ${i}, this.naturalWidth, this.naturalHeight)">`
    : it.tipo === "video" ? `<video preload="metadata" muted src="${it.url}#t=0.5" onloadedmetadata="propGal(this, ${i}, this.videoWidth, this.videoHeight)"></video><span class="tipo">${ico("i-video")}</span>`
    : `<div class="audio">${ico(it.tipo === "3d" ? "i-cubo" : "i-musica")}</div>`
  }<span class="tag">${esc(it.texto || it.nombre)}</span></div>`).join("")
    : '<p class="ayuda">Todavia no hay nada generado (o no encuentro las carpetas de salida).</p>';
  $("g-mas").style.display = GAL.items.length < GAL.total ? "" : "none";
  contarSeleccion();
}
// Seleccion multiple: "Seleccionar" (o mantener apretado / clic derecho) y tocar varios; Shift+clic elige un rango.
const claveGal = it => it.raiz + "/" + it.ruta;
function modoSeleccion(on) {
  GAL.sel = on; GAL.ultimo = -1;
  if (!on) GAL.elegidos.clear();
  document.querySelector(".galeria").classList.toggle("seleccionando", on);
  $("g-sel").classList.toggle("activa", on);
  document.querySelectorAll("#g-grilla .gal-item.elegido").forEach(e => e.classList.remove("elegido"));
  contarSeleccion();
}
function contarSeleccion() {
  $("g-acciones").hidden = !GAL.sel;
  const n = GAL.elegidos.size;
  $("g-cuenta").textContent = n === 1 ? "1 seleccionado" : n + " seleccionados";
}
function elegirGal(i, si) {
  const it = GAL.items[i], el = $("g-grilla").children[i];
  if (si) GAL.elegidos.add(claveGal(it)); else GAL.elegidos.delete(claveGal(it));
  if (el) el.classList.toggle("elegido", si);
}
function clicGaleria(ev, i) {
  if (!GAL.sel) return verGaleria(i);
  const si = !GAL.elegidos.has(claveGal(GAL.items[i]));
  if (ev.shiftKey && GAL.ultimo >= 0) {
    for (let k = Math.min(GAL.ultimo, i); k <= Math.max(GAL.ultimo, i); k++) elegirGal(k, true);
  } else elegirGal(i, si);
  GAL.ultimo = i; contarSeleccion();
}
function mantenerGaleria(ev, i) {
  ev.preventDefault();
  if (!GAL.sel) modoSeleccion(true);
  clicGaleria({}, i);
  return false;
}
function selTodos() { GAL.items.forEach((_, i) => elegirGal(i, true)); contarSeleccion(); }
function selNinguno() { GAL.items.forEach((_, i) => elegirGal(i, false)); contarSeleccion(); }
async function borrarSeleccion() {
  const items = GAL.items.filter(it => GAL.elegidos.has(claveGal(it))).map(it => ({ raiz: it.raiz, ruta: it.ruta }));
  if (!items.length) { aviso("No hay nada seleccionado"); return; }
  if (!confirm(`¿Mover a la papelera ${items.length === 1 ? "1 archivo" : items.length + " archivos"}?`)) return;
  try {
    const r = await fetch("/api/galeria/borrar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items }) });
    const j = await r.json();
    aviso(r.ok ? `${j.movidos} movido${j.movidos === 1 ? "" : "s"} a la papelera (_papelera en su carpeta)` +
                 (j.fallidos.length ? `; ${j.fallidos.length} ya no estaban` : "") : "No se pudo borrar");
  } catch (e) { aviso("No se pudo borrar: " + e.message); }
  modoSeleccion(false); galeria(false);
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && GAL.sel && !document.querySelector(".visor")) modoSeleccion(false); });
document.querySelectorAll(".gal-barra button[data-g]").forEach(b => b.onclick = () => {
  document.querySelectorAll(".gal-barra button[data-g]").forEach(x => x.classList.toggle("activa", x === b));
  GAL.tipo = b.dataset.g; galeria(false);
});
$("g-buscar").oninput = () => { clearTimeout(galTimer); galTimer = setTimeout(() => { GAL.q = $("g-buscar").value.trim(); galeria(false); }, 350); };
async function verGaleria(i) {
  const it = GAL.items[i];
  document.querySelectorAll(".visor").forEach(v => v.remove());
  const d = document.createElement("div"); d.className = "visor"; d.dataset.i = i;
  const media = it.tipo === "imagen" ? `<img src="${it.url}">` : it.tipo === "video" ? `<video controls autoplay playsinline src="${it.url}"></video>`
              : `<audio controls autoplay src="${it.url}"></audio>`;
  d.innerHTML = `${media}<div class="info" id="g-info">${(it.texto || "Buscando el prompt…").replace(/</g, "&lt;")}</div>
    <div class="botones"><a href="${it.url}" download="${it.nombre}"><button>Descargar</button></a>
    <button onclick="copiarPrompt()">Copiar prompt</button>${it.tipo === "video" || it.tipo === "imagen" ? '<button onclick="usarPrompt()">Usar en video</button>' : ""}
    ${it.tipo === "video" ? `<button onclick="mejorarVideo(${i})" title="SeedVR2: mas nitidez y detalle, y lo agranda (tarda varios minutos)">Mejorar nitidez</button>` : ""}
    <button class="peligro" onclick="borrarGaleria(${i})">Borrar</button>
    <button onclick="this.closest('.visor').remove()">Cerrar</button></div>
    <span class="cuenta-visor">${i + 1} / ${GAL.total}</span>
    ${i > 0 ? '<button class="flecha izq" title="Anterior (←)" onclick="pasarVisor(-1)"><svg class="i"><use href="#i-izq"/></svg></button>' : ""}
    ${i < GAL.items.length - 1 || GAL.items.length < GAL.total ? '<button class="flecha der" title="Siguiente (→)" onclick="pasarVisor(1)"><svg class="i"><use href="#i-der"/></svg></button>' : ""}`;
  d.onclick = e => { if (e.target === d) d.remove(); };
  document.body.appendChild(d);
  if (!it.texto || (it.raiz === "h3" && it.tipo === "video")) {
    try {
      const j = await (await fetch(`/api/galeria/info?raiz=${it.raiz}&ruta=${encodeURIComponent(it.ruta)}`)).json();
      it.texto = it.texto || j.texto || "";
      if (j.borrador) {
        const b = document.createElement("button");
        b.textContent = "Remasterizar";
        b.onclick = () => remasterizar(it.ruta, /_180_LR/i.test(it.nombre), (it.texto || it.nombre).slice(0, 100));
        const bot = d.querySelector(".botones"); bot && bot.prepend(b);
      }
    } catch (e) {}
    const inf = d.querySelector(".info"); if (inf) inf.textContent = it.texto || `(sin prompt guardado) ${it.nombre}`;
  }
}
async function pasarVisor(paso) {
  const v = document.querySelector(".visor"); if (!v || v.dataset.i === undefined) return;
  const n = +v.dataset.i + paso;
  if (n < 0) return;
  if (n >= GAL.items.length) { if (GAL.items.length >= GAL.total) return; await galeria(true); }
  if (GAL.items[n]) verGaleria(n);
}
document.addEventListener("keydown", e => {
  if (!document.querySelector(".visor[data-i]") || /INPUT|TEXTAREA|SELECT/.test((e.target || {}).tagName)) return;
  if (e.key === "ArrowLeft") pasarVisor(-1);
  else if (e.key === "ArrowRight") pasarVisor(1);
  else if (e.key === "Escape") document.querySelectorAll(".visor").forEach(v => v.remove());
});
async function mejorarVideo(i) {
  const it = GAL.items[i];
  const res = prompt("Resolucion final (lado corto): 720, 1080 o 1440.\nCon tu tarjeta, 1080 tarda varios minutos por cada 5 s de video.", "1080");
  if (!res) return;
  document.querySelectorAll(".visor").forEach(v => v.remove());
  try {
    const r = await fetch("/api/medios/mejorar_video", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raiz: it.raiz, ruta: it.ruta, resolucion: res.trim() }) });
    if (!r.ok) throw new Error(await r.text());
    const tid = (await r.json()).trabajo;
    aviso("🔍 Mejorando " + it.nombre + "… (el avance queda abajo a la derecha)");
    const chip = document.createElement("div");           // avance en vivo y boton Detener
    chip.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:50;max-width:min(92vw,420px);padding:10px 14px;" +
      "border-radius:12px;background:var(--panel);color:var(--texto);border:1px solid var(--borde2);font-size:14px;box-shadow:var(--sombra)";
    const txt = document.createElement("span"); txt.textContent = "🔍 " + it.nombre + ": empezando…";
    const bDet = document.createElement("button"); bDet.textContent = "⏹ Detener"; bDet.className = "btn peligro";
    bDet.style.marginLeft = "10px";
    bDet.onclick = async () => {
      if (!confirm("¿Detener la mejora? Lo hecho hasta ahora se pierde.")) return;
      bDet.disabled = true; txt.textContent = "Deteniendo…";
      await fetch("/api/medios/cancelar", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    };
    chip.append(txt, bDet);
    document.body.appendChild(chip);
    while (true) {
      await new Promise(ok => setTimeout(ok, 5000));
      let t = {};
      try { t = await (await fetch("/api/medios/trabajo/" + tid)).json(); } catch (e) { continue; }
      if (t.aviso && !bDet.disabled) txt.textContent = "🔍 " + t.aviso;
      if (t.estado !== "trabajando") setTimeout(() => chip.remove(), 1500);
      if (t.estado === "listo") { aviso("✅ " + ((t.resultado || {}).texto || "Video mejorado") + " (esta en la Galeria)"); galeria(false); break; }
      if (t.estado === "error") { if (/detenido/.test(t.error || "")) aviso("⏹ Mejora detenida"); else alert("No se pudo mejorar: " + t.error); break; }
    }
  } catch (e) { alert("No se pudo mejorar: " + e.message); }
}
async function detenerEstudio(id) {
  if (!confirm("¿Detener este trabajo? Lo hecho hasta ahora se pierde.")) return;
  try {
    const r = await (await fetch("/api/estudio/trabajo/" + id + "/detener", { method: "POST" })).json();
    aviso(r.ok ? "⏹ Deteniendo…" : (r.mensaje || "No se pudo detener"));
  } catch (e) { alert("No se pudo detener (¿reiniciaste el orquestador?): " + e.message); }
  firmaEstudio = ""; refrescar();
}
async function borrarGaleria(i) {
  const it = GAL.items[i];
  if (!confirm("¿Mover a la papelera " + it.nombre + "?")) return;
  const r = await fetch("/api/galeria/borrar", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ raiz: it.raiz, ruta: it.ruta }) });
  document.querySelectorAll(".visor").forEach(v => v.remove());
  aviso(r.ok ? "Movido a la papelera (_papelera en su carpeta)" : "No se pudo borrar"); galeria(false);
}
function copiarPrompt() { const t = ($("g-info") || {}).textContent || ""; window.copiarTexto(t).then(ok => aviso(ok ? "Prompt copiado" : "No pude copiar")); }
function usarPrompt() {
  const t = ($("g-info") || {}).textContent || "";
  document.querySelectorAll(".visor").forEach(v => v.remove());
  $("e-vprompt").value = t.replace(/^\[H3\]\s*/, ""); mostrar("estudio"); aviso("Prompt puesto en la tarjeta de video");
}

// ---------------------------------------------------------------- Control (celular)
let MODELOS = [], avisosOn = false, estadosPrevios = {};
try { avisosOn = localStorage.getItem("avisos") === "1"; } catch (e) {}
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
async function cargarModelos() {
  try {
    const c = await (await fetch("/api/config")).json();
    MODELOS = c.modelos || [];
    $("k-sel").innerHTML = MODELOS.map(m => `<option value="${m.id}">${m.nombre}</option>`).join("");
    if (EST && EST.modelo) $("k-sel").value = EST.modelo.id;
  } catch (e) {}
}
// ---------------------------------------------------------------- Control por voz (servicios/oido.py, parte 19)
let OIDO = null;
async function cargarOido() {
  try {
    OIDO = await (await fetch("/api/oido")).json();
    const c = await (await fetch("/api/config")).json();
    const roles = Object.keys(c.roles || {}).sort((a, b) => (b === "rapido") - (a === "rapido"));
    $("o-modelo").innerHTML = roles.map(r => `<option value="${r}">Rol: ${r}${r === "rapido" ? " (recomendado)" : ""}</option>`).join("")
      + '<option value="auto">Automático (elige el rol)</option>'
      + (c.modelos || []).map(m => `<option value="${m.id}">${m.nombre}</option>`).join("");
    $("o-modelo").value = OIDO.modelo;
    $("o-motor").value = OIDO.motor;
    $("o-seguir").value = String(OIDO.seguirEscuchando ?? 8);
    $("o-pausa").value = String(OIDO.pausaFin ?? 1.2);
    $("o-interrumpir").value = OIDO.interrumpir === false ? "no" : "si";
    $("o-vocab").value = OIDO.vocabulario || "";
    pintarVocesOido();
  } catch (e) {}
}
function pintarVocesOido() {
  const q = OIDO.motor === "qwen", grupo = (t, vs) => vs.length ? `<optgroup label="${t}">` + vs.map(v => `<option value="${v}">${v}</option>`).join("") + "</optgroup>" : "";
  $("o-voz").innerHTML = q ? grupo("Tus voces clonadas", OIDO.vocesQwen.clonadas) + grupo("Predefinidas (con acento en español)", OIDO.vocesQwen.predefinidas)
    : grupo("Español", OIDO.vocesKokoro.filter(v => /^e[fm]_/.test(v))) + grupo("Otros idiomas (suenan con acento)", OIDO.vocesKokoro.filter(v => !/^e[fm]_/.test(v)));
  $("o-voz").value = q ? OIDO.vozQwen : OIDO.vozKokoro;
  const m = $("o-modelo").value;
  $("o-nota").textContent = q && m !== "rapido" && m !== OIDO.rapido
    ? "Ojo: Qwen3-TTS solo cabe en la tarjeta junto al modelo rápido. Con otro modelo, Klem responde con Kokoro." : "";
}
function oidoMotor() { OIDO.motor = $("o-motor").value; pintarVocesOido(); oidoGuardar(); }
async function oidoGuardar() {
  const d = { motor: $("o-motor").value, modelo: $("o-modelo").value, seguirEscuchando: +$("o-seguir").value,
              pausaFin: +$("o-pausa").value, interrumpir: $("o-interrumpir").value === "si", vocabulario: $("o-vocab").value };
  d[d.motor === "qwen" ? "vozQwen" : "vozKokoro"] = $("o-voz").value;
  try {
    OIDO = await (await fetch("/api/oido", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) })).json();
    pintarVocesOido(); aviso("Guardado: la próxima respuesta ya usa esta voz");
  } catch (e) { aviso("No pude guardar"); }
}
async function oidoProbar() {
  const b = $("o-probar"), d = { motor: $("o-motor").value };
  d[d.motor === "qwen" ? "vozQwen" : "vozKokoro"] = $("o-voz").value;
  b.disabled = true; b.textContent = "Generando…";
  try {
    const r = await fetch("/api/oido/probar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) });
    if (!r.ok) { aviso((await r.json().catch(() => ({}))).error || "No pude generar la voz"); return; }
    new Audio(URL.createObjectURL(await r.blob())).play();
  } catch (e) { aviso("No pude generar la voz"); }
  finally { b.disabled = false; b.textContent = "▶ Escuchar esta voz"; }
}
async function ctlCargar() {
  await fetch("/api/cargar", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ modelo: $("k-sel").value }) });
  aviso("Cargando " + ($("k-sel").selectedOptions[0] || {}).textContent + "…"); setTimeout(refrescar, 800);
}
async function ctlDescargar() {
  await fetch("/api/descargar", { method: "POST" }); aviso("Modelo descargado"); setTimeout(refrescar, 800);
}
async function ctlServicio(nombre, encendido) {
  await fetch("/api/servicio", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nombre, accion: encendido ? "detener" : "iniciar", abrir: false }) });
  iniciando[nombre] = encendido ? 0 : Date.now(); setTimeout(refrescar, 1500);
}
async function ctlDetenerAuto() {
  if (!confirm("¿Detener el autopiloto? La tarea a medias queda pendiente.")) return;
  await fetch("/api/autopiloto/detener", { method: "POST" }); refrescar();
}
async function ctlPC(accion) {
  if (accion === "apagar" && !confirm("¿Apagar el PC? Tendras 60 segundos para cancelar.")) return;
  const r = await fetch("/api/pc", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ accion }) });
  const j = await r.json(); aviso(j.mensaje || j.error || "listo");
}
async function ctlAvisos() {
  avisosOn = !avisosOn;
  if (avisosOn && "Notification" in window && Notification.permission === "default") { try { await Notification.requestPermission(); } catch (e) {} }
  try { localStorage.setItem("avisos", avisosOn ? "1" : "0"); } catch (e) {}
  pintar();
}
function aviso(texto) {
  const d = document.createElement("div"); d.className = "aviso-flot"; d.textContent = texto;
  document.body.appendChild(d); setTimeout(() => d.remove(), 4500);
}
async function notificar(titulo, cuerpo) {
  aviso(titulo + (cuerpo ? ": " + cuerpo : ""));
  if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try {
    const reg = window.isSecureContext && navigator.serviceWorker ? await navigator.serviceWorker.getRegistration() : null;
    if (reg) reg.showNotification(titulo, { body: cuerpo, icon: "/icono-192.png", badge: "/icono-192.png" });
    else new Notification(titulo, { body: cuerpo, icon: "/icono-192.png" });
  } catch (e) {}
}
const NOMBRES_SERV = { openwebui: ["Open WebUI", "Chat antiguo (opcional)"], comfyui: ["ComfyUI", "Imagenes, Wan y musica"], freevideo: ["FreeVideo", "Video MiniMax H3"],
                       voz: ["Voz", "Qwen3-TTS"], loralab: ["LoRAlab", "Entrenar LoRAs"],
                       oido: ["Control por voz", "Escucha \"Klem\" (Super+Shift+V)"] };
function pintarControl(e) {
  const m = e.modelo;
  $("k-modelo").innerHTML = m ? `<b>${m.nombre}</b> · ${e.estado}${m.roles.length ? " · " + m.roles.join(", ") : ""}` : "Sin modelo cargado";
  if (m && document.activeElement !== $("k-sel") && $("k-sel").options.length) $("k-sel").value = m.id;
  if (e.vram && e.vram.total) { $("k-vram").style.width = (100 * e.vram.usado / e.vram.total) + "%"; $("k-nvram").textContent = `${(e.vram.usado / 1024).toFixed(1)}/${(e.vram.total / 1024).toFixed(0)} GB`; }
  if (e.ram && e.ram.total) { $("k-ram").style.width = (100 * e.ram.usado / e.ram.total) + "%"; $("k-nram").textContent = `${e.ram.usado.toFixed(1)}/${e.ram.total.toFixed(0)} GB`; }
  const act = (e.estudio || []).filter(t => ["en cola", "trabajando"].includes(t.estado));
  $("k-trabajos").innerHTML = act.length ? act.map(t => `<div class="trabajo"><div>${t.tipo === "video" ? "🎬" : t.tipo === "voz" ? "🗣️" : "🎵"} ${t.texto.replace(/</g, "&lt;").slice(0, 80)}</div><div class="est">${t.estado}${t.mensaje ? " · " + t.mensaje : ""}</div></div>`).join("")
                                         : '<p class="ayuda">Sin trabajos en marcha.</p>';
  const ng = $("k-ngram"); ng.classList.toggle("on", !!(m && m.ngram)); ng.parentElement.style.display = m && m.puedeNgram ? "" : "none";
  $("k-servicios").innerHTML = Object.entries(NOMBRES_SERV).map(([k, [n, d]]) => {
    const on = e.servicios && e.servicios[k], carga = !on && iniciando[k] && Date.now() - iniciando[k] < 120000;
    return `<div class="fila-serv"><div class="nom">${n}<small>${d}</small></div><div class="interruptor ${on ? "on" : carga ? "carga" : ""}" onclick="ctlServicio('${k}', ${!!on})"></div></div>`;
  }).join("");
  const a = e.autopiloto || {};
  $("k-auto").innerHTML = a.activo ? `<b>${a.hechas || 0}/${a.total || 0}</b> tareas · ${(a.actual || a.mensaje || "").replace(/</g, "&lt;")}` : "Sin autopiloto en marcha.";
  $("k-autostop").disabled = !a.activo;
  $("k-avisos").classList.toggle("on", avisosOn);
  $("k-avisoinfo").textContent = !("Notification" in window) ? "Aviso dentro de la app (este navegador no permite notificaciones)"
    : !window.isSecureContext ? "Aviso dentro de la app (las notificaciones del sistema necesitan HTTPS: usa Tailscale)"
    : Notification.permission === "denied" ? "Notificaciones bloqueadas en el navegador" : "Mientras la app este abierta";
  $("k-modo").classList.toggle("on", e.modo === "ia");
  if ($("k-juego")) $("k-juego").classList.toggle("on", e.modo === "juego");
  for (const t of e.estudio || []) {
    const prev = estadosPrevios[t.id];
    if (prev && prev !== t.estado && ["listo", "error"].includes(t.estado) && avisosOn)
      notificar(t.estado === "listo" ? "✅ Listo" : "❌ Fallo", `${t.tipo}: ${t.texto.slice(0, 60)}`);
    estadosPrevios[t.id] = t.estado;
  }
}
document.addEventListener("DOMContentLoaded", cargarModelos);
document.addEventListener("DOMContentLoaded", cargarOido);
if (document.readyState !== "loading") { cargarModelos(); cargarOido(); }

function pintar() {
  if (!EST) return;
  const e = EST;
  const c = $("c-modelo");
  c.className = "chip " + (e.estado === "listo" ? "on" : e.estado === "cargando" ? "carga" : e.estado === "error" ? "err" : "");
  c.lastElementChild.innerHTML = e.modelo ? `<b>${escT(e.modelo.nombre)}</b>${e.estado === "cargando" ? " · cargando…" : e.esperando ? ` · ${e.esperando} en cola` : ""}`
                                          : (e.estado === "error" ? "error: " + escT(e.detalle || "") : e.trabajo && e.trabajo.corre ? "tarjeta: " + escT(e.trabajo.nombre) + (e.esperando ? ` · ${e.esperando} en cola` : "") : "sin modelo cargado");
  c.title = e.modelo ? `${e.modelo.nombre} · ${e.estado}${e.modelo.roles.length ? " · " + e.modelo.roles.join(", ") : ""}` : "Sin modelo cargado";
  const cm = $("c-modelo-movil");
  if (cm) { cm.className = c.className; cm.lastElementChild.innerHTML = c.lastElementChild.innerHTML; }
  try { pintarControl(e); } catch (err) {}
  const bn = $("b-ngram");
  bn.classList.toggle("oculto", !(e.modelo && e.modelo.puedeNgram));
  if (e.modelo) {
    bn.textContent = "Ngram: " + (e.modelo.ngram ? "ON" : "OFF");
    bn.style.opacity = e.modelo.ngram ? "1" : ".6";
  }
  const a = e.autopiloto || {};
  const ca = $("c-auto");
  ca.classList.toggle("oculto", !a.activo);
  if (a.activo) {
    ca.lastElementChild.innerHTML = `Autopiloto <b>${a.hechas || 0}/${a.total || 0}</b>`;
    ca.title = (a.actual || a.mensaje || "") + " — " + (a.proyecto || "");
  }
  const bm = $("b-modo"), bj = $("b-juego");
  const pesoModo = e.liberado ? " (−" + e.liberado + " MiB)" : "";
  if (!bm.disabled) {
    bm.textContent = e.modo === "ia" ? `Modo normal${pesoModo}` : "Modo IA";
    bm.style.borderColor = e.modo === "ia" ? "var(--ok)" : "";
  }
  if (bj && !bj.disabled) {
    bj.textContent = e.modo === "juego" ? `Modo normal${pesoModo}` : "Modo juego";
    bj.style.borderColor = e.modo === "juego" ? "var(--ok)" : "";
  }
  const cx = e.contexto || {};
  $("m-ctx").classList.toggle("oculto", !cx.usado);
  if (cx.usado) {
    const k = n => n >= 1000 ? (n / 1000).toFixed(1) + "k" : String(n);
    const pct = cx.ctx ? Math.min(100, Math.round(cx.usado * 100 / cx.ctx)) : 0;
    const t = $("t-ctx").firstElementChild;
    t.style.width = pct + "%";
    t.style.background = pct >= 85 ? "var(--error)" : pct >= 65 ? "var(--aviso)" : "";
    $("n-ctx").textContent = cx.ctx ? `${k(cx.usado)}/${k(cx.ctx)}` : k(cx.usado);
    $("m-ctx").title = `${cx.modelo}: ${cx.usado} de ${cx.ctx || "?"} tokens (${pct}%) a las ${cx.hora}. Sobre ~80% el orquestador empieza a recortar mensajes viejos.`;
  }
  if (e.vram) medidor("t-vram", "n-vram", (e.vram.usado || 0) / 1024, (e.vram.total || 0) / 1024);   // MiB
  if (e.ram) medidor("t-ram", "n-ram", e.ram.usado || 0, e.ram.total || 0);                             // GB

  pintarEstudio(e.estudio || []);
  for (const v of ["imagenes", "entrenar"]) {
    const on = !!e.servicios[SERV[v]];
    const ini = iniciando[SERV[v]] && Date.now() - iniciando[SERV[v]] < 240000;
    $("d-" + v).className = "dot " + (on ? "on" : ini ? "carga" : "");
    const f = $("f-" + v);
    if (on) {
      if (!f.src) f.src = URLS[v];
      $("a-" + v).classList.add("oculto");
      delete iniciando[SERV[v]];
    } else {
      if (f.src) f.removeAttribute("src");
      $("a-" + v).classList.remove("oculto");
      $("s-" + v).classList.toggle("oculto", !ini);
      $("a-" + v).querySelector("button").classList.toggle("oculto", !!ini);
      const TXT = { imagenes: ["Iniciando ComfyUI…", "Se inicia solo cuando lo necesitas. Usa la tarjeta mientras genera."],
                    entrenar: ["Liberando la tarjeta e iniciando LoRAlab…", "Al iniciar, el orquestador descarga los modelos de texto y apaga ComfyUI para dejarle toda la tarjeta al entrenamiento."] };
      $("p-" + v).textContent = TXT[v][ini ? 0 : 1];
    }
  }
}

async function refrescar() {
  try {
    const r = await fetch("/api/estado");
    if (r.ok) { EST = await r.json(); pintar(); pintarTrabajos(); }
  } catch (e) {
    for (const id of ["c-modelo", "c-modelo-movil"]) {
      const c = $(id); if (!c) continue;
      c.className = "chip err"; c.lastElementChild.textContent = "orquestador apagado";
    }
  }
}

// ---------------------------------------------------------------- Quest: asistente por voz + visor VR
const QSIS = "Estas hablando por voz con el usuario (puede estar con el Quest puesto). Responde en espanol, corto y natural, " +
  "como en una conversacion: 1 a 4 frases, sin markdown, sin listas, sin emojis ni codigo. Si te pide algo largo, resume y ofrece seguir.";
let QH = [], QREC = null, QPARTES = [], QMIC = null, QCOLA = [], QSONANDO = null, QLISTO = false, QCORTE = 0;
function qEstado(t) { $("q-estado").textContent = t; }
function qBurbuja(rol, texto) {
  const d = document.createElement("div");
  d.style.cssText = "padding:8px 12px;border-radius:12px;max-width:85%;white-space:pre-wrap;" +
    (rol === "user" ? "align-self:flex-end;background:var(--panel3);color:var(--texto)" : "align-self:flex-start;background:rgba(127,127,160,.18)");
  d.textContent = texto;
  $("q-chat").appendChild(d); $("q-chat").scrollTop = 1e9;
  return d;
}
async function qIniciar() {
  qVisor();
  if (QLISTO) return;
  QLISTO = true;
  if (!window.isSecureContext)
    $("q-aviso").innerHTML = "⚠️ El micrófono solo funciona por <b>https</b>: en el Quest abre la dirección de Tailscale (https://…ts.net/app#quest). Mientras, puedes escribir.";
  const b = $("q-boton");
  b.addEventListener("pointerdown", e => { e.preventDefault(); b.setPointerCapture(e.pointerId); qGrabar(); });
  b.addEventListener("pointerup", qSoltar);
  b.addEventListener("pointercancel", qSoltar);
  try {
    const m = await (await fetch("/v1/models")).json();
    $("q-modelo").innerHTML = '<option value="chat">chat (el de siempre)</option>' +
      (m.data || []).filter(x => x.id !== "chat").map(x => `<option>${escT(x.id)}</option>`).join("");
  } catch (e) {}
  try {
    const v = await (await fetch("/v1/audio/voices")).json();
    const es = (v.voices || []).map(x => x.id).filter(x => /^e[fm]_/.test(x));
    if (es.length) $("q-voz").innerHTML = es.map(x => `<option>${escT(x)}</option>`).join("");
  } catch (e) {}
  try { const g = JSON.parse(localStorage.getItem("questOpc") || "{}"); if (g.voz) $("q-voz").value = g.voz; if (g.modelo) $("q-modelo").value = g.modelo; } catch (e) {}
  for (const id of ["q-voz", "q-modelo"]) $(id).onchange = () => { try { localStorage.setItem("questOpc", JSON.stringify({ voz: $("q-voz").value, modelo: $("q-modelo").value })); } catch (e) {} };
}
async function qGrabar() {
  qCallarse();
  if (!window.isSecureContext || !navigator.mediaDevices) { qEstado("Sin micrófono (abre la dirección https)"); return; }
  try { QMIC = QMIC || await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
  catch (e) { qEstado("No me dieron permiso para el micrófono"); return; }
  QPARTES = [];
  QREC = new MediaRecorder(QMIC);
  QREC.ondataavailable = e => e.data.size && QPARTES.push(e.data);
  QREC.onstop = () => qTranscribir(new Blob(QPARTES, { type: QREC.mimeType || "audio/webm" }));
  QREC.start();
  QREC.t0 = Date.now();
  $("q-boton").style.background = "#e5484d";
  qEstado("Escuchando… (suelta para enviar)");
}
function qSoltar() {
  $("q-boton").style.background = "";
  if (QREC && QREC.state === "recording") {
    if (Date.now() - QREC.t0 < 400) { QREC.onstop = null; QREC.stop(); QREC = null; qEstado("Mantén apretado mientras hablas"); return; }
    QREC.stop();
  }
}
async function qTranscribir(blob) {
  QREC = null;
  qEstado("Transcribiendo…");
  const fd = new FormData();
  fd.append("file", blob, "voz." + (blob.type.includes("ogg") ? "ogg" : blob.type.includes("mp4") ? "m4a" : "webm"));
  fd.append("model", "whisper-1");
  fd.append("language", "es");
  try {
    const j = await (await fetch("/v1/audio/transcriptions", { method: "POST", body: fd })).json();
    const t = (j.text || "").trim();
    if (!t) { qEstado("No te escuché bien, intenta de nuevo"); return; }
    qPreguntar(t);
  } catch (e) { qEstado("La transcripción falló: " + e.message); }
}
async function qPreguntar(texto) {
  texto = (texto || "").trim();
  if (!texto) return;
  qCallarse();
  const corte = ++QCORTE;
  qBurbuja("user", texto);
  QH.push({ role: "user", content: texto });
  const caja = qBurbuja("assistant", "…");
  qEstado("Pensando… (la primera vez carga el modelo)");
  const cuerpo = { model: $("q-modelo").value, stream: true, messages: [{ role: "system", content: QSIS }, ...QH.slice(-16)] };
  if ($("q-rapido").classList.contains("on")) cuerpo.chat_template_kwargs = { enable_thinking: false };
  let todo = "", frase = "";
  try {
    const r = await fetch("/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) });
    if (!r.ok) throw new Error((await r.text()).slice(0, 200));
    const lector = r.body.getReader(), dec = new TextDecoder();
    let resto = "";
    while (true) {
      const { value, done } = await lector.read();
      if (done || corte !== QCORTE) break;
      resto += dec.decode(value, { stream: true });
      const lineas = resto.split("\n"); resto = lineas.pop();
      for (const l of lineas) {
        if (!l.startsWith("data:") || l.includes("[DONE]")) continue;
        let d; try { d = JSON.parse(l.slice(5)); } catch (e) { continue; }
        const txt = ((d.choices || [])[0] || {}).delta?.content || "";
        if (!txt) continue;
        if (!todo) qEstado("Respondiendo…");
        todo += txt; frase += txt;
        caja.textContent = todo;
        $("q-chat").scrollTop = 1e9;
        const m = frase.match(/^([\s\S]*?[.!?…:;\n])\s+([\s\S]*)$/);
        if (m && m[1].trim().length > 12) { qDecir(m[1], corte); frase = m[2]; }
      }
    }
  } catch (e) { caja.textContent = "Error: " + e.message; qEstado("Algo falló"); return; }
  if (corte !== QCORTE) return;
  if (frase.trim()) qDecir(frase, corte);
  if (!todo) caja.textContent = "(sin respuesta)";
  QH.push({ role: "assistant", content: todo });
  if (!$("q-leer").classList.contains("on")) qEstado("Listo");
}
function qDecir(texto, corte) {
  if (!$("q-leer").classList.contains("on")) return;
  texto = texto.replace(/[*_#`>|]/g, "").replace(/\[(.*?)\]\(.*?\)/g, "$1").trim();
  if (!texto) return;
  // se pide ya (en paralelo) y se reproduce en orden
  const pedido = fetch("/v1/audio/speech", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model: "kokoro", input: texto, voice: $("q-voz").value, response_format: "mp3" }) })
    .then(r => r.ok ? r.blob() : null).catch(() => null);
  QCOLA.push({ pedido, corte });
  if (!QSONANDO) qSonar();
}
async function qSonar() {
  while (QCOLA.length) {
    const { pedido, corte } = QCOLA.shift();
    const blob = await pedido;
    if (!blob || corte !== QCORTE) continue;
    const a = new Audio(URL.createObjectURL(blob));
    QSONANDO = a;
    qEstado("Hablando… (aprieta el botón para interrumpir)");
    await new Promise(fin => { a.onended = a.onerror = a.onpause = fin; a.play().catch(fin); });
    URL.revokeObjectURL(a.src);
  }
  QSONANDO = null;
  if (!QREC) qEstado("Listo");
}
function qCallarse() {
  QCORTE++;
  QCOLA = [];
  if (QSONANDO) { QSONANDO.pause(); QSONANDO = null; }
}
function qNueva() { qCallarse(); QH = []; $("q-chat").innerHTML = ""; qEstado("Conversación nueva"); }
async function qVisor() {
  try {
    const [v, m] = await Promise.all([
      fetch("/api/galeria?tipo=video&q=_180_lr&cuantos=40").then(r => r.json()),
      fetch("/api/galeria?tipo=3d&cuantos=40").then(r => r.json())]);
    const fila = (x, t) => `<div class="trabajo"><div>${t === "video" ? "🎬" : "🧊"} ${escT(x.nombre)}</div>
      <div class="botones"><a href="/quest-vr?tipo=${t}&src=${encodeURIComponent(x.url)}&nombre=${encodeURIComponent(x.nombre)}"><button>Ver en VR</button></a></div></div>`;
    $("q-vr").innerHTML = (v.items || []).map(x => fila(x, "video")).join("") + (m.items || []).map(x => fila(x, "3d")).join("")
      || "Todavía no hay videos VR180 ni modelos 3D. Crea uno en el Estudio (video H3 con VR180) o pídele un modelo 3D al chat.";
  } catch (e) { $("q-vr").textContent = "No pude leer la galería."; }
}

// ---------------------------------------------------------------- Cola de la noche
let COLA = null;
async function aCola(tipo, datos, titulo) {
  const r = await fetch("/api/cola", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tipo, datos, titulo: titulo || "" }) });
  const j = await r.json();
  if (!r.ok) { alert(j.error || "No pude agregarlo a la cola"); return false; }
  COLA = j.info;
  alert("🌙 Agregado a la cola de la noche (" + COLA.pendientes + " pendiente" + (COLA.pendientes === 1 ? "" : "s") + ").");
  return true;
}
async function cargarCola() {
  try { COLA = await (await fetch("/api/cola")).json(); } catch (e) { return; }
  pintarCola();
}
function pintarCola() {
  if (!COLA || !$("c-lista")) return;
  const c = COLA.config;
  if (document.activeElement !== $("c-desde")) $("c-desde").value = c.desde.padStart(5, "0");
  if (document.activeElement !== $("c-hasta")) $("c-hasta").value = c.hasta.padStart(5, "0");
  $("c-activa").classList.toggle("on", !!c.activa);
  $("c-motivo").textContent = COLA.actual ? "Trabajando…" : (COLA.forzar ? "Corriendo ahora (sin esperar el horario). " : "") + (COLA.motivo ? "Estado: " + COLA.motivo : "");
  const ico = { video: "🎬", musica: "🎵", voz: "🗣️", imagen: "🖼️", autopiloto: "🤖" };
  const est = { pendiente: "⏳ pendiente", trabajando: "⚙️ trabajando", listo: "✅ listo", error: "❌ error" };
  $("c-lista").innerHTML = COLA.items.slice().reverse().map(x => `<div class="trabajo">
    <div>${ico[x.tipo] || "•"} ${escT(x.titulo || x.tipo)}</div>
    <div class="est">${est[x.estado] || x.estado} · ${escT(x.creado)}${x.mensaje ? " · " + escT(x.mensaje) : ""}</div>
    ${(x.archivos || []).map(a => `<a href="${a.url}" target="_blank">${escT(a.nombre)}</a>`).join(" ")}
    <div class="botones">${x.estado === "pendiente" ? `<button class="chico" onclick="accionCola('${x.id}','subir')">Subir</button>` : ""}
      ${x.estado === "error" || x.estado === "listo" ? `<button class="chico" onclick="accionCola('${x.id}','reintentar')">Repetir</button>` : ""}
      ${x.estado !== "trabajando" ? `<button class="chico peligro" onclick="accionCola('${x.id}','quitar')">Quitar</button>` : ""}</div></div>`).join("")
    || '<p class="ayuda">La cola esta vacia. En el Estudio marca "Dejar para la noche", o en Proyectos usa "Autopiloto esta noche".</p>';
}
async function configCola(cambiarActiva) {
  const datos = { desde: $("c-desde").value, hasta: $("c-hasta").value };
  if (cambiarActiva) datos.activa = !(COLA && COLA.config.activa);
  COLA = await (await fetch("/api/cola/config", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) })).json();
  pintarCola();
}
async function colaAhora() {
  if (!confirm("Correr la cola ahora carga los modelos que hagan falta (usa la tarjeta). ¿Seguir?")) return;
  COLA = await (await fetch("/api/cola/ahora", { method: "POST" })).json();
  pintarCola();
}
async function accionCola(id, accion) {
  const r = await fetch(`/api/cola/${id}/${accion}`, { method: "POST" });
  const j = await r.json();
  if (!r.ok) { alert(j.error || "No se pudo"); return; }
  COLA = j; pintarCola();
}
async function colaImagen() {
  const prompt = $("c-iprompt").value.trim();
  if (!prompt) { alert("Escribe el prompt."); return; }
  if (await aCola("imagen", { prompt, cantidad: +$("c-icant").value || 1, workflow: $("c-iwf").value.trim() },
                  `${+$("c-icant").value || 1} × ${prompt.slice(0, 80)}`)) { $("c-iprompt").value = ""; cargarCola(); }
}
setInterval(() => { if (actual === "trabajos") cargarCola(); }, 15000);

// ---------------------------------------------------------------- Proyectos (solo lee archivos; el autopiloto es opcional)
async function proyectos() {
  let j;
  try { j = await (await fetch("/api/proyectos")).json(); } catch (e) { $("p-lista").textContent = "No pude leer los proyectos."; return; }
  const au = j.autopiloto || {};
  $("p-lista").innerHTML = (j.proyectos || []).map(p => {
    const pl = p.plan, trabajando = au.activo && String(au.proyecto || "").toLowerCase().endsWith(p.nombre.toLowerCase());
    const avance = pl ? `${pl.hechas}/${pl.total} tareas${pl.fallidas ? ` · ${pl.fallidas} fallidas` : ""}${pl.aprobado ? "" : " · sin aprobar"}` : "sin plan";
    return `<div class="trabajo" style="cursor:pointer" onclick="verProyecto('${escT(p.nombre)}')">
      <div><b>${escT(p.nombre)}</b> ${p.tipo ? `<small>(${escT(p.tipo)})</small>` : ""} ${trabajando ? "🤖 trabajando" : ""}</div>
      <div class="est">${avance} · cambio ${escT(p.cambio)}${p.notas ? " · notas" : ""}${p.autonomo ? " · autónomo" : ""}</div>
      ${pl && pl.siguiente ? `<div class="est">Siguiente: ${escT(pl.siguiente)}</div>` : ""}</div>`;
  }).join("") || "No hay proyectos.";
}
async function verProyecto(nombre) {
  const p = await (await fetch("/api/proyectos/" + encodeURIComponent(nombre))).json();
  $("p-detalle").classList.remove("oculto");
  $("p-titulo").textContent = "📁 " + p.nombre + (p.tipo ? " (" + p.tipo + ")" : "");
  const n = JSON.stringify(p.nombre).replace(/"/g, "&quot;"), r = JSON.stringify(p.ruta).replace(/"/g, "&quot;");
  $("p-botones").innerHTML = `<button onclick="accionProyecto(${n},'abrir')">Abrir carpeta</button>`
    + (p.jugar ? `<button onclick="accionProyecto(${n},'jugar')">Jugar / ejecutar</button>` : "")
    + (p.plan && p.plan.hechas < p.plan.total ? `<button onclick="autoProyecto(${r})">Seguir con el autopiloto</button>`
       + `<button onclick="aCola('autopiloto', { ruta: ${r}, rol: 'constructor' }, 'Autopiloto: ' + ${n})">🌙 Autopiloto esta noche</button>` : "");
  $("p-plan").textContent = p.texto_plan || "Sin plan. Pídele al modelo en el chat: \"crea un plan para " + p.nombre + "\".";
  $("p-notas").textContent = p.texto_notas || "Sin NOTAS-IA.md.";
  $("p-detalle").scrollIntoView({ behavior: "smooth" });
}
async function accionProyecto(nombre, accion) {
  const j = await (await fetch(`/api/proyectos/${encodeURIComponent(nombre)}/${accion}`, { method: "POST" })).json();
  if (!j.ok) alert(j.mensaje || "No se pudo");
}
async function autoProyecto(ruta) {
  if (!confirm("Esto carga el modelo programador y sigue el plan tarea por tarea. ¿Seguir?")) return;
  const j = await (await fetch("/api/autopiloto/iniciar", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ruta, rol: "constructor" }) })).json();
  alert(j.mensaje || "Listo");
  proyectos();
}

// ---------------------------------------------------------------- Trabajos (aprobaciones, autopiloto, avisos)
let AVI = null;
function pintarTrabajos() {
  if (!EST) return;
  const ap = EST.aprobaciones || [];
  $("d-trabajos").classList.toggle("on", ap.length > 0);
  $("d-trabajos").classList.toggle("err", ap.length > 0);
  if (actual !== "trabajos") return;
  $("w-aprob").innerHTML = ap.length ? ap.map(a => `<div class="tarjeta" style="padding:10px;margin:6px 0"><b>${escT(a.titulo)}</b>
    <pre style="white-space:pre-wrap;font-size:12px;max-height:180px;overflow:auto">${escT(a.mensaje)}</pre>
    <div class="botones"><button onclick="responderAprob('${a.id}','si')">Aprobar</button>
    <button class="peligro" onclick="responderAprob('${a.id}','no')">Rechazar</button></div></div>`).join("") : "Nada pendiente.";
  const au = EST.autopiloto || {};
  $("w-auto").innerHTML = au.activo ? `${escT(au.proyecto)}<br>Tarea ${au.hechas || 0}/${au.total || 0}: ${escT(au.actual || "")}<br>${escT(au.mensaje || "")}`
    : (au.mensaje ? escT(au.mensaje) : "Sin autopiloto en marcha.");
  $("w-act").innerHTML = (EST.eventos || []).map(e => `<div><small>${e.hora}</small> ${escT(e.texto)}</div>`).join("") || "—";
  const cf = EST.avisosConfig || [];
  $("w-config").innerHTML = cf.length ? cf.map(x => `<div>• ${escT(x)}</div>`).join("") : "Todo en orden.";
  if (!AVI) cargarAvisosCel();
  if (!OPC) cargarOpciones();
  if (Date.now() - RAM_T > 10000) cargarRam();
  if (Date.now() - CUR_T > 10000) cargarCurador();
}
let CUR_T = 0;
async function cargarCurador() {
  CUR_T = Date.now();
  let c;
  try { c = await (await fetch("/api/curador")).json(); } catch (e) { return; }
  const des = c.descargas.map(d => {
    const p = d.bytes ? Math.min(100, 100 * d.hechos / d.bytes) : 0;
    return `<div class="fila-serv"><div class="nom">${escT(d.nombre)}<small>${escT(d.estado)}${d.error ? ": " + escT(d.error) : ""}</small>
      <div class="barra-uso"><i style="width:${p}%"></i></div></div></div>`;
  }).join("");
  const pru = c.pruebas.map(p => `<div>${p.ok ? "✅" : "❌"} ${escT(p.nombre)} <small>${p.ok ? `${p.tps} t/s, herramientas: ${p.herramientas ? "si" : "no"}` : escT(p.problema)}</small></div>`).join("");
  const nov = c.novedades.map(n => `<div>✨ ${escT(n.id)} <small>desde ${n.gb} GB</small></div>`).join("");
  const r = c.rolAnterior;
  const vol = r ? `<div class="botones"><button onclick="volverRol()">Volver ${escT(r.rol)} a ${escT(r.anterior)}</button></div>` : "";
  $("w-curador").innerHTML = `<div><small>Disco libre: ${c.discoLibreGB} GB</small></div>` + des + pru + nov + vol;
}
async function volverRol() {
  const j = await (await fetch("/api/curador/volver-rol", { method: "POST" })).json();
  aviso(j.mensaje); CUR_T = 0; cargarCurador();
}
let RAM_T = 0;
async function cargarRam() {
  RAM_T = Date.now();
  let r;
  try { r = await (await fetch("/api/ram")).json(); } catch (e) { return; }
  const filas = r.modelos.slice().sort((a, b) => b.puntaje - a.puntaje).map(m => {
    const p = m.tamanoGB ? Math.min(100, 100 * m.enRamGB / m.tamanoGB) : 0;
    return `<div class="fila-serv"><div class="nom">${m.planeado ? "★ " : ""}${escT(m.nombre)}
      <small>${m.enRamGB} / ${m.tamanoGB} GB en RAM${r.calentando === m.id ? " · cargando a la RAM..." : ""}</small>
      <div class="barra-uso"><i style="width:${p}%"></i></div></div></div>`;
  }).join("");
  $("w-ram").innerHTML = (r.activo ? "" : "<div>⚠️ Desactivado en Opciones.</div>")
    + `<div><small>Espacio para modelos: ${r.presupuestoGB} GB</small></div>` + filas;
}
let OPC = null;
async function cargarOpciones() {
  try { OPC = await (await fetch("/api/opciones")).json(); } catch (e) { return; }
  $("w-opc").innerHTML = OPC.map((o, i) => `<div class="fila-serv"><div class="nom">${escT(o.texto)}</div>
    <div class="interruptor ${o.valor ? "on" : ""}" onclick="cambiarOpcion(${i})"></div></div>`).join("");
}
async function cambiarOpcion(i) {
  const o = OPC[i];
  await fetch("/api/opciones", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ clave: o.clave, valor: !o.valor }) });
  cargarOpciones();
}
async function responderAprob(id, r) {
  await fetch(`/api/aprobaciones/${id}/${r}`, { method: "POST" });
  aviso(r === "si" ? "Aprobado" : "Rechazado"); refrescar();
}
async function cargarAvisosCel() {
  try { AVI = await (await fetch("/api/avisos")).json(); } catch (e) { return; }
  $("w-tema").innerHTML = `Tema: <b>${escT(AVI.tema)}</b><br><a href="${escT(AVI.suscribir)}" target="_blank">${escT(AVI.suscribir)}</a>`
    + (AVI.urlPublica ? "" : "<br>(Sin urlPublica en orquestador.json: los botones Aprobar/Rechazar del aviso no funcionaran)");
  $("w-avisos").classList.toggle("on", !!AVI.activo);
}
async function cambiarAvisosCel() {
  const r = await (await fetch("/api/avisos", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ activo: !(AVI && AVI.activo) }) })).json();
  AVI = null; cargarAvisosCel(); aviso(r.activo ? "Avisos activados" : "Avisos apagados");
}
async function probarAviso() {
  const r = await (await fetch("/api/avisos/probar", { method: "POST" })).json();
  aviso(r.ok ? "Aviso enviado: revisa ntfy en el celular" : "No se pudo enviar (¿avisos apagados o sin internet?)");
}

// ---------------------------------------------------------------- Medios (Estudio)
function medAcc() {
  const a = $("m-acc").value;
  document.querySelectorAll(".m-t").forEach(x => x.style.display = ["audio", "recortar", "convertir", "transcribir", "ver_video", "clonar_voz", "cuadros"].includes(a) ? "" : "none");
  $("m-fmtl").style.display = ["audio", "convertir"].includes(a) ? "" : "none";
  $("m-noml").style.display = a === "clonar_voz" ? "" : "none";
  $("m-call").style.display = a === "modelo_3d" ? "" : "none";
}
async function medHacer() {
  const f = $("m-arch").files[0];
  if (!f) { aviso("Elige un archivo"); return; }
  const a = $("m-acc").value;
  $("m-res").textContent = "Subiendo " + f.name + "…";
  let sub;
  try { sub = await (await fetch("/api/medios/subir?nombre=" + encodeURIComponent(f.name), { method: "POST", body: f })).json(); }
  catch (e) { $("m-res").textContent = "No se pudo subir"; return; }
  const datos = { archivo: sub.ruta, imagen: sub.ruta, inicio: $("m-ini").value, fin: $("m-fin").value,
                  formato: $("m-fmt").value, nombre: $("m-nom").value || "voz_nueva", calidad: $("m-cal").value };
  if (a === "convertir" && !$("m-fmt").value) datos.formato = "mp4";
  const { trabajo } = await (await fetch("/api/medios/" + a, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) })).json();
  while (true) {
    await new Promise(r => setTimeout(r, 1500));
    const t = await (await fetch("/api/medios/trabajo/" + trabajo)).json();
    if (t.estado === "trabajando") { $("m-res").textContent = t.aviso || "Trabajando…"; continue; }
    if (t.estado === "error") { $("m-res").textContent = "Error: " + t.error; return; }
    const r = t.resultado || {};
    $("m-res").innerHTML = (r.archivos || []).map(x => (x.tipo === "video" ? `<video controls playsinline src="${x.url}" style="max-width:100%"></video>`
        : x.tipo === "audio" ? `<audio controls src="${x.url}" style="width:100%"></audio>`
        : x.tipo === "imagen" ? `<img src="${x.url}" style="max-width:100%;border-radius:8px">` : "")
        + `<div><a href="${x.url}?descargar=1">⬇ ${escT(x.nombre)}</a></div>`).join("")
      + (r.texto ? `<pre style="white-space:pre-wrap;max-height:260px;overflow:auto">${escT(r.texto)}</pre>` : "");
    return;
  }
}
medAcc();

let inicial = "chat";
try { inicial = localStorage.getItem("pestana") || "chat"; } catch (e) {}
if (location.hash === "#trabajos") inicial = "trabajos";
if (location.hash === "#proyectos") inicial = "proyectos";
if (location.hash === "#quest") inicial = "quest";
refrescar().then(() => mostrar(inicial));
setInterval(refrescar, 2000);

// ---------------------------------------------------------------- encargos para la noche (parte 34)
const jsonPost = (url, datos) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos || {}) });
async function crearEncargo() {
  const r = await jsonPost("/api/encargos", { ruta: $("en-ruta").value.trim(), objetivo: $("en-objetivo").value.trim(), tareas: $("en-tareas").value });
  const j = await r.json();
  if (!r.ok) { alert(j.error || "No se pudo"); return; }
  $("en-objetivo").value = ""; $("en-tareas").value = "";
  cargarEncargos(); cargarCola();
}
async function cargarEncargos() {
  let d;
  try { d = await (await fetch("/api/encargos")).json(); } catch (e) { return; }
  const est = { pendiente: "⏳ para la noche", trabajando: "⚙️ trabajando", listo: "✅ completo", error: "⚠️ revisar" };
  $("w-encargos").innerHTML = d.encargos.slice(0, 10).map(x => `<div class="trabajo"><div>${escT(x.titulo)}</div>
    <div class="est">${est[x.estado] || escT(x.estado)}${x.mensaje ? " · " + escT(x.mensaje) : ""}</div>
    ${(x.archivos || []).map(a => `<a href="${a.url}" target="_blank">${escT(a.nombre)}</a>`).join(" ")}</div>`).join("") || "Sin encargos.";
}
// ---------------------------------------------------------------- serie de tomas (parte 36)
async function crearSerie() {
  const f = $("se-imagen").files[0];
  const r = await jsonPost("/api/series", { titulo: $("se-titulo").value.trim(), estilo: $("se-estilo").value.trim(),
    personaje: $("se-personaje").value.trim(), tomas: $("se-tomas").value, imagen_b64: f ? await leerComoDataURL(f) : "" });
  const j = await r.json();
  if (!r.ok) { alert(j.error || "No se pudo"); return; }
  $("se-tomas").value = "";
  cargarSeries();
}
async function accionSerie(id, accion, toma) {
  const r = await jsonPost(`/api/series/${id}/${accion}` + (toma == null ? "" : `?toma=${toma}`));
  if (!r.ok) alert((await r.json()).error || "No se pudo");
  cargarSeries();
}
async function cargarSeries() {
  let d;
  try { d = await (await fetch("/api/series")).json(); } catch (e) { return; }
  $("w-series").innerHTML = d.series.map(s => {
    const tomas = s.tomas.map((t, i) => {
      const url = t.url || t.borrador;
      const reh = s.estado === "eligiendo" && !s.trabajando ? `<button class="chico" onclick="accionSerie('${s.id}','rehacer',${i})">Rehacer</button>` : "";
      return `<div class="trabajo"><div>Toma ${i + 1}: ${escT(t.texto)}</div><div class="est">${escT(t.estado)}${t.mensaje ? " · " + escT(t.mensaje) : ""}</div>
        ${url ? `<video controls playsinline preload="none" src="${url}" style="width:100%;max-width:420px"></video>` : ""}<div class="botones">${reh}</div></div>`;
    }).join("");
    const b = [];
    if (s.estado === "eligiendo" && !s.trabajando) b.push(`<button onclick="accionSerie('${s.id}','terminar')">Terminar y unir</button>`);
    if (s.interrumpida && !s.trabajando) b.push(`<button onclick="accionSerie('${s.id}','seguir')">Seguir</button>`);
    if (!s.trabajando) b.push(`<button class="chico peligro" onclick="accionSerie('${s.id}','quitar')">Quitar de la lista</button>`);
    return `<div class="tarjeta"><b>${escT(s.titulo)}</b> <small>${escT(s.estado)}${s.mensaje ? " · " + escT(s.mensaje) : ""}</small>
      ${s.final ? `<video controls playsinline src="${s.final}" style="width:100%;max-width:640px"></video>` : ""}${tomas}<div class="botones">${b.join("")}</div></div>`;
  }).join("") || "Sin series.";
}
setInterval(() => { if (actual === "estudio") cargarSeries(); if (actual === "trabajos") cargarEncargos(); }, 15000);
