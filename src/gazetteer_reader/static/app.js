// Gazetteer Reader front end. No dependencies; all data text goes through textContent.
"use strict";

const $ = (id) => document.getElementById(id);
const BATCH = 20;
const ID_RE = /^\d{1,19}$/;            // chapter ids can exceed 2^53: always strings
const SPACE_RE = /[ 　\t]+/g;      // layout spaces in the source text

const state = { chapter: null, pages: [], done: false, loading: false, token: 0,
                toc: { bookId: null, items: null }, marks: [], markAt: -1 };
const prefs = Object.assign({ mode: "h", font: 20, compact: false, theme: null },
  JSON.parse(localStorage.getItem("reader-prefs") || "{}"));

// ---------------------------------------------------------------- helpers

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

async function getJSON(url) {
  const r = await fetch(url, { headers: { Accept: "application/json" } });
  let body = null;
  try { body = await r.json(); } catch (_) { /* non-JSON */ }
  if (!r.ok) {
    const err = new Error((body && body.error && body.error.message) || `HTTP ${r.status}`);
    err.status = r.status;
    throw err;
  }
  return body;
}

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 1800);
}

function savePrefs() { localStorage.setItem("reader-prefs", JSON.stringify(prefs)); }

function pageRange(p) {
  if (!p || p.first == null) return "";
  return p.last != null && p.last !== p.first ? `第 ${p.first}–${p.last} 頁` : `第 ${p.first} 頁`;
}

function chapterHref(id) { return `?chapter=${encodeURIComponent(id)}`; }

// ---------------------------------------------------------------- preferences

function applyPrefs() {
  document.body.classList.toggle("vertical", prefs.mode === "v");
  $("mode-h").setAttribute("aria-pressed", String(prefs.mode !== "v"));
  $("mode-v").setAttribute("aria-pressed", String(prefs.mode === "v"));
  document.documentElement.style.setProperty("--font-size", `${prefs.font}px`);
  $("compact").setAttribute("aria-pressed", String(prefs.compact));
  const dark = prefs.theme ? prefs.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").setAttribute("aria-pressed", String(dark));
}

// ---------------------------------------------------------------- rendering

function renderLine(line) {
  // 【...】 marks interlinear notes in the source; show them smaller, keep the brackets.
  const p = el("p", "line");
  let rest = prefs.compact ? line.replace(SPACE_RE, "") : line;
  const re = /【[^】]*】/g;
  let at = 0, m;
  while ((m = re.exec(rest))) {
    if (m.index > at) p.append(document.createTextNode(rest.slice(at, m.index)));
    p.append(el("span", "note", m[0]));
    at = m.index + m[0].length;
  }
  if (at < rest.length) p.append(document.createTextNode(rest.slice(at)));
  return p;
}

function renderPage(pg) {
  const box = el("section", "page");
  box.dataset.page = pg.page;
  box.append(el("span", "page-no", `第 ${pg.page} 頁`));
  const lines = pg.text.replace(/\r\n?/g, "\n").replace(/^\n+|\n+$/g, "").split("\n");
  for (const line of lines) box.append(renderLine(line));
  return box;
}

function renderAllPages() {
  const text = $("text");
  text.replaceChildren(...state.pages.map(renderPage));
  highlight();
}

function renderHeader(ch) {
  const crumbs = $("crumbs");
  crumbs.replaceChildren(el("span", null, ch.book.title), ...ch.path.slice(0, -1).map((p) => el("span", null, p)));
  $("title").textContent = ch.title || "（無標題）";
  const meta = $("meta");
  meta.replaceChildren();
  const chip = (t, plain) => meta.append(el("span", plain ? "chip plain" : "chip", t));
  if (ch.book.period) chip(ch.book.period);
  if (ch.book.region && ch.book.region.length) chip(ch.book.region.join(" · "));
  if (ch.book.author) chip(ch.book.author);
  if (ch.book.edition) chip(ch.book.edition, true);
  const range = pageRange(ch.pages);
  if (range) chip(`${range}（共 ${ch.pages.count} 頁）`, true);
  chip(`章節 ${ch.id}`, true);
  document.title = `${ch.title} · ${ch.book.title} · 方志閱讀`;

  for (const [key, label] of [["prev", "上一章"], ["next", "下一章"]]) {
    const a = $(key), c = ch[key];
    a.hidden = !c;
    if (!c) continue;
    a.href = chapterHref(c.id);
    a.dataset.id = c.id;
    a.replaceChildren(el("small", null, label + (c.page != null ? ` · 第 ${c.page} 頁` : "")), document.createTextNode(c.title || c.id));
  }
}

// ---------------------------------------------------------------- loading

