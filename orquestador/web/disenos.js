// Klem Orchestrator: el diseno de la app se puede cambiar (retro por defecto, taller, estudio claro u oscuro). Los colores y las
// formas estan en disenos.css; aqui se guarda la eleccion y se cambian los pocos textos que tienen la voz de cada diseno.
// El diseno se pone en <html data-diseno> ANTES de cargar los estilos (script corto en el <head> de app.html y panel.html).
const Diseno = (() => {
  const ORDEN = ["retro", "taller", "estudio-oscuro", "estudio-claro"];
  const NOMBRES = { "retro": "Consola retro", "taller": "Taller nocturno", "estudio-oscuro": "Estudio oscuro", "estudio-claro": "Estudio claro" };
  const TEXTOS = {
    retro: { nuevo: "Nueva partida", escribe: "¿Qué hacemos ahora?  (Enter envía)", vacioTitulo: "¿Qué hacemos hoy?",
             vacioTexto: "Todo corre en tu PC. Elige una misión o escribe lo que quieras.", permitir: "▸ Sí, dale", rechazar: "No",
             permiso: "Klem necesita tu permiso (también te llegó al celular)." },
    taller: { nuevo: "chat nuevo", escribe: "escribe aquí  (enter envía · shift+enter nueva línea)", vacioTitulo: "Listo. ¿Qué hacemos?",
              vacioTexto: "Todo corre en tu PC. Activa herramientas arriba según lo que necesites.", permitir: "s · permitir",
              rechazar: "n · rechazar", permiso: "esperando tu permiso (también en el celular)" },
  };
  const actual = () => document.documentElement.dataset.diseno || "estudio";
  const clave = () => {                      // diseno + tema (el estudio tiene claro y oscuro)
    const d = actual();
    if (d !== "estudio") return d;
    const r = document.documentElement;
    const oscuro = r.dataset.tema ? r.dataset.tema === "oscuro" : !matchMedia("(prefers-color-scheme: light)").matches;
    return oscuro ? "estudio-oscuro" : "estudio-claro";
  };
  function t(k, porDefecto) { return (TEXTOS[actual()] || {})[k] || porDefecto; }
  function aplicarTextos() {
    for (const el of document.querySelectorAll("[data-txt]")) {
      if (!el.dataset.txtOriginal) el.dataset.txtOriginal = el.textContent;
      el.textContent = t(el.dataset.txt, el.dataset.txtOriginal);
    }
    for (const el of document.querySelectorAll("[data-ph]")) {
      if (!el.dataset.phOriginal) el.dataset.phOriginal = el.placeholder;
      el.placeholder = t(el.dataset.ph, el.dataset.phOriginal);
    }
    for (const el of document.querySelectorAll(".txt-diseno")) el.textContent = NOMBRES[clave()];
    if (window.Chat && Chat.repintarVacio) Chat.repintarVacio();
  }
  function poner(k) {
    const r = document.documentElement;
    const [d, tema] = k.split("-");
    r.dataset.diseno = d;
    if (tema) r.dataset.tema = tema;
    try { localStorage.setItem("diseno", d); if (tema) localStorage.setItem("tema", tema); } catch (e) {}
    const f = document.getElementById("f-sistema");       // el panel de Sistema va en un iframe: que cambie igual
    if (f && f.contentDocument) try { Object.assign(f.contentDocument.documentElement.dataset, { diseno: d, ...(tema ? { tema } : {}) }); } catch (e) {}
    aplicarTextos();
  }
  function siguiente() {
    const k = ORDEN[(ORDEN.indexOf(clave()) + 1) % ORDEN.length];
    poner(k);
    if (typeof aviso === "function") aviso("Diseño: " + NOMBRES[k]);
  }
  document.addEventListener("DOMContentLoaded", aplicarTextos);
  return { t, poner, siguiente, actual, clave, aplicarTextos, NOMBRES, ORDEN };
})();
function cambiarDiseno() { Diseno.siguiente(); }
