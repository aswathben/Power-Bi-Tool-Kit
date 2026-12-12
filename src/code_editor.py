"""A small code editor/viewer for TMDL and JSON (PBIR/PBIP), built on Streamlit's
components v2. No extra packages and nothing loaded from the internet.

* Outline mode: syntax colours, line numbers, indentation guides, and fold arrows
  to collapse or expand any indented block (plus collapse-all / level buttons).
* Edit mode: the same colours while typing; Tab / Shift+Tab indent, Enter keeps
  the indentation, Ctrl/Cmd+S saves. Changes are sent back when you save or
  click outside the editor.
"""

import streamlit as st

CSS = r"""
:host { display:block; }
.ed { border:1px solid #D5D8DC; border-radius:12px; overflow:hidden; background:#fff; font-family:"Source Sans Pro","Segoe UI",system-ui,sans-serif; }
.bar { display:flex; align-items:center; gap:6px; padding:7px 8px; border-bottom:1px solid #E7E9EC; background:#FAFAFB; flex-wrap:wrap; }
.seg { display:flex; border:1px solid #D5D8DC; border-radius:8px; overflow:hidden; }
.seg button, .btn { border:none; background:#fff; font:inherit; font-size:12.5px; color:#4A4E55; padding:5px 10px; cursor:pointer; }
.seg button + button { border-left:1px solid #E7E9EC; }
.seg button.on { background:#FDECEC; color:#A8121A; font-weight:700; }
.btn { border:1px solid #D5D8DC; border-radius:8px; }
.btn:hover, .seg button:hover { background:#F4F5F7; }
.btn.primary { background:#D71920; color:#fff; border-color:#D71920; font-weight:600; }
.btn.primary:hover { background:#A8121A; }
.btn[disabled] { opacity:.45; cursor:default; }
.info { margin-left:auto; font-size:12px; color:#80858D; }
.dirty { color:#A8121A; font-weight:700; }
.scroll { overflow:auto; position:relative; background:#fff; }
.code { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:12.5px; line-height:20px; tab-size:4; -moz-tab-size:4; }
.row { display:flex; min-height:20px; }
.row:hover { background:#FAFAFB; }
.gut { flex:none; width:64px; display:flex; align-items:center; justify-content:flex-end; gap:2px; padding-right:8px; color:#B4B8BE;
  user-select:none; position:sticky; left:0; background:inherit; background:#fff; border-right:1px solid #F0F1F3; }
.row:hover .gut { background:#FAFAFB; }
.tog { width:16px; height:16px; display:inline-flex; align-items:center; justify-content:center; border-radius:4px; cursor:pointer; color:#80858D; font-size:10px; }
.tog:hover { background:#FDECEC; color:#D71920; }
.txt { white-space:pre; padding-left:10px; flex:1; position:relative; }
.wrap .txt { white-space:pre-wrap; word-break:break-word; }
.pill { display:inline-block; margin-left:8px; padding:0 7px; border-radius:999px; background:#F2F3F5; color:#80858D; font-size:11px; cursor:pointer; }
.pill:hover { background:#FDECEC; color:#A8121A; }
.guide { position:absolute; top:0; bottom:0; width:1px; background:#EEF0F2; }
.k { color:#D71920; font-weight:700; } .n { color:#1E2024; font-weight:700; } .p { color:#5B6B82; } .s { color:#16803C; }
.c { color:#9A9EA5; font-style:italic; } .num { color:#2563EB; } .f { color:#7C3AED; } .col { color:#0E7490; } .q { color:#1E2024; font-weight:600; }
.jk { color:#A8121A; } .b { color:#7C3AED; } .pu { color:#9A9EA5; }
.edit { position:relative; display:flex; }
.lines { flex:none; width:64px; text-align:right; padding:0 10px 0 0; color:#B4B8BE; user-select:none; border-right:1px solid #F0F1F3; background:#fff; }
.area { position:relative; flex:1; }
.area pre, .area textarea { margin:0; padding:0 10px; border:0; white-space:pre; overflow:hidden; box-sizing:border-box; width:100%; }
.area pre { position:absolute; inset:0; pointer-events:none; }
.area textarea { position:relative; display:block; resize:none; outline:none; background:transparent; color:transparent; caret-color:#1E2024;
  min-height:100%; overflow:hidden; }
.area textarea::selection { background:rgba(215,25,32,.18); color:transparent; }
.wrap .area pre, .wrap .area textarea { white-space:pre-wrap; word-break:break-word; }
"""