async function loadChapter(id, { push = false } = {}) {
  if (!ID_RE.test(id)) return showIntro(id ? "章節編號應為數字。" : "");
  const token = ++state.token;
  Object.assign(state, { chapter: null, pages: [], done: false, loading: false });
  $("error").hidden = true;
  $("intro").hidden = true;
  $("status").textContent = "載入中…";
  if (push) history.pushState({ id }, "", chapterHref(id));
  try {
    const ch = await getJSON(`/api/chapters/${id}`);
    if (token !== state.token) return;
    state.chapter = ch;
    renderHeader(ch);
    $("text").replaceChildren();
    $("chapter").hidden = false;
    window.scrollTo(0, 0);
    if (ch.pages.count === 0) {
      state.done = true;
      $("status").textContent = "此章節沒有對應的正文頁面。";
      $("more").hidden = true;
      return;
    }
    await loadMore();
    if (!$("toc").hidden) openToc();
  } catch (e) {
    if (token !== state.token) return;
    $("chapter").hidden = true;
    showError(e.status === 404 ? `找不到章節 ${id}。` : `載入失敗：${e.message}`);
  }
}

async function loadMore() {
  const ch = state.chapter;
  if (!ch || state.done || state.loading) return;
  state.loading = true;
  const token = state.token;
  $("status").textContent = "載入中…";
  try {
    const { pages } = await getJSON(`/api/chapters/${ch.id}/pages?offset=${state.pages.length}&limit=${BATCH}`);
    if (token !== state.token) return;
    state.pages.push(...pages);
    const text = $("text");
    for (const pg of pages) text.append(renderPage(pg));
    state.done = pages.length < BATCH || state.pages.length >= ch.pages.count;
    $("status").textContent = state.done ? "" : `已載入 ${state.pages.length} / ${ch.pages.count} 頁`;
    $("more").hidden = state.done;
    if ($("find").value) highlight();
  } catch (e) {
    if (token === state.token) $("status").textContent = `載入失敗：${e.message}`;
  } finally {
    if (token === state.token) state.loading = false;
  }
}

function showIntro(msg) {
  $("chapter").hidden = true;
  $("intro").hidden = false;
  $("status").textContent = "";
  if (msg) showError(msg); else $("error").hidden = true;
  document.title = "方志閱讀 · Gazetteer Reader";
}

function showError(msg) {
  $("status").textContent = "";
  const e = $("error");
  e.textContent = msg;
  e.hidden = false;
}

// ---------------------------------------------------------------- find (ignores layout spaces)

function highlight() {
  state.marks = [];
  state.markAt = -1;
  const q = $("find").value.replace(/\s+/g, "");
  if (!q) { $("find-count").textContent = ""; return; }
  for (const page of $("text").querySelectorAll(".page")) {
    // Collect characters of the page (skipping the page number and spaces) with their text nodes.
    const walker = document.createTreeWalker(page, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => n.parentElement.closest(".page-no") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
    const chars = [];
    for (let n; (n = walker.nextNode());) {
      const s = n.nodeValue;
      for (let i = 0; i < s.length; i++) if (!/\s/.test(s[i])) chars.push([n, i, s[i]]);
    }
    const flat = chars.map((c) => c[2]).join("");
    const hits = [];
    for (let i = flat.indexOf(q); i !== -1; i = flat.indexOf(q, i + q.length)) hits.push(i);
    // Wrap from the end so earlier offsets stay valid.
    const pageMarks = [];
    for (let h = hits.length - 1; h >= 0; h--) {
      const span = chars.slice(hits[h], hits[h] + q.length);
      const groups = [];
      for (const [node, idx] of span) {
        const g = groups[groups.length - 1];
        if (g && g.node === node) g.end = idx + 1; else groups.push({ node, start: idx, end: idx + 1 });
      }
      const marks = [];
      for (let g = groups.length - 1; g >= 0; g--) {
        const { node, start, end } = groups[g];
        const range = document.createRange();
        range.setStart(node, start);
        range.setEnd(node, end);
        const m = el("mark");
        range.surroundContents(m);
        marks.unshift(m);
      }
      pageMarks.unshift(marks);
    }
    state.marks.push(...pageMarks);
  }
  $("find-count").textContent = state.marks.length ? `${state.marks.length} 處` : "無結果";
  if (state.marks.length) step(1);
}

function step(dir) {
  if (!state.marks.length) return;
  if (state.markAt >= 0) state.marks[state.markAt].forEach((m) => m.classList.remove("now"));
  state.markAt = (state.markAt + dir + state.marks.length) % state.marks.length;
  const cur = state.marks[state.markAt];
  cur.forEach((m) => m.classList.add("now"));
  cur[0].scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
  $("find-count").textContent = `${state.markAt + 1} / ${state.marks.length} 處`;
}

// ---------------------------------------------------------------- contents

async function openToc() {
  const ch = state.chapter;
  if (!ch) return;
  $("toc").hidden = false;
  $("scrim").hidden = false;
  $("toc-title").textContent = ch.book.title;
  if (state.toc.bookId !== ch.book.id) {
    $("toc-list").replaceChildren(el("li", "muted", "載入中…"));
    try {
      const data = await getJSON(`/api/books/${encodeURIComponent(ch.book.id)}/chapters`);
      state.toc = { bookId: ch.book.id, items: data.chapters };
    } catch (e) {
      $("toc-list").replaceChildren(el("li", "muted", `載入失敗：${e.message}`));
      return;
    }
  }
  renderToc();
}

function renderToc() {
  const f = $("toc-filter").value.trim();
  const cur = state.chapter && state.chapter.id;
  const items = state.toc.items || [];
  const frag = document.createDocumentFragment();
  let current = null;
  for (const c of items) {
    if (f && !(c.title || "").includes(f)) continue;
    const a = el("a");
    a.href = chapterHref(c.id);
    a.dataset.id = c.id;
    a.style.paddingLeft = `${14 + Math.min(c.depth, 4) * 14}px`;
    a.append(el("span", null, c.title || c.id));
    if (c.page != null) a.append(el("span", "p", String(c.page)));
    if (c.id === cur) { a.setAttribute("aria-current", "true"); current = a; }
    const li = el("li");
    li.append(a);
    frag.append(li);
  }
  $("toc-list").replaceChildren(frag);
  if (current) current.scrollIntoView({ block: "center" });
}

function closeToc() {
  $("toc").hidden = true;
  $("scrim").hidden = true;
}

// ---------------------------------------------------------------- citation

function citation() {
  const ch = state.chapter;
  const b = ch.book;
  const path = ch.path[0] === b.title ? ch.path.slice(1) : ch.path;
  const parts = [`《${b.title}》`];
  if (b.period) parts[0] += `（${b.period}）`;
  if (path.length) parts.push(path.join(" · "));
  const range = pageRange(ch.pages);
  if (range) parts.push(range);
  return `${parts.join("，")}。${location.href}`;
}

async function copyText(s) {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(s); return true; }
  } catch (_) { /* fall back */ }
  const ta = el("textarea");
  ta.value = s;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.append(ta);
  ta.select();
  const ok = document.execCommand("copy");
  ta.remove();
  return ok;
}

