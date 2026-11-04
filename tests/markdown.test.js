// Prueba del renderizador de Markdown del chat (orquestador/web/markdown.js). Correr con: node tests/markdown.test.js
// Lo importante: nada que escriba el modelo puede meter HTML o JavaScript en la pagina.
const fs = require("fs");
const path = require("path");
const assert = require("assert");

global.window = {};
global.document = { addEventListener() {} };
new Function(fs.readFileSync(path.join(__dirname, "..", "orquestador", "web", "markdown.js"), "utf8"))();
const md = window.Markdown.render;

const casos = [
  ["<img src=x onerror=alert(1)>", h => !h.includes("<img") && h.includes("&lt;img")],
  ["[clic](javascript:alert(1))", h => !h.includes('href="javascript')],
  ["`<script>`", h => h.includes("<code>&lt;script&gt;</code>")],
  ["```html\n<script>alert(1)</script>\n```", h => h.includes("&lt;script&gt;") && h.includes('class="md-codigo"')],
  ["**negrita** y *cursiva*", h => h.includes("<strong>negrita</strong>") && h.includes("<em>cursiva</em>")],
  ["# Titulo", h => h.includes("<h2>Titulo</h2>")],
  ["- a\n- b", h => h.includes("<ul><li>a</li><li>b</li></ul>")],
  ["1. a\n2. b", h => h.includes("<ol>")],
  ["| a | b |\n|---|---|\n| 1 | 2 |", h => h.includes("<table>") && h.includes("<td>1</td>")],
  ["> cita", h => h.includes("<blockquote>")],
  ["ver https://ejemplo.com/x?a=1&b=2 ya", h => h.includes('href="https://ejemplo.com/x?a=1&amp;b=2"')],
  ["[sitio](https://a.com \"x\" onmouseover=\"alert(1))", h => !/onmouseover="/.test(h)],
  ["```py\nsin cerrar (streaming)", h => h.includes("sin cerrar")],
  ["snake_case_nombre", h => !h.includes("<em>")],
  // bloque de codigo dentro de un item (asi escriben los modelos): antes salian los ``` a la vista y la lista se cortaba
  ["1. a:\n   ```py\n   x = 1\n   ```\n   fin\n\n2. b", h => h.includes('class="md-codigo"') && !h.includes("```")
    && (h.match(/<ol/g) || []).length === 1 && h.includes("<li>b</li>") && h.includes("x = 1")],
  ["3. c\n4. d", h => h.includes('<ol start="3">')],
  ["- a\n  - b", h => h.includes("<ul><li>a<ul><li>b</li></ul></li></ul>")],
  ["- ```\n  <script>alert(1)</script>\n  ```", h => !h.includes("<script>") && h.includes("&lt;script&gt;")],
  ["- [x] hecho\n- [ ] falta", h => (h.match(/type="checkbox"/g) || []).length === 2 && h.includes("checked")],
];
let mal = 0;
for (const [entrada, ok] of casos) {
  const html = md(entrada);
  try { assert(ok(html)); } catch (e) { mal++; console.error("FALLA:", JSON.stringify(entrada), "->", html); }
}
console.log(`${casos.length - mal}/${casos.length} casos de markdown OK`);
process.exit(mal ? 1 : 0);
