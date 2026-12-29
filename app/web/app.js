"use strict";
/* Interfaz de Musa. Nunca usa innerHTML: los nombres de canciones vienen de internet. */

// ---------- Utilidades ----------
const $ = (s, root = document) => root.querySelector(s);

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k in el && k !== "list" && k !== "style") el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((k) => k != null && k !== false));
  return el;
}
const NS = "http://www.w3.org/2000/svg";
function icon(name) {
  const svg = document.createElementNS(NS, "svg"), use = document.createElementNS(NS, "use");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "icons.svg#" + name);
  svg.append(use);
  return svg;
}
const mmss = (s) => (s ? `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}` : "–");
const songs = (n) => `${n} ${n === 1 ? "canción" : "canciones"}`;
const size = (b) => (b > 1e9 ? `${(b / 1e9).toFixed(1).replace(".", ",")} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);
const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

const inApp = () => window.pywebview && window.pywebview.api;
async function call(method, ...args) {
  const reply = inApp()
    ? await window.pywebview.api.call(method, args)
    : await (await fetch("/api", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ method, args }) })).json();
  if (reply.ok) return reply.data;
  throw reply.error;
}
/** Ejecuta una acción y muestra el problema si falla. Devuelve undefined en ese caso. */
async function attempt(method, ...args) {
  try { return await call(method, ...args); } catch (e) { toast(e.text || "Algo salió mal", e.hint || ""); }
}

function toast(title, detail = "") {
  const el = h("div", { class: "toast glass" }, h("b", {}, title), detail && h("span", {}, detail));
  const box = $("#toasts");
  while (box.children.length > 1) box.firstChild.remove();
  if (box.matches(":popover-open")) box.hidePopover();
  box.showPopover(); // Vuelve a subir, para quedar siempre sobre las hojas.
  box.append(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 340); }, detail ? 6000 : 3200);
}

// ---------- Carátulas: se piden solo cuando se ven ----------
const coverCache = new Map(), waiting = [];
let coverJobs = 0;
const seen = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { seen.unobserve(e.target); waiting.push(e.target); }
  pump();
}, { rootMargin: "240px" });
function pump() {
  while (coverJobs < 4 && waiting.length) {
    const el = waiting.shift();
    if (!el.isConnected) continue;
    coverJobs++;
    const uri = el.dataset.uri;
    if (!coverCache.has(uri)) coverCache.set(uri, call("cover", uri).catch(() => ""));
    coverCache.get(uri).then((url) => paint(el, url)).finally(() => { coverJobs--; pump(); });
  }
}
function paint(el, url) {
  if (!url || !/^https:/.test(url)) return;
  const img = h("img", { alt: "", loading: "lazy", src: url, onload: () => img.classList.add("on"), onerror: () => img.remove() });
  el.prepend(img);
}
function cover(uri, url) {
  const el = h("span", { class: "cover" }, icon("music"));
  if (url) paint(el, url);
  else if (uri && uri.startsWith("spotify:track:")) { el.dataset.uri = uri; seen.observe(el); }
  return el;
}

// ---------- Estado ----------
const S = { settings: {}, tools: [], found: [], version: "", page: "home", preview: null, epoch: "", rev: 0,
  items: new Map(), order: [], counts: {}, paused: false, cooldown: 0, install: {}, copy: {}, spotify: {}, lists: null, doneAt: [] };
const n = (...keys) => keys.reduce((a, k) => a + (S.counts[k] || 0), 0);
const running = () => n("searching", "downloading", "converting");
/** Lo que pesarán unos segundos de música con los ajustes actuales. */
const weight = (secs) => size((secs * 1000 * ({ flac: 900, wav: 1411 }[S.settings.format] || { high: 245, balanced: 192, small: 128 }[S.settings.quality])) / 8);

// ---------- Navegación ----------
const pages = {};
function go(page, opts = {}) {
  S.page = page;
  if (page !== "preview") S.preview = null;
  const tab = page === "preview" ? opts.from || S.from || "home" : page;
  S.from = tab;
  for (const b of document.querySelectorAll(".nav")) b.dataset.go === (tab === "spotify" ? "home" : tab) ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current");
  const el = pages[page]();
  el.classList.add("page", "enter");
  $("#main").replaceChildren(el);
  $("#main").scrollTop = opts.scroll || 0;
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-go]"); if (b) go(b.dataset.go); });

const head = (title, lead, ...actions) => h("header", { class: "head" }, h("div", {}, h("h1", {}, title), lead && h("p", { class: "lead" }, lead)), ...actions);
const button = (label, onclick, { kind = "", ico, ...rest } = {}) => h("button", { class: "btn " + kind, type: "button", onclick, ...rest }, ico && icon(ico), label);
const iconButton = (name, label, onclick, cls = "") => h("button", { class: "icon-btn " + cls, type: "button", title: label, "aria-label": label, onclick }, icon(name));
const empty = (ico, title, text, action) => h("div", { class: "empty" }, icon(ico), h("h2", {}, title), h("p", {}, text), action);

// ---------- Hoja ----------
const sheet = $("#sheet");
function openSheet(title, sub, body, foot) {
  sheet.replaceChildren(
    h("div", { class: "sheet-head" }, h("div", { class: "grow" }, h("h2", {}, title), sub && h("p", { class: "sub wrap" }, sub)), iconButton("x", "Cerrar", closeSheet)),
    h("div", { class: "sheet-body" }, body), foot ? h("div", { class: "sheet-foot" }, foot) : "");
  if (!sheet.open) sheet.showModal();
}
const closeSheet = () => sheet.close();
sheet.addEventListener("click", (e) => { if (e.target === sheet) closeSheet(); });
const loading = (text) => h("div", { class: "loading" }, h("span", { class: "spinner" }), text);
function confirmSheet(title, text, label, action) {
  openSheet(title, "", h("p", { class: "section-note" }, text), [button("Volver", closeSheet), button(label, () => { closeSheet(); action(); }, { kind: "primary" })]);
}

// ---------- Inicio ----------
pages.home = () => {
  const input = h("input", { type: "text", placeholder: "Pega un link de Spotify o YouTube", "aria-label": "Link de Spotify o YouTube", spellcheck: false });
  const open = button("Abrir", () => openLink(input.value), { kind: "small primary" });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") openLink(input.value); });
  const file = h("input", { type: "file", accept: ".csv", hidden: true, onchange: () => { readFile(file.files[0]); file.value = ""; } });
  return h("div", {},
    stage(() => file.click()), file,
    installBanner(),
    h("section", {}, h("div", { class: "field" }, icon("link"), input, open),
      h("p", { class: "section-note" }, "Por link, Spotify muestra como máximo 100 canciones de listas públicas.")),
    S.found.length ? h("section", {}, h("h2", { class: "section-title" }, "Encontrados en tu carpeta Descargas"),
      h("div", { class: "list tiles" }, S.found.map((f) => h("button", { class: "row", type: "button", onclick: (e) => openFound(f.file, e.currentTarget) },
        h("span", { class: "tile" }, icon("list-music")), h("span", { class: "grow title" }, f.name), icon("chevron-right"))))) : "",
    h("section", {}, h("div", { class: "list tiles" }, h("button", { class: "row", type: "button", onclick: helpSheet },
      h("span", { class: "tile" }, icon("circle-help")), h("span", { class: "grow title" }, "Cómo sacar el CSV de Spotify"), icon("chevron-right")))));
};
let strummed = false;
/** Portada: las cuerdas suenan al abrir la app y al pasarles el mouse por encima. */
function stage(pickFile) {
  const on = S.spotify.connected;
  const canvas = h("canvas", { class: "lyre", "aria-hidden": "true" }), lyre = new Lyre(canvas);
  if (!strummed) { strummed = true; setTimeout(() => lyre.strum(), 350); }
  return h("section", { class: "stage", onpointermove: (e) => lyre.cross(e.clientX, e.clientY), onpointerleave: () => lyre.leave() },
    canvas,
    h("div", { class: "stage-text" }, h("h1", {}, "Descarga tu inspiración"),
      h("p", {}, on ? "Elige tus playlists de Spotify. Cada una quedará en una carpeta con su nombre." : "Conecta tu Spotify o suelta aquí un CSV. Cada playlist quedará en una carpeta con su nombre."),
      h("div", { class: "stage-btns" },
        button(on ? "Ver mis playlists" : "Conectar con Spotify", on ? () => go("spotify") : connectSheet, { kind: "invert", ico: "list-music" }),
        button("Elegir CSV", pickFile, { kind: "ghost", ico: "file-text" }))));
}
function helpSheet() {
  const steps = [["Entra a exportify.net", "Es gratis y no guarda tu música."], ["Conecta tu cuenta de Spotify", "Verás todas tus listas, también las privadas."],
    ["Toca «Export» en la lista que quieras", "Se descarga un archivo CSV."], ["Suéltalo en Musa", "También aparece solo en Inicio si quedó en Descargas."]];
  openSheet("Cómo sacar el CSV", "", h("div", { class: "list steps tiles" }, steps.map(([a, b], i) => h("div", { class: "row" }, h("span", { class: "step-n" }, i + 1), h("span", { class: "grow" }, h("div", { class: "title" }, a), h("div", { class: "sub wrap" }, b))))),
    button("Abrir exportify.net", () => attempt("open", "exportify"), { kind: "primary", ico: "external-link" }));
}
function installBanner() {
  const box = h("div", { id: "install-banner" });
  drawInstall(box);
  return box;
}
function drawInstall(box = $("#install-banner")) {
  if (!box) return;
  const missing = S.tools.some((t) => !t.ok), i = S.install;
  if (!missing && !i.error) return box.replaceChildren();
  if (i.running) {
    if (!box.querySelector(".spinner")) box.replaceChildren(h("div", { class: "banner" }, h("span", { class: "spinner" }), h("div", { class: "grow" }, h("div", { class: "title" }, "Preparando Musa"), h("div", { class: "sub" }, ""))));
    $(".sub", box).textContent = `Descargando ${i.tool} · ${i.progress} %`;
  } else if (!box.querySelector(".btn")) {
    box.replaceChildren(h("div", { class: "banner" }, icon("triangle-alert"), h("div", { class: "grow" }, h("div", { class: "title" }, i.error ? i.error.text : "Faltan herramientas de descarga"), h("div", { class: "sub wrap" }, i.error ? i.error.hint : "Se instalan una sola vez.")), button("Instalar", () => attempt("install"), { kind: "small primary" })));
  }
}

function readFile(file) {
  if (!file) return;
  if (!/\.csv$/i.test(file.name)) return toast("Ese archivo no es un CSV", "En Exportify, toca «Export» para obtener el archivo correcto.");
  const reader = new FileReader();
  reader.onload = () => showPreview(() => call("import_csv", file.name, reader.result.split(",")[1] || ""));
  reader.readAsDataURL(file);
}
const openFound = (file) => showPreview(() => call("import_found", file));
const openLink = (link) => link.trim() && showPreview(() => call("import_link", link));
async function showPreview(load, from = "home") {
  const back = S.page;
  $("#main").replaceChildren(h("div", { class: "page" }, loading("Leyendo la lista…")));
  try {
    S.preview = { ...(await load()), filter: null, query: "" };
    if (S.preview.note) toast("Lista incompleta", S.preview.note);
    go("preview", { from });
  } catch (e) {
    go(back === "preview" ? from : back);
    toast(e.text || "No se pudo abrir", e.hint || "");
  }
}

// Arrastrar archivos y pegar links en cualquier parte
let dragDepth = 0;
const veilLyre = new Lyre($("#drop-veil canvas"), 21);
addEventListener("dragenter", (e) => { if ([...(e.dataTransfer?.types || [])].includes("Files")) { if (!dragDepth++) veilLyre.leave(); $("#drop-veil").classList.add("on"); } });
addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("#drop-veil").classList.remove("on"); } });
addEventListener("dragover", (e) => { e.preventDefault(); if (dragDepth) veilLyre.cross(e.clientX, e.clientY); });
addEventListener("drop", (e) => { e.preventDefault(); dragDepth = 0; $("#drop-veil").classList.remove("on"); readFile(e.dataTransfer.files[0]); });
addEventListener("paste", (e) => {
  if (e.target.closest("input") || sheet.open) return;
  const text = e.clipboardData.getData("text").trim();
  if (/spotify|youtu\.?be/.test(text)) openLink(text);
});

// ---------- Revisar lista ----------
const STATE = { new: ["Nueva", ""], wrong: ["Largo distinto", "warn"], ok: ["Ya la tienes", "ok"] };
pages.preview = () => {
  const p = S.preview, page = h("div", { class: "has-dock" });
  const picked = p.picked || (p.picked = new Set(p.tracks.flatMap((t, i) => (t.state === "ok" ? [] : [i]))));
  const count = (s) => p.tracks.filter((t) => t.state === s).length;
  const dockText = h("div", { class: "grow tnum" }), start = button("Descargar", enqueue, { kind: "primary", ico: "download" });
  const list = h("div", { class: "list covers" }), seg = h("div", { class: "seg", role: "group", "aria-label": "Filtrar" });
  const all = button("", () => { const v = visible(), on = v.some((i) => !picked.has(i)); v.forEach((i) => (on ? picked.add(i) : picked.delete(i))); draw(); }, { kind: "plain small" });

  const visible = () => p.tracks.map((_, i) => i).filter((i) => {
    const t = p.tracks[i];
    return (!p.filter || t.state === p.filter) && (!p.query || plain(t.title + " " + t.artist).includes(plain(p.query)));
  });
  function summary() {
    const secs = [...picked].reduce((a, i) => a + (p.tracks[i].duration || 210), 0);
    const redo = [...picked].filter((i) => p.tracks[i].state === "wrong").length;
    dockText.replaceChildren(h("div", { class: "title" }, picked.size ? songs(picked.size) : "Nada seleccionado"),
      h("div", { class: "sub" }, picked.size ? `Unos ${weight(secs)}${redo ? ` · ${redo} de reemplazo` : ""}` : "Marca las canciones que quieras"));
    start.disabled = !picked.size;
    const v = visible();
    all.textContent = v.length && v.every((i) => picked.has(i)) ? "Quitar todas" : "Marcar todas";
  }
  function draw() {
    seg.replaceChildren(...[[null, "Todas", p.tracks.length], ["new", "Nuevas", count("new")], ["wrong", "Largo distinto", count("wrong")], ["ok", "Ya las tienes", count("ok")]]
      .filter(([k, , c]) => !k || c).map(([k, label, c]) => h("button", { type: "button", "aria-pressed": String(p.filter === k), onclick: () => { p.filter = k; draw(); } }, label, h("span", { class: "n" }, c))));
    const v = visible();
    list.replaceChildren(...v.map((i) => {
      const t = p.tracks[i], [label, cls] = STATE[t.state];
      const box = h("input", { type: "checkbox", class: "pick", checked: picked.has(i), "aria-label": t.title, onchange: () => { box.checked ? picked.add(i) : picked.delete(i); summary(); } });
      return h("label", { class: "row" }, cover(t.uri, t.cover), h("span", { class: "grow" }, h("div", { class: "title" }, t.title), h("div", { class: "sub" }, t.artist)),
        t.state !== "new" && h("span", { class: "tag " + cls }, t.state === "wrong" ? `Tienes ${mmss(t.length)}` : label), h("span", { class: "value tnum" }, mmss(t.duration)), box);
    }));
    list.hidden = !v.length;
    summary();
  }
  async function enqueue() {
    start.disabled = true;
    const added = await attempt("enqueue", p.id, [...picked].sort((a, b) => a - b), p.folder);
    if (added === undefined) return void (start.disabled = false);
    go("queue");
    poll(true);
  }
  const folder = h("input", { type: "text", value: p.folder, "aria-label": "Carpeta", maxLength: 80, spellcheck: false });
  folder.addEventListener("change", async () => {
    const next = await attempt("preview", p.id, folder.value.trim() || p.title);
    if (next && S.preview === p) { S.preview = { ...next, filter: null, query: p.query }; go("preview"); }
  });
  const search = h("input", { type: "text", placeholder: "Buscar en la lista", "aria-label": "Buscar en la lista", spellcheck: false, value: p.query });
  search.addEventListener("input", () => { p.query = search.value; draw(); });

  const wrong = count("wrong");
  page.append(
    h("header", { class: "head" }, iconButton("chevron-left", "Volver", () => go(S.from, { scroll: S.from === "spotify" ? S.lists?.scroll : 0 }), "round"), h("div", {}, h("h1", {}, p.title), h("p", { class: "lead" }, songs(p.tracks.length)))),
    wrong ? h("div", { class: "banner" }, icon("triangle-alert"), h("div", { class: "grow" }, h("div", { class: "title" }, `${songs(wrong)} no ${wrong === 1 ? "dura" : "duran"} lo mismo que en Spotify`),
      h("div", { class: "sub wrap" }, "Suelen ser videoclips o versiones en vivo. Al bajarlas de nuevo, las anteriores van a la Papelera."))) : "",
    h("section", {}, h("div", { class: "field" }, icon("folder"), h("span", { class: "value" }, "Carpeta"), folder)),
    h("div", { class: "toolbar" }, seg, all), p.tracks.length > 12 ? h("section", { style: "margin-bottom:14px" }, h("div", { class: "field" }, icon("search"), search)) : "",
    list,
    S.from === "library" ? h("section", { style: "margin-top:26px" }, h("div", { class: "list" }, h("button", { class: "row", type: "button", onclick: () => confirmSheet("¿Quitar esta lista?", "Musa deja de seguirla. Tus archivos de música no se tocan.", "Quitar lista", async () => { await attempt("forget", p.folder); go("library"); }) }, h("span", { class: "grow title" }, "Quitar lista de la biblioteca")))) : "",
    h("div", { class: "dock glass" }, dockText, start));
  draw();
  return page;
};

// ---------- Cuenta de Spotify ----------
function connectSheet() {
  const id = S.spotify.client_id;
  if (!id) return setupSheet();
  openSheet("Conectar con Spotify", "", h("p", { class: "section-note" }, "Se abrirá la página de Spotify en tu navegador. Musa solo pide leer tus playlists y nunca ve tu contraseña."),
    [button("Usar otro Client ID", setupSheet), button("Abrir Spotify", () => connect(id), { kind: "primary" })]);
}
function setupSheet() {
  const field = (label, props) => h("input", { type: "text", "aria-label": label, spellcheck: false, ...props });
  const address = field("Dirección para Spotify", { value: S.spotify.redirect, readOnly: true, onfocus: () => address.select() });
  const id = field("Client ID", { placeholder: "Pega aquí tu Client ID", maxLength: 40 });
  const copy = async () => { address.select(); try { await navigator.clipboard.writeText(address.value); } catch { document.execCommand("copy"); } toast("Dirección copiada"); };
  const step = (i, title, sub, ...more) => h("div", { class: "row" }, h("span", { class: "step-n" }, i), h("span", { class: "grow" }, h("div", { class: "title" }, title), h("div", { class: "sub wrap" }, sub), ...more));
  id.addEventListener("keydown", (e) => { if (e.key === "Enter") connect(id.value); });
  openSheet("Conectar con Spotify", "Se hace una sola vez. Musa solo lee tus playlists y nunca ve tu contraseña.", [
    h("section", {}, h("div", { class: "list steps tiles" },
      step(1, "Abre el panel de Spotify", "Entra con tu cuenta y toca «Create app». Quien crea la app necesita Premium.", button("Abrir panel", () => attempt("open", "spotify"), { kind: "small", ico: "external-link" })),
      step(2, "Pega esta dirección en «Redirect URIs»", "Es tu propio PC. En nombre y descripción escribe lo que quieras.", h("div", { class: "field inset" }, address, button("Copiar", copy, { kind: "small" }))),
      step(3, "Copia el Client ID", "Aparece en tu app cuando la guardas. No necesitas el Client secret.", h("div", { class: "field inset" }, id)))),
    h("p", { class: "section-note" }, "Si alguien te compartió su Client ID, pégalo directo. Esa persona debe agregar antes tu cuenta en «User Management». ¿No tienes Premium? También puedes usar un CSV de Exportify.")],
    button("Conectar", () => connect(id.value), { kind: "primary" }));
}
async function connect(id) {
  if (!(await attempt("spotify_connect", id))) return;
  S.spotify = { ...S.spotify, connecting: true };
  openSheet("Acepta en tu navegador", "", h("div", { id: "connect-box" }, loading("Esperando a Spotify…")), button("Cancelar", closeSheet));
  poll(true);
}
sheet.addEventListener("close", () => { if (S.spotify.connecting) attempt("spotify_stop"); });

pages.spotify = () => {
  const root = h("div", { class: "has-dock" }), st = S.lists || (S.lists = { data: null, picked: new Set(), filter: null, query: "", scroll: 0 });
  const back = iconButton("chevron-left", "Volver", () => go("home"), "round");
  const title = (lead, ...actions) => h("header", { class: "head" }, back, h("div", {}, h("h1", {}, "Tus playlists"), lead && h("p", { class: "lead" }, lead)), ...actions);
  async function load() {
    root.replaceChildren(title(""), loading("Buscando tus playlists…"));
    try { st.data = await call("spotify_playlists"); } catch (e) {
      const again = e.code === "spotify" && /sesión/.test(e.text);
      if (S.page === "spotify") root.replaceChildren(title(""), empty("triangle-alert", e.text, e.hint || "", again ? button("Conectar", connectSheet, { kind: "primary" }) : button("Reintentar", load, { kind: "primary" })));
      return;
    }
    const ids = new Set(st.data.map((p) => p.id));
    for (const id of st.picked) if (!ids.has(id)) st.picked.delete(id);
    if (S.page === "spotify") show();
  }
  function show() {
    const all = st.data, mine = all.filter((p) => p.mine).length;
    if (!all.length) return root.replaceChildren(title(""), empty("list-music", "No tienes playlists", "Crea o sigue una en Spotify y vuelve a cargar.", button("Volver a cargar", load, { kind: "primary" })));
    const list = h("div", { class: "list covers" }), seg = h("div", { class: "seg", role: "group", "aria-label": "Filtrar" });
    const dockText = h("div", { class: "grow tnum" }), start = button("Descargar", download, { kind: "primary", ico: "download" });
    const none = h("p", { class: "section-note" }, "Ninguna playlist coincide con tu búsqueda.");
    const search = h("input", { type: "text", placeholder: "Buscar playlist", "aria-label": "Buscar playlist", spellcheck: false, value: st.query });
    search.addEventListener("input", () => { st.query = search.value; draw(); });
    const mark = button("", () => { const v = visible().filter((p) => p.total), on = v.some((p) => !st.picked.has(p.id)); v.forEach((p) => (on ? st.picked.add(p.id) : st.picked.delete(p.id))); draw(); }, { kind: "plain small" });
    const visible = () => all.filter((p) => (st.filter === null || p.mine === st.filter) && (!st.query || plain(p.name + " " + p.owner).includes(plain(st.query))));
    function summary() {
      const chosen = all.filter((p) => st.picked.has(p.id)), total = chosen.reduce((a, p) => a + (p.total || 0), 0), k = chosen.length;
      dockText.replaceChildren(h("div", { class: "title" }, k ? `${k} ${k === 1 ? "playlist" : "playlists"}` : "Nada seleccionado"),
        h("div", { class: "sub" }, k ? `${songs(total)}, unos ${weight(total * 210)}` : "Marca las playlists que quieras"));
      start.disabled = !k;
      const v = visible().filter((p) => p.total);
      mark.hidden = !v.length;
      mark.textContent = v.every((p) => st.picked.has(p.id)) ? "Quitar todas" : "Marcar todas";
    }
    function draw() {
      seg.replaceChildren(...[[null, "Todas", all.length], [true, "Mías", mine], [false, "De otros", all.length - mine]].filter(([k, , c]) => k === null || c)
        .map(([k, label, c]) => h("button", { type: "button", "aria-pressed": String(st.filter === k), onclick: () => { st.filter = k; draw(); } }, label, h("span", { class: "n" }, c))));
      const v = visible();
      list.replaceChildren(...v.map((p) => {
        const box = h("input", { type: "checkbox", class: "pick", checked: st.picked.has(p.id), disabled: !p.total, "aria-label": p.name, onchange: () => { box.checked ? st.picked.add(p.id) : st.picked.delete(p.id); summary(); } });
        const see = () => { st.scroll = $("#main").scrollTop; showPreview(() => call("spotify_open", p.id), "spotify"); };
        return h("label", { class: "row" }, cover("", p.image), h("span", { class: "grow" }, h("div", { class: "title" }, p.name), h("div", { class: "sub" }, `${p.total ? songs(p.total) : "Vacía"}${p.mine ? "" : ` · ${p.owner || "Otra persona"}`}`)),
          p.saved && h("span", { class: "tag ok" }, "En tu biblioteca"), p.total ? iconButton("list-music", "Ver canciones", see) : "", box);
      }));
      list.hidden = !v.length;
      none.hidden = !!v.length;
      summary();
    }
    async function download() {
      start.disabled = true;
      if (!(await attempt("spotify_download", all.filter((p) => st.picked.has(p.id)).map((p) => p.id)))) { start.disabled = false; return; }
      for (const p of all) if (st.picked.has(p.id)) p.saved = true;
      st.picked.clear();
      S.spotify = { ...S.spotify, reading: true };
      go("queue");
      poll(true);
    }
    root.replaceChildren(title(`${all.length} en la cuenta de ${S.spotify.user || "Spotify"}`, iconButton("refresh-cw", "Volver a cargar", load, "round")),
      h("div", { class: "toolbar" }, seg, mark), all.length > 12 ? h("section", { style: "margin-bottom:14px" }, h("div", { class: "field" }, icon("search"), search)) : "",
      list, none, h("div", { class: "dock glass" }, dockText, start));
    draw();
  }
  if (!S.spotify.connected) root.replaceChildren(title(""), empty("list-music", "Conecta tu Spotify", "Verás todas tus playlists y podrás descargar varias a la vez.", button("Conectar", connectSheet, { kind: "primary" })));
  else st.data ? show() : load();
  return root;
};
function drawReading(box = $("#reading-banner")) {
  if (!box) return;
  const r = S.spotify;
  if (!r.reading) return box.replaceChildren();
  if (!box.firstChild) box.append(h("div", { class: "banner" }, h("span", { class: "spinner" }), h("div", { class: "grow" }, h("div", { class: "title" }, "Leyendo tus playlists"), h("div", { class: "sub tnum" })), button("Detener", () => attempt("spotify_stop"), { kind: "small" })));
  $(".sub", box).textContent = r.name ? `${r.total > 1 ? `${r.done + 1} de ${r.total} · ` : ""}${r.name}${r.size > 100 ? ` · ${r.read} de ${songs(r.size)}` : ""}` : "Un momento…";
}
function readingDone(r) {
  if (!r) return;
  const more = [r.have && `Ya tenías ${r.have}.`, r.gone && `${r.gone} ya no ${r.gone === 1 ? "está" : "están"} en Spotify.`, r.failed.length && `No pude leer ${r.failed.slice(0, 3).join(", ")}${r.failed.length > 3 ? "…" : ""}.`];
  toast(r.added ? `${songs(r.added)} en la cola` : r.failed.length ? "No pude leer tus playlists" : r.stopped ? "Lectura detenida" : "No hay canciones nuevas", more.filter(Boolean).join(" "));
}

// ---------- Descargas ----------
const GROUPS = [["active", "En curso"], ["failed", "Con problemas"], ["pending", "En espera"], ["done", "Listas"], ["cancelled", "Canceladas"]];
const groupOf = (s) => (["searching", "downloading", "converting"].includes(s) ? "active" : s);
const SOURCE = { ytmusic: "YouTube Music", youtube: "YouTube", soundcloud: "SoundCloud" };
let Q = null; // Elementos de la página de descargas, mientras está abierta
pages.queue = () => {
  const groups = {};
  const reading = h("div", { id: "reading-banner" });
  drawReading(reading);
  const root = h("div", {}, head("Descargas"), installBanner(), reading);
  const hero = h("div", { class: "hero" }), box = h("div", {});
  for (const [key, label] of GROUPS) {
    const title = h("span", {}), extra = h("span", {}), list = h("div", { class: "list covers" });
    groups[key] = { label, title, extra, list, el: h("section", { hidden: true }, h("h2", { class: "section-title" }, title, extra), list) };
    box.append(groups[key].el);
  }
  groups.done.extra.append(button("Limpiar", async () => { await attempt("clear"); poll(true); }, { kind: "plain small", style: "min-height:20px" }));
  const none = empty("download", "Aún no hay descargas", "Abre una lista desde Inicio y elige qué canciones bajar.", button("Ir a Inicio", () => go("home"), { kind: "primary" }));
  root.append(hero, box, none);
  Q = { root, hero, groups, none, rows: new Map() };
  drawQueue([...S.items.values()]);
  return root;
};
function drawHero() {
  const total = S.order.length - n("cancelled"), done = n("done"), failed = n("failed"), left = running() + n("pending");
  Q.hero.hidden = !S.order.length;
  Q.none.hidden = !!S.order.length || !!S.spotify.reading;
  const key = [total, done, failed, left, running() > 0, S.paused, S.cooldown > 0, eta()].join();
  if (Q.heroKey === key) return;
  Q.heroKey = key;
  const main = !left ? (failed ? `${songs(done)} ${done === 1 ? "lista" : "listas"}` : "Todo listo") : S.paused ? (running() ? "Pausando…" : "En pausa") : `${done} de ${total}`;
  const sub = !left ? (failed ? `${failed} con problemas` : songs(done)) : S.cooldown ? "YouTube pidió calma; uso otras fuentes por ahora" : S.paused ? `Quedan ${songs(left)}` : eta() || `Quedan ${songs(left)}`;
  if (!Q.bar) {
    const line = h("canvas", { class: "wire", "aria-hidden": "true" });
    Q.bar = new Wire(line);
    Q.line = line;
    Q.heroText = h("div", { class: "grow" }); Q.heroBtns = h("div", { style: "display:flex;gap:8px" });
    Q.hero.append(h("div", { class: "hero-top" }, Q.heroText, Q.heroBtns), Q.line);
  }
  Q.heroText.replaceChildren(h("div", { class: "hero-num tnum" }, main), h("div", { class: "sub tnum" }, sub));
  Q.bar.set(total ? (done + failed) / total : 0, running() > 0);
  const mode = left ? (S.paused ? "paused" : "run") : failed ? "failed" : "done";
  if (Q.mode !== mode) {
    Q.mode = mode;
    Q.heroBtns.replaceChildren(...{
      run: [button("Pausar", () => act("pause"), { ico: "pause" }), button("Cancelar", cancelAll)],
      paused: [button("Continuar", () => act("resume"), { kind: "primary", ico: "play" }), button("Cancelar", cancelAll)],
      failed: [button("Reintentar", () => act("retry"), { kind: "primary", ico: "rotate-cw" })],
      done: [button("Abrir carpeta", () => attempt("open", "folder"), { ico: "folder-open" })],
    }[mode]);
  }
}
const act = async (...a) => { await attempt(...a); poll(true); };
const cancelAll = () => confirmSheet("¿Cancelar las descargas?", "Las canciones que ya están listas se quedan en tu carpeta.", "Cancelar descargas", () => act("cancel"));
function eta() {
  const left = running() + n("pending");
  if (S.doneAt.length < 3 || !left || S.paused) return "";
  const secs = ((S.doneAt.at(-1) - S.doneAt[0]) / (S.doneAt.length - 1) / 1000) * left;
  return secs < 60 ? "Queda menos de un minuto" : `Quedan unos ${Math.round(secs / 60)} min`;
}
function drawQueue(changed) {
  if (!Q || !Q.root.isConnected && S.page !== "queue") return void (Q = null);
  const place = new Map(S.order.map((id, i) => [id, i]));
  for (const item of changed) {
    const row = Q.rows.get(item.id) || h("div", { class: "row" });
    const g = groupOf(item.status), moved = row.dataset.g !== g;
    if (!Q.rows.has(item.id)) { Q.rows.set(item.id, row); row.append(cover(item.uri, item.cover), h("span", { class: "grow" }), h("span", { style: "display:flex;gap:2px;align-items:center" })); }
    fillRow(row, item);
    if (moved) {
      if (row.dataset.g) row.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, easing: "ease-out" });
      row.dataset.g = g;
      const list = Q.groups[g].list, at = place.get(item.id), last = list.lastElementChild;
      if (g === "done") list.prepend(row);
      else if (!last || place.get(last.dataset.id) < at) list.append(row);
      else list.insertBefore(row, [...list.children].find((r) => r !== row && place.get(r.dataset.id) > at) || null);
    }
  }
  const alive = new Set(S.order);
  for (const [id, row] of Q.rows) if (!alive.has(id)) { row.remove(); Q.rows.delete(id); }
  for (const g of Object.values(Q.groups)) { const c = g.list.children.length; g.el.hidden = !c; g.title.textContent = `${g.label} · ${c}`; }
  drawHero();
}
function ring(progress, spin) {
  const c = () => { const e = document.createElementNS(NS, "circle"); for (const [k, v] of Object.entries({ cx: 16, cy: 16, r: 13, pathLength: 100 })) e.setAttribute(k, v); return e; };
  const svg = document.createElementNS(NS, "svg"), arc = c();
  svg.setAttribute("viewBox", "0 0 32 32");
  arc.style.strokeDashoffset = 100 - (spin ? 28 : progress);
  svg.append(c(), arc);
  return h("span", { class: "ring" + (spin ? " spin" : "") }, svg);
}
function fillRow(row, item) {
  row.dataset.id = item.id;
  const [art, text, actions] = row.children, m = item.match || {};
  const active = groupOf(item.status) === "active", spin = item.status !== "downloading";
  const old = $(".ring", art);
  if (!active) old?.remove();
  else if (old && old.classList.contains("spin") === spin) { if (!spin) old.querySelectorAll("circle")[1].style.strokeDashoffset = 100 - item.progress; }
  else { old?.remove(); art.append(ring(item.progress, spin)); }

  const via = m.source ? SOURCE[m.source] : "";
  const line = { pending: item.artist, searching: via ? `Preparando · ${via}` : "Buscando la mejor versión…", downloading: `Bajando ${item.progress} %${via ? " · " + via : ""}`, converting: "Convirtiendo…",
    done: `${item.artist} · ${m.skipped ? "ya la tenías" : mmss(m.duration)}${via ? " · " + via : ""}`, cancelled: item.artist, failed: item.error ? item.error.text : "Falló" }[item.status];
  text.replaceChildren(h("div", { class: "title" }, item.title), h("div", { class: "sub tnum" + (item.status === "failed" ? " bad" : ""), title: item.error ? item.error.hint : "" }, line));

  const mode = active ? "active" : item.status;
  if (row.dataset.mode === mode) return;
  row.dataset.mode = mode;
  const options = (label) => button(label, () => chooseSheet(S.items.get(item.id)), { kind: "small" });
  actions.replaceChildren(...{
    active: [iconButton("x", "Cancelar", () => act("cancel", [item.id]))],
    pending: [h("span", { class: "value tnum" }, mmss(item.duration)), iconButton("x", "Quitar", () => act("remove", item.id))],
    failed: [options("Elegir versión"), iconButton("rotate-cw", "Reintentar", () => act("retry", [item.id])), iconButton("x", "Quitar", () => act("remove", item.id))],
    cancelled: [iconButton("rotate-cw", "Reintentar", () => act("retry", [item.id])), iconButton("x", "Quitar", () => act("remove", item.id))],
    done: [iconButton("sliders-horizontal", "Elegir otra versión", () => chooseSheet(S.items.get(item.id))), iconButton("folder-open", "Mostrar en la carpeta", () => attempt("open", "item", item.id))],
  }[mode]);
}
async function chooseSheet(item) {
  if (!item) return;
  const title = item.title, sub = `${item.artist} · en Spotify dura ${mmss(item.duration)}`;
  openSheet(title, sub, loading("Buscando en todas las fuentes…"));
  const token = (chooseSheet.token = {});
  let options;
  try { options = await call("options", item.id); } catch (e) { if (chooseSheet.token === token) openSheet(title, sub, empty("search", e.text, e.hint || "")); return; }
  if (chooseSheet.token !== token || !sheet.open) return;
  if (!options.length) return openSheet(title, sub, empty("search", "Sin resultados", "Ninguna fuente tiene esta canción."));
  const diff = (o) => { if (!item.duration || !o.duration) return ["", ""]; const d = Math.round(o.duration - item.duration); return Math.abs(d) <= 3 ? ["Mismo largo", "ok"] : [`${d > 0 ? "+" : "−"}${mmss(Math.abs(d))}`, "warn"]; };
  openSheet(title, sub, h("div", { class: "list" }, options.map((o) => {
    const [label, cls] = diff(o);
    return h("div", { class: "row" }, h("span", { class: "grow" }, h("div", { class: "title", title: o.title }, o.title), h("div", { class: "sub" }, `${o.channel || "Sin autor"} · ${o.source_name}`)),
      h("span", { style: "text-align:right" }, h("div", { class: "value tnum" }, mmss(o.duration)), h("div", { class: "tag tnum " + cls }, label)),
      iconButton("external-link", "Escuchar en el navegador", () => attempt("open", "url", o.url)),
      button("Usar", async () => { closeSheet(); await act("choose", item.id, { url: o.url, duration: o.duration, source: o.source }); go("queue"); }, { kind: "small" }));
  })));
}

// ---------- Biblioteca ----------
pages.library = () => {
  const root = h("div", {}, head("Biblioteca"), loading("Revisando tu música…"));
  attempt("library").then((lib) => {
    if (!lib || S.page !== "library") return;
    const withMusic = lib.folders.filter((f) => f.count), wrong = lib.folders.reduce((a, f) => a + (f.wrong || 0), 0);
    if (!lib.folders.length) return root.replaceChildren(head("Biblioteca"), empty("library", "Tu biblioteca está vacía", `Lo que descargues aparecerá aquí, ordenado por lista. Si ya tienes música, elige su carpeta.`, button("Elegir carpeta", pickDir)));
    root.replaceChildren(
      head("Biblioteca", `${songs(withMusic.reduce((a, f) => a + f.count, 0))} · ${size(withMusic.reduce((a, f) => a + f.size, 0))}`,
        withMusic.length ? button("Copiar a dispositivo", () => copySheet(withMusic), { kind: "primary", ico: "headphones" }) : "", iconButton("folder-open", "Abrir carpeta de música", () => attempt("open", "folder"), "round")),
      wrong ? h("div", { class: "banner" }, icon("triangle-alert"), h("div", { class: "grow" }, h("div", { class: "title" }, `${songs(wrong)} con largo distinto al de Spotify`), h("div", { class: "sub wrap" }, "Abre cada lista para bajarlas de nuevo en su versión correcta."))) : "",
      h("div", { class: "grid" }, lib.folders.map(albumCard)));
  });
  return root;
};
function albumCard(f) {
  const covers = f.covers || [];
  const info = !f.known ? [songs(f.count), ""] : f.wrong ? [`${f.wrong} con largo distinto`, "warn"] : f.new ? [`Faltan ${f.new} de ${f.total}`, ""] : [`${songs(f.count)}, completa`, "ok"];
  const open = () => (f.known ? showPreview(() => call("open_saved", f.name), "library")
    : openSheet(f.name, `${songs(f.count)} · ${size(f.size)}`, h("p", { class: "section-note" }, "Musa todavía no conoce esta lista. Abre su playlist desde Inicio y te dirá qué canciones faltan o tienen un largo distinto."),
      [button("Abrir carpeta", () => attempt("open", "folder", f.name), { ico: "folder-open" }), button("Ir a Inicio", () => { closeSheet(); go("home"); }, { kind: "primary" })]));
  return h("div", {}, h("button", { class: "album", type: "button", "aria-label": f.name, onclick: open },
    h("div", { class: "mosaic" + (covers.length < 4 ? " single" : "") }, covers.length < 4 ? icon("folder") : covers.map((u) => cover(u)))),
    h("div", { class: "album-row" }, h("div", { class: "grow" }, h("div", { class: "title" }, f.name), h("div", { class: "tag " + info[1], style: info[1] ? "" : "color:var(--label-2);font-weight:400" }, info[0])),
      f.count ? iconButton("folder-open", "Abrir carpeta", () => attempt("open", "folder", f.name)) : ""));
}
async function copySheet(folders) {
  const chosen = new Set(folders.map((f) => f.name));
  openSheet("Copiar a dispositivo", "", loading("Buscando dispositivos…"));
  const devices = (await attempt("devices")) || [];
  const start = async (dest) => { if (!chosen.size) return toast("Elige al menos una carpeta"); if (await attempt("copy", [...chosen], dest)) { S.copy = { running: true, done: 0, total: 0, name: "" }; copyProgress(); poll(true); } };
  openSheet("Copiar a dispositivo", "Se copia solo lo que falte. No se borra nada del dispositivo.", [
    h("section", {}, h("h3", { class: "section-title" }, "Carpetas"), h("div", { class: "list" }, folders.map((f) => {
      const box = h("input", { type: "checkbox", class: "pick", checked: true, "aria-label": f.name, onchange: () => (box.checked ? chosen.add(f.name) : chosen.delete(f.name)) });
      return h("label", { class: "row" }, h("span", { class: "grow" }, h("div", { class: "title" }, f.name), h("div", { class: "sub" }, `${songs(f.count)} · ${size(f.size)}`)), box);
    }))),
    h("section", {}, h("h3", { class: "section-title" }, "Destino"), h("div", { class: "list tiles" },
      devices.map((d) => h("button", { class: "row", type: "button", onclick: () => start(d.path) }, h("span", { class: "tile" }, icon("headphones")), h("span", { class: "grow" }, h("div", { class: "title" }, d.name), h("div", { class: "sub" }, `${d.path} · ${size(d.free)} libres`)), icon("chevron-right"))),
      h("button", { class: "row", type: "button", onclick: () => start("") }, h("span", { class: "tile" }, icon("folder")), h("span", { class: "grow title" }, "Elegir otra carpeta…"), icon("chevron-right"))),
      !devices.length ? h("p", { class: "section-note" }, "No veo ningún dispositivo. Conecta los audífonos por USB y vuelve a abrir esta ventana.") : ""),
  ]);
}
function copyProgress() {
  const c = S.copy, pct = c.total ? c.done / c.total : 0;
  let box = $("#copy-box");
  if (!box) {
    box = h("div", { class: "loading", id: "copy-box" }, h("span", { class: "title" }), h("span", { class: "bar", style: "width:80%" }, h("i")));
    openSheet("Copiando", "Puedes cerrar esta ventana; la copia sigue.", box, button("Detener", () => attempt("cancel_copy")));
  }
  $(".title", box).textContent = c.total ? `${c.name} · ${c.done} de ${c.total}` : `Revisando ${c.name}…`;
  $("i", box).style.transform = `scaleX(${pct})`;
}

// ---------- Ajustes ----------
async function pickDir() { const s = await attempt("pick_music_dir"); if (s) { S.settings = s; go(S.page); } }
pages.settings = () => {
  const s = S.settings;
  const set = async (key, value) => { const next = await attempt("set", key, value); if (next) { S.settings = next; applyTheme(); } };
  const row = (title, sub, control) => h(control.matches?.(".switch") ? "label" : "div", { class: "row" }, h("span", { class: "grow" }, h("div", { class: "title" }, title), sub && h("div", { class: "sub wrap" }, sub)), control);
  const pick = (key, options) => { const el = h("select", { "aria-label": key, onchange: () => set(key, options[el.selectedIndex][0]) }, options.map(([v, t]) => h("option", { value: v, selected: s[key] === v }, t))); return el; };
  const toggle = (key) => { const el = h("input", { type: "checkbox", class: "switch", role: "switch", checked: s[key], onchange: () => set(key, el.checked) }); return el; };
  const group = (title, note, ...rows) => h("section", {}, h("h2", { class: "section-title" }, title), h("div", { class: "list" }, rows), note && h("p", { class: "section-note" }, note));
  const tools = h("div", { id: "tools-box" }), sp = S.spotify;
  const leave = async () => { await attempt("spotify_disconnect"); S.spotify = { ...sp, connected: false, user: "" }; S.lists = null; go("settings"); toast("Cuenta desconectada", "Tu música sigue en su lugar."); };
  const root = h("div", {}, head("Ajustes"),
    group("Cuenta de Spotify", "Musa solo puede leer tus playlists. La sesión se guarda cifrada en este PC.",
      sp.connected ? row(sp.user || "Conectada", "Conectada", button("Desconectar", leave, { kind: "small" })) : row("Sin conectar", "", button("Conectar", connectSheet, { kind: "small" }))),
    group("Música", "MP3 equilibrado ocupa unos 6 MB por canción. Alta pesa cerca de un tercio más, pero el audio de origen es el mismo.",
      row("Carpeta", s.music_dir, button("Cambiar", pickDir, { kind: "small" })),
      row("Formato", "", pick("format", [["mp3", "MP3"], ["m4a", "M4A (AAC)"], ["ogg", "OGG"], ["flac", "FLAC"], ["wav", "WAV"]])),
      row("Calidad", "", pick("quality", [["high", "Alta"], ["balanced", "Equilibrada"], ["small", "Ocupar menos"]]))),
    group("Elegir la canción correcta", "Si ninguna versión cumple, la canción queda en «Con problemas» y puedes elegir a mano.",
      row("Diferencia de largo permitida", "Comparado con lo que dura en Spotify.", pick("duration_tolerance", [[4, "4 segundos"], [10, "10 segundos"], [20, "20 segundos"]])),
      row("Buscar en YouTube", "Cuando no está en YouTube Music.", toggle("use_youtube")),
      row("Buscar en SoundCloud", "Como último recurso.", toggle("use_soundcloud"))),
    group("Archivos", "",
      row("Incluir carátula", "", toggle("embed_cover")),
      row("Volumen parejo", "Todas las canciones suenan a un nivel similar. Tarda un poco más.", toggle("normalize")),
      row("Numerar según la lista", "Agrega 01, 02… al nombre, para reproductores que ordenan por nombre.", toggle("number_files"))),
    group("Descargas", "Tu sesión sirve para canciones con restricción de edad. Se lee en tu PC y solo se usa con YouTube. En Windows funciona mejor con Firefox.",
      row("Canciones a la vez", "Con más de 3, YouTube puede pedir pausas.", pick("workers", [[1, "1"], [2, "2"], [3, "3"], [4, "4"]])),
      row("Usar mi sesión de YouTube", "", pick("cookies", [["off", "No"], ["firefox", "Firefox"], ["edge", "Edge"], ["chrome", "Chrome"]]))),
    tools,
    group("Apariencia", "", row("Tema", "", pick("theme", [["auto", "Como Windows"], ["light", "Claro"], ["dark", "Oscuro"]]))),
    h("p", { class: "section-note" }, `Musa ${S.version}. Basada en HARMONI de Ssenseii, código abierto con licencia MIT. Úsala solo con música que tengas derecho a descargar.`),
    h("button", { class: "credit", type: "button", title: "Ver su portafolio", onclick: () => attempt("open", "author") }, icon("esteban"), "Desarrollado por Esteban"));
  drawTools(tools);
  return root;
};
function drawTools(box = $("#tools-box")) {
  if (!box) return;
  const i = S.install;
  box.replaceChildren(h("section", {}, h("h2", { class: "section-title" }, "Herramientas"), h("div", { class: "list" },
    S.tools.map((t) => h("div", { class: "row" }, h("span", { class: "grow" }, h("div", { class: "title" }, t.name), h("div", { class: "sub" }, t.what)), h("span", { class: "tag tnum " + (t.ok ? "ok" : "bad") }, t.ok ? t.version || "Lista" : "Falta"))),
    h("div", { class: "row" }, h("span", { class: "grow" }, h("div", { class: "title" }, "Mantener al día"), h("div", { class: "sub wrap" }, i.running ? `Descargando ${i.tool} · ${i.progress} %` : "YouTube cambia seguido; Musa las actualiza una vez al día.")),
      button(i.running ? "Actualizando…" : "Actualizar", async () => { if (await attempt("install")) { S.manualInstall = true; poll(true); } }, { kind: "small", disabled: i.running })))));
}

function applyTheme() { const t = S.settings.theme; t === "auto" ? document.documentElement.removeAttribute("data-theme") : (document.documentElement.dataset.theme = t); }

// ---------- Sincronización ----------
let timer = 0, polling = false;
async function poll(soon) {
  if (polling) return void (poll.again = poll.again || soon);
  polling = true;
  clearTimeout(timer);
  try { sync(await call("state", S.rev, S.epoch)); } catch (e) { console.warn(e); }
  polling = false;
  const busy = running() || S.install.running || S.copy.running || S.spotify.connecting || S.spotify.reading || (n("pending") && !S.paused);
  timer = setTimeout(poll, poll.again ? 0 : busy ? 350 : 1500);
  poll.again = false;
}
function sync(d) {
  const first = !S.epoch, wasLeft = running() + n("pending"), wasInstall = S.install, wasCopy = S.copy, wasSpotify = S.spotify;
  if (d.epoch !== S.epoch) S.items.clear();
  for (const i of d.items) {
    if (!first && i.status === "done" && S.items.get(i.id)?.status !== "done" && !i.match?.skipped) { S.doneAt.push(Date.now()); if (S.doneAt.length > 25) S.doneAt.shift(); }
    S.items.set(i.id, i);
  }
  if (d.order) { S.order = d.order; const keep = new Set(d.order); for (const id of S.items.keys()) if (!keep.has(id)) S.items.delete(id); }
  Object.assign(S, { epoch: d.epoch, rev: d.rev, counts: d.counts, paused: d.paused, cooldown: d.cooldown, install: d.install, copy: d.copy, spotify: d.spotify });
  if (Q && (d.items.length || d.order)) drawQueue(d.items);
  else if (Q && S.page === "queue") drawHero();

  const left = running() + n("pending"), total = S.order.length - n("cancelled"), done = n("done") + n("failed");
  if (!left || S.paused) S.doneAt = [];
  $("#nav-badge").hidden = !left; $("#nav-badge").textContent = left;
  $("#mini").hidden = !left;
  $("#mini-text").textContent = S.paused ? "En pausa" : "Descargando";
  $("#mini-sub").textContent = `${n("done")} de ${total}`;
  $("#mini-bar").style.transform = `scaleX(${total ? done / total : 0})`;
  if (wasLeft && !left && !first && n("done") && !d.spotify.reading) toast(n("failed") ? `Listo, ${n("failed")} con problemas` : "Descargas terminadas", S.page === "queue" ? "" : "Tu música está en la Biblioteca.");

  const moved = wasInstall.running !== d.install.running || wasInstall.progress !== d.install.progress || wasInstall.tool !== d.install.tool;
  if (moved) {
    if (wasInstall.running && !d.install.running) call("tools").then((t) => { S.tools = t; drawInstall(); drawTools(); if (S.manualInstall) { S.manualInstall = false; d.install.error ? toast(d.install.error.text, d.install.error.hint) : toast("Herramientas al día"); } });
    drawInstall(); drawTools();
  }
  drawReading();
  if (wasSpotify.reading && !d.spotify.reading) { readingDone(d.spotify.result); if (Q) { Q.heroKey = ""; drawHero(); } }
  if (wasSpotify.connecting && !d.spotify.connecting) {
    if ($("#connect-box")) closeSheet();
    if (d.spotify.accepted) { S.lists = null; go("spotify"); toast("Spotify conectado"); }
    else if (d.spotify.error) toast(d.spotify.error.text, d.spotify.error.hint);
  }
  if ($("#copy-box") && sheet.open && d.copy.running) copyProgress();
  if (wasCopy.running && !d.copy.running) {
    if ($("#copy-box")) closeSheet();
    const r = d.copy.result;
    if (d.copy.error) toast(d.copy.error.text, d.copy.error.hint);
    else if (r) toast(r.cancelled ? "Copia detenida" : r.copied ? `${songs(r.copied)} ${r.copied === 1 ? "copiada" : "copiadas"}` : "El dispositivo ya tenía todo");
  }
}

async function boot() {
  Object.assign(S, await call("boot"));
  applyTheme();
  go("home");
  poll();
  addEventListener("focus", async () => { if (S.page !== "home" || sheet.open) return; const f = await call("found").catch(() => null); if (f && JSON.stringify(f) !== JSON.stringify(S.found) && S.page === "home") { S.found = f; go("home"); } });
}
if (location.port === "8765") boot();
else if (inApp()) boot();
else addEventListener("pywebviewready", boot);
