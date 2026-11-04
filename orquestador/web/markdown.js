// Markdown -> HTML para el chat, sin librerias externas (la app funciona sin internet).
// Seguro: todo el texto se escapa ANTES de dar formato, asi nada que escriba el modelo puede inyectar HTML.
// Soporta: bloques de codigo ``` (con boton copiar), `codigo`, #..###### titulos, **negrita**, *cursiva*, ~~tachado~~,
// [enlaces](http...), listas (- * 1.), citas >, tablas | a | b |, separadores --- y saltos de linea.
(function () {
  const esc = s => s.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function enLinea(t) {
    // t ya viene escapado. Primero se apartan los `codigos` para no formatear su interior.
    const codigos = [];
    t = t.replace(/`([^`\n]+)`/g, (_, c) => { codigos.push(c); return `\u0000${codigos.length - 1}\u0000`; });
    t = t.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+|\/[^\s)]*)\)/g,
      (_, txt, url) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${txt}</a>`);
    t = t.replace(/(^|[\s(])(https?:\/\/[^\s<]+[^\s<.,;:!?)])/g,
      (_, a, url) => `${a}<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`);
    t = t.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
    t = t.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>").replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>");
    t = t.replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
    return t.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codigos[+i]}</code>`);
  }

  function tabla(lineas) {
    const celdas = l => l.trim().replace(/^\||\|$/g, "").split("|").map(c => enLinea(c.trim()));
    const cab = celdas(lineas[0]);
    const filas = lineas.slice(2).map(celdas);
    return `<div class="md-tabla"><table><thead><tr>${cab.map(c => `<th>${c}</th>`).join("")}</tr></thead><tbody>`
      + filas.map(f => `<tr>${f.map(c => `<td>${c}</td>`).join("")}</tr>`).join("") + "</tbody></table></div>";
  }

  const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;

  function render(md) {
    const src = String(md || "").replace(/\r\n?/g, "\n");
    const lineas = src.split("\n");
    const out = [];
    let i = 0;
    while (i < lineas.length) {
      const l = lineas[i];
      const f = l.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)\s*$/);
      if (f) {                                          // bloque de codigo (si no se cierra, sigue hasta el final: streaming)
        const cerca = f[1], lang = f[2] || "";
        const cuerpo = [];
        i++;
        while (i < lineas.length && !lineas[i].trim().startsWith(cerca)) cuerpo.push(lineas[i++]);
        i++;
        out.push(`<div class="md-codigo"><div class="md-codigo-cab"><span>${esc(lang || "código")}</span>`
          + `<button class="md-copiar" type="button" title="Copiar">Copiar</button></div><pre><code>${esc(cuerpo.join("\n"))}</code></pre></div>`);
        continue;
      }
      if (!l.trim()) { i++; continue; }
      const h = l.match(/^(#{1,6})\s+(.*)$/);
      if (h) { const n = Math.min(6, h[1].length + 1); out.push(`<h${n}>${enLinea(esc(h[2]))}</h${n}>`); i++; continue; }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { out.push("<hr>"); i++; continue; }
      if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lineas.length && /^\s*\|?\s*:?-{2,}/.test(lineas[i + 1])) {
        const t = [];
        while (i < lineas.length && /^\s*\|.*\|\s*$/.test(lineas[i])) t.push(lineas[i++]);
        out.push(tabla(t)); continue;
      }
      if (/^\s*>/.test(l)) {
        const q = [];
        while (i < lineas.length && /^\s*>/.test(lineas[i])) q.push(lineas[i++].replace(/^\s*>\s?/, ""));
        out.push(`<blockquote>${render(q.join("\n"))}</blockquote>`); continue;
      }
      const li = l.match(ITEM);
      if (li) {
        // Cada item junta sus lineas sangradas (codigo ```, sub-listas, mas parrafos) y se dibuja con render(): antes
        // se pegaban como texto y un bloque de codigo dentro de "1. ..." salia con los ``` a la vista.
        const ordenada = /\d/.test(li[2]), base = li[1].length;
        const hermano = s => { const m = s.match(ITEM); return m && m[1].length <= base + 1 && /\d/.test(m[2]) === ordenada; };
        const items = [];
        while (i < lineas.length) {
          const s = lineas[i];
          if (hermano(s)) { items.push([s.match(ITEM)[3]]); i++; continue; }
          if (s.trim() && /^\s+/.test(s) && s.match(/^\s*/)[0].length > base) { items[items.length - 1].push(s); i++; continue; }
          if (!s.trim()) {                               // linea en blanco: la lista sigue si viene un hermano o algo sangrado
            let j = i + 1;
            while (j < lineas.length && !lineas[j].trim()) j++;
            const sig = lineas[j] || "";
            if (j < lineas.length && (hermano(sig) || sig.match(/^\s*/)[0].length > base)) { items[items.length - 1].push(""); i = j; continue; }
          }
          break;
        }
        const tag = ordenada ? "ol" : "ul";
        const inicio = ordenada ? parseInt(li[2], 10) : 1;
        out.push(`<${tag}${inicio > 1 ? ` start="${inicio}"` : ""}>` + items.map(ls => {
          const resto = ls.slice(1);
          const sangria = Math.min(...resto.filter(x => x.trim()).map(x => x.match(/^\s*/)[0].length), 99);
          const texto = [ls[0], ...resto.map(x => x.slice(Math.min(sangria, x.match(/^\s*/)[0].length)))].join("\n").replace(/\s+$/, "");
          const tarea = texto.match(/^\[([ xX])\]\s+([\s\S]*)$/);
          const caja = tarea ? `<input type="checkbox" disabled${tarea[1] !== " " ? " checked" : ""}> ` : "";
          let html = render(tarea ? tarea[2] : texto);
          const solo = html.match(/^<p>([\s\S]*?)<\/p>/);   // el primer parrafo va suelto (como siempre se vio)
          if (solo) html = solo[1] + html.slice(solo[0].length);
          return `<li>${caja}${html}</li>`;
        }).join("") + `</${tag}>`);
        continue;
      }
      const p = [];
      while (i < lineas.length && lineas[i].trim() && !/^(#{1,6}\s|\s*```|\s*~~~|\s*>|\s*([-*+]|\d+[.)])\s)/.test(lineas[i])
             && !/^\s*\|.*\|\s*$/.test(lineas[i])) p.push(lineas[i++]);
      if (!p.length) { p.push(lineas[i++]); }
      out.push(`<p>${enLinea(esc(p.join("\n"))).replace(/\n/g, "<br>")}</p>`);
    }
    return out.join("");
  }

  // 28-10: decia "Copiado" aunque fallara (Brave Flatpak / portapapeles de Wayland a veces rechazan writeText) y no
  // probaba el metodo viejo. Ahora: API del portapapeles -> si falla, textarea + execCommand -> y avisa si no se pudo.
  function copiarTexto(txt) {
    const viejo = () => {
      const t = document.createElement("textarea");
      t.value = txt; t.setAttribute("readonly", ""); t.style.position = "fixed"; t.style.opacity = "0";
      document.body.appendChild(t); t.focus(); t.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (err) {}
      t.remove();
      return ok;
    };
    if (navigator.clipboard && window.isSecureContext)
      return navigator.clipboard.writeText(txt).then(() => true, () => viejo());
    return Promise.resolve(viejo());
  }
  window.copiarTexto = copiarTexto;
  function marcar(b, ok, normal) {
    b.textContent = ok ? "Copiado" : "No pude copiar";
    setTimeout(() => (b.textContent = normal), ok ? 1400 : 2500);
  }
  window.marcarCopia = marcar;

  document.addEventListener("click", e => {
    const b = e.target.closest(".md-copiar");
    if (!b) return;
    const txt = b.closest(".md-codigo").querySelector("code").textContent;
    copiarTexto(txt).then(ok => marcar(b, ok, "Copiar"));
  });

  window.Markdown = { render, esc };
})();