// ---------------------------------------------------------------- wiring

function navigate(e) {
  const a = e.target.closest("a[data-id]");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
  e.preventDefault();
  closeToc();
  loadChapter(a.dataset.id, { push: true });
}

function init() {
  applyPrefs();
  $("mode-h").onclick = () => { prefs.mode = "h"; savePrefs(); applyPrefs(); };
  $("mode-v").onclick = () => { prefs.mode = "v"; savePrefs(); applyPrefs(); };
  $("font-down").onclick = () => { prefs.font = Math.max(14, prefs.font - 2); savePrefs(); applyPrefs(); };
  $("font-up").onclick = () => { prefs.font = Math.min(36, prefs.font + 2); savePrefs(); applyPrefs(); };
  $("compact").onclick = () => { prefs.compact = !prefs.compact; savePrefs(); applyPrefs(); renderAllPages(); };
  $("theme").onclick = () => {
    prefs.theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    savePrefs(); applyPrefs();
  };
  $("more").onclick = loadMore;
  new IntersectionObserver((es) => { if (es.some((x) => x.isIntersecting)) loadMore(); }).observe($("more"));

  let findTimer;
  $("find").addEventListener("input", () => { clearTimeout(findTimer); findTimer = setTimeout(renderAllPages, 200); });
  $("find").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); step(e.shiftKey ? -1 : 1); } });
  $("find-next").onclick = () => step(1);
  $("find-prev").onclick = () => step(-1);
  $("cite").onclick = async () => toast((await copyText(citation())) ? "已複製引用" : "複製失敗");

  $("toc-open").onclick = () => ($("toc").hidden ? openToc() : closeToc());
  $("toc-close").onclick = closeToc;
  $("scrim").onclick = closeToc;
  $("toc-filter").addEventListener("input", renderToc);
  document.addEventListener("click", navigate);

  $("goto").addEventListener("submit", (e) => { e.preventDefault(); loadChapter($("goto-id").value.trim(), { push: true }); });
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "Escape") return closeToc();
    if (e.key === "/") { e.preventDefault(); return $("find").focus(); }
    const ch = state.chapter;
    if (!ch || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    // Horizontal text reads left to right; vertical text reads right to left.
    const forward = (e.key === "ArrowRight") !== (prefs.mode === "v");
    const target = forward ? ch.next : ch.prev;
    if (target) loadChapter(target.id, { push: true });
  });
  window.addEventListener("popstate", () => route());
  route();
}

function route() {
  const id = new URLSearchParams(location.search).get("chapter");
  if (id) loadChapter(id.trim()); else showIntro("");
}

init();