JS = r"""
const STORE = (globalThis.__pbxEditors = globalThis.__pbxEditors || {});
const esc = s => s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
const KW = /^(\s*)(createOrReplace|table|column|measure|partition|relationship|role|model|database|ref|hierarchy|level|annotation|expression|tablePermission|calculationGroup|calculationItem|perspective|perspectiveTable|perspectiveColumn|perspectiveMeasure|culture|linguisticMetadata|dataAccessOptions|extendedProperty|queryGroup|cultureInfo|translation)\b(.*)$/;

function hlExpr(s) {
  // DAX / M / generic: strings, 'names', [cols], numbers, FUNCTIONS(
  let out = '', m, re = /("(?:[^"]|"")*")|('(?:[^']|'')*')|(\[[^\]]*\])|(\/\/.*$|--.*$)|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_][A-Za-z0-9_.]*(?=\s*\())/g, last = 0;
  while ((m = re.exec(s))) {
    out += esc(s.slice(last, m.index));
    const t = esc(m[0]);
    out += m[1] ? `<span class="s">${t}</span>` : m[2] ? `<span class="q">${t}</span>` : m[3] ? `<span class="col">${t}</span>` :
           m[4] ? `<span class="c">${t}</span>` : m[5] ? `<span class="num">${t}</span>` : `<span class="f">${t}</span>`;
    last = m.index + m[0].length;
  }
  return out + esc(s.slice(last));
}
function hlTmdl(line) {
  const t = line.trim();
  if (t.startsWith('///') || t.startsWith('//')) return `<span class="c">${esc(line)}</span>`;
  let m = line.match(KW);
  if (m) {
    const rest = m[3]; const eq = rest.search(/\s=(\s|$)/);
    const name = eq >= 0 ? rest.slice(0, eq) : rest, tail = eq >= 0 ? rest.slice(eq) : '';
    return `${esc(m[1])}<span class="k">${m[2]}</span><span class="n">${esc(name)}</span>${hlExpr(tail)}`;
  }
  m = line.match(/^(\s*)([A-Za-z][A-Za-z0-9]*)(\s*:\s?)(.*)$/);
  if (m && !/[\(\[]/.test(m[2])) {
    const v = m[4]; const val = /^(true|false)$/i.test(v.trim()) ? `<span class="b">${esc(v)}</span>` : /^-?\d/.test(v.trim()) ? `<span class="num">${esc(v)}</span>` : hlExpr(v);
    return `${esc(m[1])}<span class="p">${esc(m[2])}</span>${esc(m[3])}${val}`;
  }
  m = line.match(/^(\s*)([a-z][A-Za-z]*)\s*(=?)\s*$/);
  if (m) return `${esc(m[1])}<span class="p">${esc(m[2])}</span>${m[3] ? ' =' : ''}`;
  return hlExpr(line);
}
function hlJson(line) {
  return esc(line)
    .replace(/(&quot;|")((?:[^"\\]|\\.)*)"(\s*:)/g, '<span class="jk">"$2"</span><span class="pu">$3</span>')
    .replace(/:\s*"((?:[^"\\]|\\.)*)"/g, (a, b) => `: <span class="s">"${b}"</span>`)
    .replace(/^(\s*)"((?:[^"\\]|\\.)*)"(,?)$/g, '$1<span class="s">"$2"</span>$3')
    .replace(/\b(true|false|null)\b/g, '<span class="b">$1</span>')
    .replace(/(:\s*|\[\s*|,\s*|^\s*)(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?=\s*[,\]\}]|\s*$)/g, '$1<span class="num">$2</span>');
}
const width = (s, lang) => { let w = 0; for (const ch of s) { if (ch === '\t') w += 4; else if (ch === ' ') w += 1; else break; } return w; };

function folds(lines, lang) {
  const ends = {};
  const ind = lines.map(l => l.trim() ? width(l, lang) : -1);
  for (let i = 0; i < lines.length; i++) {
    if (ind[i] < 0) continue;
    let j = i + 1, last = i;
    while (j < lines.length && (ind[j] < 0 || ind[j] > ind[i])) { if (ind[j] >= 0) last = j; j++; }
    if (lang === 'json' && j < lines.length && ind[j] === ind[i] && /^\s*[\]\}]/.test(lines[j]) && /[\[\{]\s*$/.test(lines[i])) last = j;
    if (last > i) ends[i] = last;
  }
  return ends;
}

export default function (component) {
  const { data, parentElement, setStateValue } = component;
  const id = data.id;
  let S = STORE[id];
  if (!S || S.version !== data.version) {
    S = STORE[id] = { version: data.version, text: data.text, folded: new Set(), mode: S ? S.mode : 'view', wrap: false, dirty: false };
  }
  const lang = data.lang === 'json' ? 'json' : 'tmdl';
  const hl = lang === 'json' ? hlJson : hlTmdl;
  const unit = lang === 'json' ? 2 : 4;
  const H = data.height || 520;

  let root = parentElement.querySelector('.ed');
  if (root) root.remove();
  root = document.createElement('div');
  root.className = 'ed';
  root.innerHTML = `<div class="bar">
      <div class="seg"><button data-m="view">Outline</button><button data-m="edit">Edit</button></div>
      <button class="btn" data-a="collapse" title="Collapse every block">Collapse all</button>
      <button class="btn" data-a="l1" title="Show top level only">Level 1</button>
      <button class="btn" data-a="l2" title="Show two levels">Level 2</button>
      <button class="btn" data-a="expand" title="Expand everything">Expand all</button>
      ${lang === 'json' ? '<button class="btn" data-a="fmt" title="Re-indent the JSON">Format JSON</button>' : ''}
      <button class="btn" data-a="wrap" title="Wrap long lines">Wrap</button>
      <button class="btn primary" data-a="save" title="Send your changes to the app (Ctrl/Cmd+S)">Save</button>
      <span class="info"></span></div>
    <div class="scroll code" style="height:${H}px"></div>`;
  parentElement.appendChild(root);
  const scroll = root.querySelector('.scroll'), info = root.querySelector('.info');

  function setInfo() {
    const n = S.text.split('\n').length;
    info.innerHTML = (S.dirty ? '<span class="dirty">● Unsaved · </span>' : '') + `${n} lines`;
  }
  function save() {
    if (!S.dirty) return;
    S.dirty = false; setInfo();
    setStateValue('text', S.text);
  }

  function renderView() {
    const lines = S.text.split('\n'), ends = folds(lines, lang);
    let html = '', hideUntil = -1;
    for (let i = 0; i < lines.length; i++) {
      if (i <= hideUntil) continue;
      const foldable = ends[i] !== undefined, closed = foldable && S.folded.has(i);
      const w = lines[i].trim() ? width(lines[i], lang) : 0;
      let guides = '';
      for (let g = unit; g <= w; g += unit) guides += `<span class="guide" style="left:calc(10px + ${g - unit}ch)"></span>`;
      const tog = foldable ? `<span class="tog" data-l="${i}">${closed ? '▶' : '▼'}</span>` : '<span style="width:16px"></span>';
      const pill = closed ? `<span class="pill" data-l="${i}">… ${ends[i] - i} lines</span>` : '';
      html += `<div class="row"><div class="gut">${i + 1}${tog}</div><div class="txt">${guides}${hl(lines[i]) || ' '}${pill}</div></div>`;
      if (closed) hideUntil = ends[i];
    }
    scroll.innerHTML = html;
    scroll.querySelectorAll('[data-l]').forEach(el => el.onclick = () => {
      const l = +el.dataset.l; S.folded.has(l) ? S.folded.delete(l) : S.folded.add(l); const top = scroll.scrollTop; renderView(); scroll.scrollTop = top;
    });
  }

  function renderEdit() {
    scroll.innerHTML = `<div class="edit"><div class="lines"></div><div class="area"><pre></pre><textarea spellcheck="false" autocomplete="off" autocapitalize="off"></textarea></div></div>`;
    const ta = scroll.querySelector('textarea'), pre = scroll.querySelector('pre'), nums = scroll.querySelector('.lines');
    ta.value = S.text;
    const paint = () => {
      const lines = ta.value.split('\n');
      pre.innerHTML = lines.map(l => hl(l) || ' ').join('\n') + '\n';
      nums.innerHTML = lines.map((_, i) => i + 1).join('<br>');
      ta.style.height = 'auto'; ta.style.height = Math.max(ta.scrollHeight, H) + 'px';
    };
    paint();
    ta.addEventListener('input', () => { S.text = ta.value; S.dirty = true; S.folded.clear(); paint(); setInfo(); });
    ta.addEventListener('blur', save);
    ta.addEventListener('keydown', e => {
      const ind = lang === 'json' ? '  ' : '\t';
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); S.text = ta.value; save(); return; }
      if (e.key === 'Tab') {
        e.preventDefault();
        const v = ta.value, a = ta.selectionStart, b = ta.selectionEnd;
        const ls = v.lastIndexOf('\n', a - 1) + 1;
        if (a === b && !e.shiftKey) { ta.setRangeText(ind, a, b, 'end'); }
        else {
          const le = v.indexOf('\n', b - (b > a && v[b - 1] === '\n' ? 1 : 0)); const end = le < 0 ? v.length : le;
          const block = v.slice(ls, end).split('\n');
          const out = block.map(l => e.shiftKey ? (l.startsWith(ind) ? l.slice(ind.length) : l.replace(/^[ \t]/, '')) : ind + l).join('\n');
          ta.setRangeText(out, ls, end, 'preserve'); ta.selectionStart = ls; ta.selectionEnd = ls + out.length;
        }
        ta.dispatchEvent(new Event('input'));
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const v = ta.value, a = ta.selectionStart;
        const ls = v.lastIndexOf('\n', a - 1) + 1, line = v.slice(ls, a);
        let lead = (line.match(/^[ \t]*/) || [''])[0];
        if (/[\{\[\(]\s*$/.test(line) || (lang === 'tmdl' && /=\s*$/.test(line))) lead += ind;
        ta.setRangeText('\n' + lead, a, ta.selectionEnd, 'end');
        ta.dispatchEvent(new Event('input'));
      }
    });
  }

  function render() {
    root.querySelectorAll('.seg button').forEach(b => b.classList.toggle('on', b.dataset.m === S.mode));
    root.querySelectorAll('[data-a=collapse],[data-a=l1],[data-a=l2],[data-a=expand]').forEach(b => b.disabled = S.mode !== 'view');
    root.classList.toggle('wrap', S.wrap);
    S.mode === 'view' ? renderView() : renderEdit();
    setInfo();
  }
  function foldToLevel(maxLevel) {
    const lines = S.text.split('\n'), ends = folds(lines, lang);
    S.folded = new Set(Object.keys(ends).map(Number).filter(i => maxLevel === 0 || Math.floor(width(lines[i], lang) / unit) >= maxLevel - 1 + (lang === 'json' ? 1 : 0)));
  }
  root.querySelectorAll('.seg button').forEach(b => b.onclick = () => { if (S.mode === 'edit') save(); S.mode = b.dataset.m; render(); });
  root.querySelector('[data-a=collapse]').onclick = () => { foldToLevel(0); renderView(); };
  root.querySelector('[data-a=l1]').onclick = () => { foldToLevel(1); renderView(); };
  root.querySelector('[data-a=l2]').onclick = () => { foldToLevel(2); renderView(); };
  root.querySelector('[data-a=expand]').onclick = () => { S.folded.clear(); renderView(); };
  root.querySelector('[data-a=wrap]').onclick = () => { S.wrap = !S.wrap; render(); };
  root.querySelector('[data-a=save]').onclick = () => { save(); };
  const fmt = root.querySelector('[data-a=fmt]');
  if (fmt) fmt.onclick = () => {
    try { S.text = JSON.stringify(JSON.parse(S.text), null, 2); S.dirty = true; render(); save(); }
    catch (err) { info.innerHTML = `<span class="dirty">Not valid JSON: ${esc(String(err.message))}</span>`; }
  };
  render();
  return () => { if (S.dirty) save(); };
}
"""

_EDITOR = st.components.v2.component("pbix_code_editor", css=CSS, js=JS, isolate_styles=True)


def code_editor(text: str, lang: str, key: str, height: int = 520, version: str = "") -> str:
    """Show the editor and return the latest saved text (the original text until the user saves)."""
    res = _EDITOR(key=key, data={"id": key, "text": text, "lang": lang, "height": height, "version": version},
                  default={"text": text}, height=height + 48, on_text_change=lambda: None)
    out = getattr(res, "text", None) if res is not None else None
    return out if isinstance(out, str) else text
