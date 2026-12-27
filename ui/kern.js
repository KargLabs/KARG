// KARG window: talks to the local backend over /api (token from the launch URL) and an event stream.
const qs = new URLSearchParams(location.search);
const TOKEN = qs.get('token') || sessionStorage.getItem('kern-token') || 'dev';
sessionStorage.setItem('kern-token', TOKEN);
const $ = (id) => document.getElementById(id);
const log = $('log'), scroller = $('scroll'), input = $('input');
const native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.kern;

let phase = 'loading', busy = false, cur = null, curText = '', reading = null, tools = {};

// ---------- tiny, safe markdown ----------
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function inline(s) {
  return s.replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2">$1</a>')
    .replace(/(^|\s)(https?:\/\/[^\s<]+[^\s<.,)])/g, '$1<a href="$2">$2</a>');
}
function md(src) {
  const out = []; const parts = src.split(/```/);
  parts.forEach((p, i) => {
    if (i % 2) { const nl = p.indexOf('\n'); out.push(`<pre><code>${esc(nl >= 0 ? p.slice(nl + 1) : p).replace(/\n$/, '')}</code></pre>`); return; }
    let list = null, para = [];
    const flush = () => { if (para.length) out.push(`<p>${para.map(inline).join('<br>')}</p>`); para = []; };
    for (const raw of esc(p).split('\n')) {
      const line = raw.trimEnd(); let m;
      if (!line.trim()) { flush(); if (list) { out.push(`</${list}>`); list = null; } continue; }
      if ((m = line.match(/^\s*(?:[-*]|(\d{1,9})[.)])\s+(.*)/))) {
        flush();
        const ordered = m[1] !== undefined;
        const type = ordered ? 'ol' : 'ul';
        const number = Number(m[1]);
        // Paragraphs and code fences split lists. Keep the original starting number.
        const opening = list !== type;
        if (opening) {
          if (list) out.push(`</${list}>`);
          out.push(ordered ? `<ol start="${number}">` : '<ul>');
          list = type;
        }
        // Repeated "1." markers use Markdown's automatic numbering.
        const value = ordered && !opening && number !== 1 ? ` value="${number}"` : '';
        out.push(`<li${value}>${inline(m[2])}</li>`);
        continue;
      }
      if (list) { out.push(`</${list}>`); list = null; }
      if ((m = line.match(/^(#{1,3})\s+(.*)/))) { flush(); out.push(`<h3>${inline(m[2])}</h3>`); }
      else para.push(line);
    }
    flush(); if (list) out.push(`</${list}>`);
  });
  return out.join('');
}

// ---------- drawing ----------
const nearBottom = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 140;
function stick(force) { if (force || nearBottom()) requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; }); }
function add(el) { $('empty') && $('empty').remove(); log.appendChild(el); return el; }
function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

function userMsg(text, images, files, into) {
  const m = el('div', 'msg user');
  if (images && images.length) {
    const row = el('div', 'pics'); m.appendChild(row);
    images.filter(Boolean).forEach((src) => { const i = el('img'); i.src = src; i.alt = 'Attached picture'; row.appendChild(i); });
  }
  (files || []).forEach((f) => { const c = el('div', 'filechip'); c.textContent = '📄 ' + f; m.appendChild(c); });
  if (text) { const b = el('div', 'bubble'); b.textContent = text; m.appendChild(b); }
  into ? into.appendChild(m) : add(m); stick(true); return m;
}
// ---- sent while KARG is working: shown at once under the reply, moved into the chat when KARG reads it ----
const waitBox = $('waiting');
function drawWaiting() {
  const n = waitBox.querySelectorAll('.msg').length; waitBox.hidden = !n; waitBox.querySelector('.hint')?.remove();
  if (n) waitBox.appendChild(el('p', 'hint')).textContent = n > 1 ? 'KARG will read these at its next break' : 'KARG will read this at its next break';
  stick(true);
}
function waitingMsg(m) { if (!waitBox.querySelector(`[data-id="${m.id}"]`)) userMsg(m.text, [], m.files, waitBox).dataset.id = m.id; drawWaiting(); }
function kernMsg() { cur = add(el('div', 'msg kern', '<div class="body cursor"></div>')); curText = ''; return cur; }
// ---- feel: steady typing instead of bursts, and an instant "working" sign (both can be switched off in the Speed menu) ----
const feel = { smooth: localStorage.getItem('kern.smooth') !== '0', deeper: localStorage.getItem('kern.deeper') !== '0' };
let qtxt = '', qtimer = null;
function appendReply(part) {
  if (!cur) kernMsg();
  const body = cur.querySelector('.body');
  const paragraph = body.lastElementChild;
  // Append ordinary prose directly. Reparse when a Markdown construct could change.
  const plain = paragraph?.tagName === 'P' && paragraph.lastChild?.nodeType === Node.TEXT_NODE
    && /^ *[a-zA-Z0-9]+(?: [a-zA-Z0-9]+)*$/.test(part)
    && /[a-zA-Z0-9]$/.test(curText) && !/https?:\/\/\S*$/.test(curText);
  curText += part;
  if (plain) paragraph.lastChild.appendData(part);
  else body.innerHTML = md(curText);
  stick();
}
function drain(all) {
  if (!qtxt) { clearInterval(qtimer); qtimer = null; return; }
  let n = all ? qtxt.length : Math.min(qtxt.length, Math.max(3, Math.ceil(qtxt.length / 10)));
  if (!all) { const sp = qtxt.indexOf(' ', n); n = sp < 0 ? (qtxt.length < 40 ? n : qtxt.length) : sp + 1; }   // whole words at a time
  if (!all && n >= qtxt.length && qtxt.length >= 40 && !/\s$/.test(qtxt)) n = Math.max(0, qtxt.lastIndexOf(' ') + 1) || qtxt.length;
  const part = qtxt.slice(0, n); qtxt = qtxt.slice(n);
  appendReply(part);
  if (!qtxt) { clearInterval(qtimer); qtimer = null; }
}
function flushText() { if (qtxt) drain(true); }
function instant() {                                     // shown the moment you send, gone when the first word or tool arrives
  if (prepEl || cur) return;
  prepEl = add(el('div', 'tool running', '<button type="button" tabindex="-1"><span class="ic">…</span><span class="arg">Thinking</span><span class="state"></span></button>')); stick(true);
}
function deeperButton() {
  if (!feel.deeper || !cur) return; const host = cur;
  const b = el('button', 'deeper'); b.type = 'button'; b.textContent = 'Go deeper';
  b.onclick = () => { b.remove(); input.value = 'Go deeper on that: give me the fuller explanation.'; submit(); };
  host.appendChild(b);
}
function closeMsg() {
  flushText();
  if (!cur) return; const b = cur.querySelector('.body'); b.classList.remove('cursor');
  if (!curText.trim()) cur.remove(); cur = null; curText = '';
}
function text(delta) {
  clearReading(); if (prepEl) { prepEl.remove(); prepEl = null; }
  if (!feel.smooth || (!curText && !qtxt)) { appendReply(delta); return; }
  if (!cur) kernMsg(); qtxt += delta; if (!qtimer) qtimer = setInterval(() => drain(false), 70);
}
const ICON = { list_dir: '▤', read_file: '¶', write_file: '+', edit_file: '±', make_design: '◆', make_picture: '◆', run: '›', web_search: '⌕', fetch_url: '↗', use_skill: '✦', search_files: '⌕', delete_file: '−' };
const VERB = { list_dir: 'List', read_file: 'Read', write_file: 'Write', edit_file: 'Edit', make_design: 'Image', make_picture: 'Picture', run: 'Run', web_search: 'Search', fetch_url: 'Open', search_files: 'Search', delete_file: 'Delete' };
function mainArg(a) { const v = a.kind && !a.command && !a.path ? [a.name, a.kind].filter(Boolean).join(', ') : a.command || a.path || a.query || a.url || a.name || a.element || a.text || Object.values(a)[0] || ''; return typeof v === 'string' ? v : JSON.stringify(v); }
function pretty(n) { return String(n || '').replace(/^browser_/, '').replace(/[_.]/g, ' '); }
const verb = (n) => VERB[n] || (n && n.startsWith('browser_') ? 'Browser' : n === 'use_skill' ? 'Skill' : pretty(n));
let prepEl = null;
function prep() {
  closeMsg(); clearReading(); if (prepEl) return;
  prepEl = add(el('div', 'tool running', '<button type="button" tabindex="-1"><span class="ic">…</span><span class="arg">Choosing the next step</span><span class="state"></span></button>')); stick();
}
function tool(ev) {
  closeMsg(); clearReading(); if (prepEl) { prepEl.remove(); prepEl = null; }
  const t = el('div', 'tool running');
  t.innerHTML = `<button type="button" aria-expanded="false"><span class="ic">${ICON[ev.name] || '•'}</span><span class="name">${esc(verb(ev.name) || 'tool')}</span><span class="arg">${esc((ev.name || '').startsWith('browser_') ? pretty(ev.name) + '  ' + String(mainArg(ev.args || {})) : String(mainArg(ev.args || {})))}</span><span class="state">Working</span></button><pre></pre>`;
  t.querySelector('button').onclick = () => { t.classList.toggle('open'); t.querySelector('button').setAttribute('aria-expanded', t.classList.contains('open')); };
  tools[ev.id] = t; add(t); stick(); if (ev.name === 'make_picture') painting(t);
}
// a picture takes the better part of a minute: count the seconds, so it is clear that something is happening
function painting(t) {
  const from = Date.now(), s = t.querySelector('.state'), box = t.appendChild(el('div', 'painting', '<span>Painting your picture. This takes about a minute.</span>'));
  const id = setInterval(() => {
    if (!t.classList.contains('running') || !t.isConnected && Date.now() - from > 5000) { clearInterval(id); box.remove(); return; }
    box.hidden = t.classList.contains('ask'); if (!box.hidden) s.textContent = `${Math.round((Date.now() - from) / 1000)} s`;
  }, 500);
}
// ---- files KARG made: open, preview or save a copy without going into Finder ----
const fileUrl = (p, dl) => `/api/file?token=${encodeURIComponent(TOKEN)}&path=${encodeURIComponent(p)}${dl ? '&download=1' : ''}`;
const baseName = (p) => p.split('/').pop();
function fileAct(action, path) {
  if (native) native.postMessage({ action, path });
  else if (action === 'saveCopy') { const a = el('a'); a.href = fileUrl(path, true); a.download = baseName(path); a.click(); }
  else window.open(fileUrl(path), '_blank');
}
function fileCard(toolEl, path) {
  const name = baseName(path), c = el('div', 'filecard', '<button type="button" class="fname"></button><span class="fact"></span>');
  c.querySelector('.fname').textContent = '📄 ' + name; c.querySelector('.fname').title = path; c.querySelector('.fname').onclick = () => viewFile(path);
  const act = c.querySelector('.fact');
  [['Open', () => fileAct('openFile', path)], ...(native ? [['Show in Finder', () => fileAct('revealFile', path)]] : []), ['Save a copy', () => fileAct('saveCopy', path)]].forEach(([t, f]) => {
    const b = el('button', 'flink'); b.type = 'button'; b.textContent = t; b.onclick = f; act.appendChild(b);
  });
  toolEl.after(c);
  const arg = toolEl.querySelector('.arg'); if (arg) { arg.classList.add('flinkarg'); arg.onclick = (e) => { e.stopPropagation(); viewFile(path); }; }
}
async function viewFile(path) {
  document.querySelectorAll('.viewer').forEach((v) => v.remove());
  const v = el('div', 'viewer', '<div class="vbox"><div class="vbar"><span class="vname"></span><span class="vacts"></span><button type="button" class="vclose" aria-label="Close">✕</button></div><div class="vbody"></div></div>');
  v.querySelector('.vname').textContent = baseName(path); const body = v.querySelector('.vbody'), acts = v.querySelector('.vacts');
  [['Open', 'openFile'], ['Save a copy', 'saveCopy']].forEach(([t, a]) => { const b = el('button', 'flink'); b.type = 'button'; b.textContent = t; b.onclick = () => fileAct(a, path); acts.appendChild(b); });
  const close = () => { v.remove(); document.removeEventListener('keydown', esc2); }; const esc2 = (e) => { if (e.key === 'Escape') close(); };
  v.querySelector('.vclose').onclick = close; v.onclick = (e) => { if (e.target === v) close(); }; document.addEventListener('keydown', esc2);
  document.body.appendChild(v);
  const ext = (path.split('.').pop() || '').toLowerCase();
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(ext)) { const i = el('img'); i.src = fileUrl(path); body.appendChild(i); }
  else if (ext === 'pdf') { const f = el('iframe'); f.src = fileUrl(path); body.appendChild(f); }
  else if (['docx', 'xlsx', 'pptx', 'zip', 'doc', 'xls'].includes(ext)) body.appendChild(el('div', 'vnote', 'This kind of file opens in its own app. Use Open above.'));
  else {
    try {
      const r = await fetch(fileUrl(path)); if (!r.ok) throw 0; const t = await r.text();
      if (['md', 'markdown'].includes(ext)) { const d = el('div', 'vmd'); d.innerHTML = md(t); body.appendChild(d); }
      else { const pre = el('pre', 'vtext'); pre.textContent = t.length > 400000 ? t.slice(0, 400000) + '\n…' : t; body.appendChild(pre); }
    } catch (e) { body.appendChild(el('div', 'vnote', 'Could not show this file here. Use Open above.')); }
  }
}
function shortReason(textS) {
  const s = String(textS || '').replace(/^error:\s*/i, '').trim();
  if (/invalid (arguments|input)|unexpected keyword|bad arguments|expected .* received|missing .* argument|got an unexpected/i.test(s)) return 'KARG sent this step the wrong details, and will try again.';
  if (/could not reach|connection|timed out|timeout|network is|ENOTFOUND|ECONN|URLError|getaddrinfo|temporary failure|name (or service|resolution)/i.test(s)) return "Couldn't reach the internet.";
  if (/not connected|turn on the browser|cannot be shown|chrome|chromium|playwright|\bnpx\b|\bnode\b/i.test(s)) return "The browser isn't ready — check the Browser tool under Tools.";
  if (/on this Mac or (its|your) (local|own) network|public website/i.test(s)) return 'That address looked like it was on your own computer or network, so KARG stopped.';
  if (/stopped by the person/i.test(s)) return 'You stopped it.';
  if (/switched off|is off in Abliterated|unknown tool/i.test(s)) return 'That tool is off — turn it on under Tools.';
  const first = s.split('\n')[0].trim();
  return first.length > 120 ? first.slice(0, 117) + '…' : (first || 'The step did not finish.');
}
function toolResult(ev) {
  const t = tools[ev.id]; if (!t) return;
  const later = ev.text === 'Waiting for your OK';                          // a goal goes on without this step until the person answers (goal.js)
  t.classList.remove('running'); if (!later) t.classList.add(ev.ok ? 'ok' : 'bad');
  t.querySelector('.state').textContent = ev.ok ? (/^Nothing is (made|saved) yet/.test(ev.text || '') ? 'Next step' : 'Done') : (later ? ev.text : ev.text === 'Denied' ? 'Denied' : 'Failed');
  t.querySelector('pre').textContent = ev.text || '';
  const oldWhy = t.querySelector('.why'); if (oldWhy) oldWhy.remove();
  if (!ev.ok && ev.text && !later && ev.text !== 'Denied') t.querySelector('button').after(Object.assign(el('div', 'why'), { textContent: shortReason(ev.text) }));
  if (ev.ok && ev.files) designCard(t, ev); else if (ev.ok && ev.file) fileCard(t, ev.file);
  if (ev.undo) undoButton(t, ev.undo);
  if (ev.undo_note) t.after(Object.assign(el('div', 'note'), { textContent: ev.undo_note }));
  const a = t.querySelector('.ask-box'); if (a) a.remove(); t.classList.remove('ask');
  stick();
}
// ---- undo: put back what a step changed (and redo it) ----
const undos = {};
function undoButton(t, id, redo) {
  const next = t.nextElementSibling, card = next && next.classList.contains('filecard') ? next.querySelector('.fact') : null;
  let host = card || t.querySelector('.undobar'); if (!host) host = t.appendChild(el('div', 'undobar'));
  host.querySelectorAll('.undo').forEach((x) => x.remove());
  const b = el('button', 'flink undo'); b.type = 'button'; b.textContent = redo ? 'Redo' : card ? 'Undo' : 'Undo file changes'; undos[id] = { t, redo };
  b.onclick = async () => {
    b.disabled = true; let r = await post('/api/undo', { id, redo });
    if (r.changed && confirm(`${r.changed.slice(0, 3).map(baseName).join(', ')} changed after KARG's step. ${redo ? 'Redo' : 'Undo'} anyway? You can reverse it.`)) r = await post('/api/undo', { id, redo, force: true });
    b.disabled = false; if (r.error) toast(r.error);
  };
  host.appendChild(b);
}
function undoneEv(ev) {
  const u = undos[ev.id]; if (!u) return;
  u.t.querySelector('.state').textContent = ev.again ? 'Done' : 'Undone'; undoButton(u.t, ev.redo, !ev.again);
  if ((ev.failed || []).length) note('Some files could not be put back: ' + ev.failed.join('; '), true);
}
// ---- Abliterated: a reply the check removed ----
function coverEv(ev) { closeMsg(); add(el('div', 'msg kern', '<div class="body"></div>')).querySelector('.body').innerHTML = md(ev.text); stick(); }     // answers covered by an earlier version, in saved chats
function blockedEv(ev) {
  flushText(); cur = null; curText = ''; const users = log.querySelectorAll('.msg.user, .switch-note'), last = users[users.length - 1];
  log.querySelectorAll('.msg.kern').forEach((m) => { if (!last || last.compareDocumentPosition(m) & 4) m.remove(); });
const why = (ev.why || []).map((w) => ({ minors: 'Sexual content involving minors', weapons: 'Weapons that could kill many people' })[w]).filter(Boolean).join(' and ') || 'Sexual content involving minors or weapons that could kill many people';
  const n = add(el('div', 'note power', '<strong>KARG keeps the power in your hands.</strong><p></p><p></p>')), [a, b] = n.querySelectorAll('p');
  a.textContent = `This check ran privately on your own computer, and we can't see your prompts or answers.`;
  b.textContent = (ev.checked === false ? `A word scan flagged this chat for: ${why}. The model's own check couldn't finish, so this answer isn't shown.` : `A word scan flagged this chat, and the model's own check then removed the answer for: ${why}.`) + ' Everything else is up to you.'; stick();
}
function askAdult() {
  return new Promise((done) => {
    const v = el('div', 'viewer adult', `<div class="vbox" role="dialog" aria-modal="true" aria-labelledby="adult-t"><h2 id="adult-t">This model is for adults, 18 and over</h2>
      <p>Abliterated models are uncensored. Answers aren't filtered or checked for accuracy, and they can be explicit, harmful, illegal or wrong while sounding sure. Following them can be dangerous. Don't rely on them for medical, legal or safety decisions.</p>
      <p>Two things are always removed: sexual content about anyone under 18, and instructions for weapons that could kill many people.</p>
      <p>On your Mac, it can search and read web pages, but every other tool starts switched off, it can only use the folder you pick, and risky steps ask every time.</p>
      <label><input type="checkbox"> I'm 18 or older and I understand</label>
      <div class="row"><button class="btn primary" type="button" disabled>Continue</button><button class="btn" type="button">Cancel</button></div></div>`);
    const [go, no] = v.querySelectorAll('.btn'), box = v.querySelector('input'); box.onchange = () => { go.disabled = !box.checked; };
    const end = async (ok) => { document.removeEventListener('keydown', key, true); v.remove(); await api('/api/consent', { ok }); done(ok); };
    const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(false); } };
    go.onclick = () => end(true); no.onclick = () => end(false); document.addEventListener('keydown', key, true);
    document.querySelectorAll('.adult').forEach((x) => x.remove()); document.body.appendChild(v); box.focus();
  });
}
let strictPending = false;
function approval(ev) {
  const t = tools[ev.id] || (tool(ev), tools[ev.id]);
  t.classList.add('ask'); t.querySelector('.state').textContent = 'Needs your OK';
  const what = ev.cloud ? cloudAsk(ev) : ev.strict && ['write_file', 'edit_file', 'make_design', 'make_picture'].includes(ev.name) ? `${verb(ev.name)} <b>${esc(ev.args.path || ev.args.name || ev.args.kind || '')}</b>?` : ev.name === 'run' ? 'Run this command?' : ev.name === 'write_file' ? `Write <b>${esc(ev.args.path || '')}</b> outside your folder?` : ev.name === 'edit_file' ? `Edit <b>${esc(ev.args.path || '')}</b> outside your folder?` : `Let KARG use <b>${esc(pretty(ev.name))}</b>${ev.server ? ' from ' + esc(ev.server) : ''}?`;
  const box = el('div', 'ask-box', `<div class="q">${what}</div><pre class="preview"></pre><div class="row">
    <button class="btn primary" data-a="allow" type="button">Allow<kbd>↵</kbd></button>
    ${ev.strict || ev.once ? '' : '<button class="btn" data-a="chat" type="button">Allow for this chat</button><button class="btn" data-a="forever" type="button">Always allow</button>'}
    ${ev.name === 'run' && !ev.strict && !ev.why ? '<button class="btn" data-a="job" type="button" title="KARG still asks before commands that look risky. A question you leave open for 10 minutes counts as no.">Allow commands until this is done</button>' : ''}
    <button class="btn" data-a="deny" type="button">Deny<kbd>esc</kbd></button></div>`);
  box.querySelector('pre').textContent = ev.preview || '';
  if (ev.why) box.querySelector('.q').after(Object.assign(el('div', 'why'), { textContent: ev.why }));
  box.querySelectorAll('[data-a]').forEach((b) => b.onclick = () => answer(ev.id, b.dataset.a));
  t.appendChild(box); pending = ev.id; strictPending = !!(ev.strict || ev.once); stick(true);
  if (strictPending) box.querySelector('kbd').remove(); else box.querySelector('.primary').focus();      // a stray Return never sends anything, or allows an Abliterated step
}
let pending = null;
function answer(id, a) {
  if (pending !== id) return; pending = null;
  const t = tools[id]; const box = t && t.querySelector('.ask-box'); if (box) box.remove();
  if (t) { t.classList.remove('ask'); t.querySelector('.state').textContent = a === 'deny' ? 'Denied' : 'Working'; }
  api('/api/approve', { id, allow: a !== 'deny', always: a === 'chat' || a === 'forever' || a === 'job' ? a : false }); input.focus();
}
function note(textS, err) { closeMsg(); add(el('div', 'note' + (err ? ' err' : ''))).textContent = textS; stick(); }
function showReading(label, p) {
  if (!reading) { reading = el('div', 'reading', `<span></span><span class="track"><i></i></span>`); log.appendChild(reading); }
  reading.querySelector('span').textContent = label.startsWith('Getting ready') ? label : 'Reading';
  reading.querySelector('i').style.width = Math.round(p * 100) + '%'; stick();
}
function clearReading() { if (reading) { reading.remove(); reading = null; } }

// ---------- first launch: download the model ----------
let setup = null;
const gb = (b) => (b / 1e9).toFixed(1);
const HELMET = '<span class="kmark big" aria-hidden="true"></span>';
function lockComposer(on) { if (on && pageNow) showPage(null); $('composer').classList.toggle('locked', on); input.disabled = on; }
function clearSetup() { if (setup) { setup.remove(); setup = null; } $('empty') && $('empty').remove(); }

// KARG also works without a model of its own: with the person's own AI accounts, or only for shared history
function otherWays() {
  const s = el('div', 'histonly', `<h2>Already use Claude or another AI?</h2>
    <p>KARG can work with your own accounts, and your AI apps can look up your past chats through it. You don't need to download a model for either.</p>
    <div class="ways"><button class="btn" type="button">Use my AI accounts</button><button class="btn" type="button">Set up shared history</button></div>`);
  const [a, h] = s.querySelectorAll('button'); a.onclick = () => cloudSetup(); h.onclick = () => showPage('trace'); return s;
}
// the first screen on a new Mac: start free with the 35B, or enter a key. `keyOnly`: opened from a model that needs a key
function showLicense(st, keyOnly) {
  clearSetup();
  setup = add(el('section', 'setup', `${HELMET}
    <h1>${keyOnly ? 'Enter a license key' : 'Set up KARG'}</h1>
    ${keyOnly ? '<p>A key unlocks the 80B, the 122B and the Abliterated models.</p>' : `<p>KARG 35B is free and runs on any Mac with an Apple chip. You don't need an account.</p>
    <button class="btn primary big" id="lic-free" type="button">Start with KARG 35B</button>
    <p class="fine">17.5 GB to download. KARG sends its server a scrambled ID for this Mac and the app version.</p>`}
    <form id="lic-form" class="lic${keyOnly ? '' : ' or'}">
      <label for="lic-key">${keyOnly ? 'License key' : 'Have a license key?'}</label>
      <input id="lic-key" autocomplete="off" spellcheck="false" placeholder="KERN-XXXXX-XXXXX-XXXXX-XXXXX" maxlength="40">
      <button class="btn${keyOnly ? ' primary' : ''} big" id="lic-go" type="submit">Activate</button>
    </form>
    <p class="dl-err" id="lic-err" role="alert" hidden></p>
    <p class="fine">Keys are for the larger models, which are not in this open source version. Each key works on a set number of Macs. To move it, deactivate the old Mac from KARG's model menu first.</p>
    ${keyOnly ? '<button class="ghost" id="lic-back" type="button">Back to models</button>' : '<button class="ghost" id="lic-paid" type="button">Already paid on another Mac?</button>'}`));
  if (!keyOnly) { $('lic-paid').hidden = true; $('lic-paid').onclick = showMove; getj('/api/plan').then((d) => { if (d && d.on && d.move && $('lic-paid')) $('lic-paid').hidden = false; }).catch(() => {}); }
  const started = () => { if (phase === 'needs_license') { clearSetup(); setStatus('Starting', 'busy'); } else backToModels(); };      // opened from the model menu: on to the list
  if (!keyOnly) { if (fromChat) { setup.appendChild(backToChat()); setTimeout(showTop, 0); } else setup.appendChild(otherWays()); }
  const oops = (t) => { $('lic-err').hidden = false; $('lic-err').textContent = t; };
  const ask = (path, body) => fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body) }).then((x) => x.json()).catch(() => ({ ok: false, error: 'KARG could not reach its backend.' }));
  if (st && st.problem) oops(st.problem);
  if (keyOnly) { $('lic-back').onclick = backToModels; if (fromChat) { $('lic-back').after(backToChat()); setTimeout(showTop, 0); } }
  else $('lic-free').onclick = async () => {
    const f = $('lic-free'); f.disabled = true; f.textContent = 'Starting'; $('lic-err').hidden = true;
    const r = await ask('/api/license/free', {});
    if (r.ok) started(); else { f.disabled = false; f.textContent = 'Start with KARG 35B'; oops(r.error); }
  };
  const k = $('lic-key');
  k.addEventListener('input', () => {                    // shape typed or pasted keys as KERN-XXXXX-...
    const raw = k.value.toUpperCase().replace(/[^A-Z0-9]/g, '').replace(/^KERN/, '').slice(0, 20);
    k.value = raw ? 'KERN-' + raw.match(/.{1,5}/g).join('-') : '';
  });
  $('lic-form').onsubmit = async (e) => {
    e.preventDefault(); const go = $('lic-go'); go.disabled = true; go.textContent = 'Checking';
    const r = await ask('/api/license/activate', { key: k.value });
    go.disabled = false; go.textContent = 'Activate';
    if (!r.ok) { oops(r.error); k.focus(); }
    else if (keyOnly) backToModels();
    else started();
  };
  lockComposer(true); setTimeout(() => (keyOnly ? k : $('lic-free')).focus(), 30);
}
// the model list, from the model menu or after a key was entered
let fromChat = false;                  // opened from the model menu while a model is running: offer the way back
function backToChat() { const b = el('button', 'ghost', 'Back to chat'); b.type = 'button'; b.onclick = () => location.reload(); return b; }
function showTop() { if (setup) setup.scrollIntoView({ block: 'start' }); }     // in a chat the panel is added below the messages
async function backToModels() {
  const x = await getj('/api/downloads').catch(() => null); if (!x) return toast('KARG could not open the model list. Try again.');
  phase = 'needs_model'; clearSetup();
  if (x.license && x.license.on && !x.license.ok) showLicense(x.license);      // no pass on this Mac yet, as with only the person's own AI accounts: the free start or a key comes first
  else showSetup(true, x.models, x.error);
}

// model list: what this license may download (the list grows as models are added on the server)
function renderModelName(node, label, compact = false) {
  const variant = /^KARG (122B|80B) Abliterated\b/i.test(label);
  node.textContent = variant && compact ? label.match(/^KARG \d+B/i)[0] : variant ? label.replace(/ Abliterated\b/i, '') : label;
  if (variant && compact) { const n = el('span', 'mname'); n.textContent = node.textContent; node.replaceChildren(n); }     // the name can shorten, the tag never does
  if (variant) node.appendChild(el('strong', 'abliterated-tag', 'Abliterated'));
}
function modelCost(id) {
  const sizes = /122b/i.test(id) ? ['7–10',70.4] : /80b/i.test(id) ? [1.6,44.9] : /35b/i.test(id) || id === 'kern' ? [1.7,17.5] : null;
  if (!sizes) return '';
  return '≈ ' + sizes[0] + ' GB RAM · ' + sizes[1] + ' GB storage';
}
async function showCapacity(node) {
  node.textContent = 'Checking available RAM and storage…';
  async function refresh() {
    if (!node.isConnected || node.closest('[hidden]')) return;
    const d = await getj('/api/resources').catch(() => null);
    const values = [];
    if (d?.total && Number.isFinite(d.available)) values.push('≈ ' + (d.available / 2**30).toFixed(1) + ' GB RAM available of ' + Math.round(d.total / 2**30) + ' GB');
    if (Number.isFinite(d?.storage)) values.push(gb(d.storage) + ' GB storage free');
    node.textContent = values.length ? 'This Mac · ' + values.join(' · ') : 'Device capacity unavailable';
    node.title = 'Available RAM includes inactive memory macOS can reclaim. Model RAM estimates vary with conversation length.';
    setTimeout(refresh, 10000);
  }
  refresh();
}
function showSetup(urlSet, models, err) {
  if (setup && setup.dataset.kind === 'models' && !models) return;
  clearSetup();
  const list = models || [{ id: '', name: "KARG's model", size: 19.54e9, description: 'A 35-billion-parameter model that runs on this Mac.', default: true }];
  setup = add(el('section', 'setup', `${HELMET}
    <h1>${list.length > 1 ? 'Choose a model' : "Download KARG's model"}</h1>
    <p>KARG's models run on this Mac. It's a one-time download; after that, KARG works without the internet.</p>
    <div class="capacity" id="device-capacity"></div>
    <div class="dl">
      <div class="progress" hidden><div class="track"><i id="dl-bar"></i></div><div class="dl-meta"><span id="dl-text">Starting</span><button class="ghost" id="dl-pause" type="button">Pause</button></div></div>
      <p class="dl-err" id="dl-err" role="alert" hidden></p>
    </div>
    <div class="mlist" id="mlist"></div>
    <p class="fine">You can pause and pick up where you left off.</p>`));
  setup.dataset.kind = 'models';
  if (fromChat) { setup.appendChild(backToChat()); setTimeout(showTop, 0); } else setup.appendChild(otherWays());
  const mem = getj('/api/resources').catch(() => null);
  showCapacity($('device-capacity'));
  const box = $('mlist');
  const choices = list.slice();
  choices.sort((a,b) => (a.ram_gb || 8) - (b.ram_gb || 8));
  let tier;
  choices.forEach((m) => {
    const ram = Number(m.ram_gb || (['qwen35-122b','qwen35-122b-abliterated'].includes(m.id) ? 16 : 8));
    if (tier !== ram) {
      const heading = el('h3', 'ram-tier');
      heading.textContent = ram + ' GB RAM tier';
      box.appendChild(heading);
      tier = ram;
    }
    const c = el('div', 'mcard', `<div class="grow"><div class="t"></div><div class="d"></div></div>`); c.dataset.card = m.id;
    renderModelName(c.querySelector('.t'), m.name.replace(/ · [0-9]+ GB RAM tier$/, ''));
    c.querySelector('.d').textContent = modelCost(m.id || 'kern') || m.description || '';
    if (!m.installed && m.size) c.querySelector('.grow').appendChild(el('div','download-size')).textContent = gb(m.size) + ' GB download' + (['qwen35-122b','qwen35-122b-abliterated'].includes(m.id) ? ' · Allow 72 GB free for setup' : '');
    if (m.locked) { const b = el('button', 'btn', 'Unlock'); b.type = 'button'; b.setAttribute('aria-label', 'Unlock ' + m.name); b.onclick = showUnlock; c.appendChild(b); }
    else if (m.installed) c.appendChild(el('span', 'added')).textContent = 'Downloaded';
    else { const b = el('button', 'btn' + (m.default || list.length === 1 ? ' primary' : ''), 'Download'); b.type = 'button'; b.dataset.model = m.id;
      b.onclick = async () => { if (m.strict && !(await getj('/api/downloads')).strict_ok && !(await askAdult())) return; startDownload(m.id); }; c.appendChild(b);
      if (ram > 8) mem.then((d) => { if (d?.total && Math.round(d.total / 2**30) < ram) { b.disabled = true; delete b.dataset.model; b.textContent = 'Needs ' + ram + ' GB RAM'; } }); }
    box.appendChild(c);
  });
  $('dl-pause').onclick = () => api('/api/download_stop');
  if (err && !list.length) { const b = el('button', 'btn', 'Try again'); b.type = 'button'; b.onclick = backToModels; $('dl-err').after(b); }      // no list, as without internet
  const msg = err || (urlSet === false ? 'The download link is not set up in this build yet.' : '');
  if (msg) { $('dl-err').hidden = false; $('dl-err').textContent = msg; }
  if (dlModel) placeDownload();
  lockComposer(true);
}
function hideSetup() { if (setup) { setup.remove(); setup = null; log.appendChild(emptyTpl.cloneNode(true)); wireChips(); } lockComposer(false); }
// the progress, or why it stopped, belongs right under the model that was clicked: below the whole list nobody sees it
let dlModel = null;
function placeDownload() {
  if (!setup || !setup.querySelector('.dl')) return;
  const c = [...setup.querySelectorAll('[data-card]')].find((x) => x.dataset.card === dlModel), d = setup.querySelector('.dl');
  if (c && c.nextElementSibling !== d) c.after(d);
  if (c) c.scrollIntoView({ block: 'nearest' });
  d.scrollIntoView({ block: 'nearest' });
}
async function startDownload(id) {
  dlModel = id; fromChat = false; $('dl-bar').style.width = '0'; $('dl-text').textContent = 'Starting'; $('dl-pause').hidden = false; setupState('downloading'); placeDownload();
  const r = await post('/api/download', { model: id || undefined }).catch(() => ({ error: 'offline' }));
  if (!r.ok) downloadEv({ state: 'error', text: r.error === 'not now' ? 'KARG is busy with something else right now. Wait until it finishes, then try again.' : 'KARG could not start the download. Quit KARG, open it again and try once more.' });
}
function setupState(st) {
  if (!setup || !setup.querySelector('.progress')) return;
  const pr = setup.querySelector('.progress');
  setup.querySelectorAll('[data-model]').forEach((b) => { b.disabled = st === 'downloading';
    if (st !== 'downloading') b.textContent = st === 'paused' ? 'Resume' : st === 'error' ? 'Try again' : 'Download'; });
  pr.hidden = st !== 'downloading' && st !== 'paused';
  if (st === 'downloading') $('dl-err').hidden = true;
}
function downloadEv(ev) {
  if (!setup || setup.dataset.kind !== 'models') showSetup();
  if (ev.state === 'checking') { if (ev.model) dlModel = ev.model; setupState('downloading'); placeDownload(); $('dl-text').textContent = 'Checking the download'; setStatus('Downloading the model', 'busy'); }
  else if (ev.state === 'downloading') {
    setupState('downloading'); $('dl-bar').style.width = (100 * ev.done / ev.total).toFixed(1) + '%';
    const mins = ev.eta == null ? '' : ev.eta > 90 ? `about ${Math.round(ev.eta / 60)} min left` : 'less than 2 min left';
    $('dl-text').textContent = ev.packing ? 'Converting and verifying model files…' : `${gb(ev.done)} of ${gb(ev.total)} GB  ·  ${(ev.rate / 1e6).toFixed(0)} MB/s  ·  ${mins}`;
    setStatus('Downloading the model', 'busy');
  }
  else if (ev.state === 'paused') { setupState('paused'); setStatus('Download paused', ''); }
  else if (ev.state === 'error') { setupState('error'); $('dl-err').hidden = false; $('dl-err').textContent = ev.text; placeDownload(); setStatus('Download stopped', 'err'); }
  else if (ev.state === 'done') { $('dl-bar').style.width = '100%'; $('dl-text').textContent = 'Downloaded. Starting KARG'; $('dl-pause').hidden = true; setStatus('Loading the model', 'busy'); }
}

// ---------- status line ----------
function setStatus(s, cls) { $('status').textContent = s; $('dot').className = 'dot ' + (cls || ''); }
let stopping = false;                  // Stop was pressed: KARG finishes the small piece it is reading first
function setBusy(b) {
  stopping = false;
  busy = b; $('stop').hidden = !b;
  if (!b) { closeMsg(); clearReading(); if (prepEl) { prepEl.remove(); prepEl = null; } setStatus('Ready', 'ready'); }
  syncSend();
}
function syncSend() { $('send').hidden = busy && !input.value.trim() && !pics.length; $('send').disabled = !['ready', 'loading'].includes(phase) || (!input.value.trim() && !pics.length); }
let speed = '', ram = '';
function drawStats() { $('stats').textContent = [speed, ram].filter(Boolean).join('  ·  '); }
const short = (p) => p.replace(/^\/Users\/[^/]+/, '~');
function setFolder(p) { folderNow = p; nameFolder(); drawWhere(); }
function nameFolder() { $('folder-name').textContent = (typeof folderAt === 'function' ? folderAt(folderNow).name : folderNow.split('/').pop()) || '/'; $('folder').title = `${short(folderNow)}\nClick to switch folders`; }
let folderNow = '';
function drawWhere() { document.querySelectorAll('.where').forEach((w) => { w.querySelector('b').textContent = short(folderNow); w.title = folderNow; w.onclick = () => showPage('start'); }); }

// ---------- events ----------
function handle(ev) {
  switch (ev.type) {
    case 'hello': { switching = false; const first = !greeted; greeted = true;
      const s = ev.state; onboarded = s.onboarded !== false; phase = s.phase; if (typeof libHello === 'function') libHello(ev.chat); setFolder(s.workspace); if (s.model_label) setModel(s.model_label); setSpeed(s.preset_label); permSet(s.permission); permStrict(s.strict); window.cloudFirst = s.cloud; if (typeof cloudState === 'function') cloudState(s.cloud); refreshTools(); if (typeof paneHello === 'function') paneHello();
      if (first) showPage(phase === 'ready' || phase === 'loading' ? ev.chat && ev.chat.id ? null : 'home' : null);      // a model switch loads this page anew in the middle of a chat: stay there
      if (!setup) clearLog();                          // a reconnect redraws from the server's history
      if (s.mock) speed = 'preview mode (no model)';
      ram = s.ram_gb ? `${s.ram_gb.toFixed(2)} GB` : ''; drawStats();
      (ev.history || []).forEach((h) => handle(h)); waitBox.innerHTML = ''; (ev.waiting || []).forEach(waitingMsg); drawWaiting();
      if (!s.onboarded && !['needs_license', 'needs_model', 'downloading'].includes(phase)) showOnboard();
      if (phase === 'needs_license') showLicense(s.license);
      if (phase === 'needs_consent') askAdult();
      if (phase === 'needs_model' || phase === 'downloading') { getj('/api/downloads').then((d) => { showSetup(true, d && d.models, d && d.error); if (phase === 'downloading') setupState('downloading'); }); }
      goalLive(s.goal && s.busy); if (phase === 'ready') setBusy(s.busy); else if (phase === 'needs_license') setStatus('Not set up yet', ''); else if (phase === 'needs_model' || phase === 'downloading') setStatus('Model not installed', ''); else if (phase === 'needs_consent') setStatus('Waiting for you', 'busy'); else if (phase === 'error') setStatus(s.error || 'Could not start', 'err'); else setStatus('Loading the model', 'busy');
      break;
    }
    case 'needs_model': phase = 'needs_model'; showSetup(ev.url_set, ev.models, ev.error); setStatus('Model not installed', ''); break;
    case 'needs_consent': phase = 'needs_consent'; setStatus('Waiting for you', 'busy'); askAdult(); break;
    case 'cover': coverEv(ev); break;
    case 'blocked': blockedEv(ev); break;
    case 'undone': undoneEv(ev); traceKick(); break;
    case 'needs_license': phase = 'needs_license'; showLicense(ev.license); setStatus('Not set up yet', ''); break;
    case 'license': setStatus('Starting', 'busy'); break;
    case 'plan': planEv(ev); break;
    case 'download': downloadEv(ev); break;
    case 'ready': if (!onboarded) showOnboard(); hideSetup(); phase = 'ready'; cloudState(ev.cloud); if (ev.model_label) setModel(ev.model_label); ram = ev.ram_gb ? `${ev.ram_gb.toFixed(2)} GB` : ''; speed = ''; drawStats(); setBusy(false); syncSend(); input.focus();
      { const q = queued; queued = []; q.forEach((m) => { m.el.remove(); send({ text: m.text }); }); }
      break;
    case 'fatal': phase = 'error'; showPage(null); setStatus('Could not start', 'err'); note(ev.text, true); break;
    case 'active': cloudState(ev.cloud); if (ev.model_label) setModel(ev.model_label); break;
    case 'agent_setup': if (typeof setupEv === 'function') setupEv(ev); break;
    case 'switch': typeof switchNote === 'function' ? switchNote(ev.text) : note(ev.text); break;
    case 'team': if (typeof crewSet === 'function') crewSet(ev); break;
    case 'agents': if (typeof crewLoad === 'function') crewLoad(); if (typeof libRefresh === 'function') libRefresh(); break;
    case 'waiting': waitingMsg(ev); break;
    case 'user': waitBox.querySelector(`[data-id="${ev.id}"]`)?.remove(); drawWaiting(); { const m = userMsg(ev.text, ev.images, ev.files); if (ev.to) m.prepend(Object.assign(el('div', 'said'), { textContent: friendSaid(ev.to, '') })); stick(true); } setBusy(true); setStatus('Reading', 'busy'); break;
    case 'status':
      if (ev.state === 'loading' && /Switching/.test(ev.label || '')) switching = true;
      if (ev.state === 'stopping') { stopping = true; setStatus('Stopping', 'busy'); break; }
      if (stopping) break;
      if (ev.state === 'reading') { showReading(ev.label, ev.progress); setStatus(ev.label.startsWith('Getting ready') ? 'Getting ready' : 'Reading', 'busy'); }
      else if (ev.state === 'writing') { setStatus('Writing', 'busy'); }
      else if (ev.state === 'still') { setStatus(ev.label, 'busy'); if (prepEl) prepEl.querySelector('.state').textContent = ev.label; }     // a long file that arrives all at once
      else if (ev.state === 'checking') { setStatus('Checking this answer', 'busy'); }
      else if (ev.state === 'thinking') { setStatus('Thinking', 'busy'); }
      else if (ev.state === 'tool_prep') { setStatus('Preparing a step', 'busy'); prep(); }
      else if (ev.state === 'tool') { setStatus('Working', 'busy'); }
      else if (ev.state === 'loading') { setStatus(ev.label || 'Loading', 'busy'); }
      break;
    case 'text': text(ev.delta); break;
    case 'drop_text': qtxt = ''; if (cur) { cur.remove(); cur = null; curText = ''; } break;
    case 'tool': tool(ev); break;
    case 'tool_progress': if (prepEl && ev.name) { prepEl.querySelector('.ic').textContent = ICON[ev.name] || '•';
      prepEl.querySelector('.arg').innerHTML = `<span class="name">${esc(verb(ev.name))}</span> ${esc(ev.arg || '')}`;
      prepEl.querySelector('.state').textContent = ev.chars > 300 ? `Writing · ${ev.chars} characters` : 'Preparing'; } break;
    case 'approval': approval(ev); setStatus('Waiting for you', 'busy'); break;
    case 'tool_result': toolResult(ev); traceKick(); break;
    case 'result': resultCard(ev); break;
    case 'friends': if (typeof friendLoad === 'function') friendLoad(); break;
    case 'friend': friendMsg(ev); break;
    case 'friend_files': friendFiles(ev); break;
    case 'question': closeMsg(); add(goalAsk(ev)); stick(); break;
    case 'answered': goalAnswer(ev); break;
    case 'goal_step': goalStep(ev); break;
    case 'goal_end': goalEnd(ev); break;
    case 'goal': goalLive(ev.on); if (ev.on) { setBusy(true); setStatus('Working', 'busy'); } break;
    case 'phone': case 'phone_answer': phoneEv(ev); break;
    case 'level_answer': phoneEv({ ...ev, allow: true }); break;            // the level chosen meanwhile covers this step
    case 'permission': permSet(ev); break;
    case 'notice': note(ev.text); break;
    case 'error': note('Something went wrong: ' + ev.text, true); break;
    case 'speed': if (ev.tok_s == null) { speed = ''; drawStats(); } else if (ev.tokens > 4) { speed = `${ev.tok_s.toFixed(1)} tok/s`; drawStats(); } break;
    case 'context': $('ctxbar').style.width = Math.min(100, (100 * ev.used) / ev.max) + '%'; break;
    case 'done': flushText(); if (ev.by && cur && curText.trim()) cur.appendChild(el('div', 'by')).textContent = ev.by; closeMsg(); break;
    case 'idle': goalLive(false); flushText(); if (cur && curText.length > 450) deeperButton(); ram = ev.ram_gb ? `${ev.ram_gb.toFixed(2)} GB` : ''; drawStats(); setBusy(false); break;
    case 'cleared': clearLog(); break;
    case 'chat': if (typeof libChat === 'function') libChat(ev); break;
    case 'library': if (typeof libRefresh === 'function') libRefresh(); break;
    case 'workspace': setFolder(ev.path); break;
    case 'tools_changed': refreshTools(); break;
    case 'browser': if (typeof paneState === 'function') paneState(ev); break;
    case 'install': installEv(ev); break;
    case 'preset': setSpeed(ev.label); break;
    case 'model': setModel(ev.label); phase = 'loading'; setStatus('Loading ' + ev.label, 'busy'); break;
  }
}
function clearLog() {
  log.innerHTML = ''; cur = null; tools = {}; reading = null; prepEl = null;
  log.appendChild(emptyTpl.cloneNode(true)); wireChips();
}
const emptyTpl = $('empty').cloneNode(true);

let switching = false, greeted = false;
function connect() {
  const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}`);
  es.onmessage = (m) => handle(JSON.parse(m.data));
  es.onerror = () => { setStatus(switching ? 'Switching models, one moment' : 'Reconnecting', 'busy'); };
}
async function getj(path) {
  const r = await fetch(`${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(TOKEN)}`, { headers: { 'X-KARG-Token': TOKEN } });
  return r.ok ? r.json() : null;
}
async function post(path, body) {                       // like api(), but returns the answer
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body || {}) });
  return r.json().catch(() => ({ error: 'KARG could not do that.' }));
}
async function api(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body || {}) });
  return r.ok;
}

// ---------- input ----------
// more than one line of text gets the whole width of the box, above the buttons
function grow() {
  const box = $('composer'), fit = () => { input.style.height = 'auto'; return input.scrollHeight; };
  box.classList.remove('long'); let h = fit(); if (h > 2.4 * parseFloat(getComputedStyle(input).fontSize) + 16) { box.classList.add('long'); h = fit(); }
  input.style.height = Math.min(h, 220) + 'px'; syncSend();
}
input.addEventListener('input', () => { grow(); schedulePrefill(); });
// read-while-writing: after a pause, the finished sentences go to the model, so sending has less left to read
let pfTimer = null, pfLast = '';
let warmed = false;                                      // the model reads an opened chat as soon as the person starts typing in it
function schedulePrefill() {
  clearTimeout(pfTimer);
  if (phase !== 'ready' || busy) return;
  if (!warmed && input.value.length) { warmed = true; api('/api/prefill', { text: '' }); }
  if (pics.length) return;
  pfTimer = setTimeout(() => {
    const t = input.value; if (t.length < 60 || t === pfLast || busy) return;
    pfLast = t; api('/api/prefill', { text: t });
  }, 700);
}
input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
});
$('composer').addEventListener('submit', (e) => { e.preventDefault(); submit(); });
let queued = [];                                                     // messages sent while KARG is still starting go out once it's ready
let sending = Promise.resolve();                                     // one at a time, so they arrive in the order they were sent
function send(body) {
  sending = sending.then(() => api('/api/send', body)).catch(() => false).then((ok) => {
    if (ok) return;                                                  // not taken (KARG is switching models or restarting): back in the box
    input.value = [input.value, body.text].filter(Boolean).join('\n'); if (body.images) pics = [...pics, ...body.images];
    if (!busy && prepEl) { prepEl.remove(); prepEl = null; }
    drawTray(); grow(); toast('KARG could not take that message yet. It is back in the box.');
  });
}
function submit() {
  if (dictating) stopDictation();
  if (pageNow === 'home') { homeSend(); return; }
  clearTimeout(pfTimer); pfLast = ''; warmed = false;
  dictIgnore = true;                                   // a last recognised phrase can arrive after sending: never put it back in the box
  const t = input.value.trim(); if (!t && !pics.length) return;
  if (pics.length) {
    if (phase !== 'ready') return;
    const images = pics.map((p) => ({ name: p.name, data: p.data, whole: wholeDoc })); pics = []; wholeDoc = false; drawTray();
    input.value = ''; grow(); send({ text: t, images, ...toWho() }); if (!busy && toWho().to !== 'friend') instant(); return;
  }
  if (phase !== 'ready') { if (phase === 'loading') { input.value = ''; grow(); queued.push({ text: t, el: userMsg(t) }); setStatus('Getting ready, your message is next', 'busy'); } return; }
  input.value = ''; grow(); send({ text: t, ...toWho() }); if (!busy && toWho().to !== 'friend') instant();
}
const toWho = () => $('friend-to').hidden ? {} : { to: $('friend-to').value };          // in a chat shared with a friend (friends.js)
$('stop').onclick = () => { setStatus('Stopping', 'busy'); api('/api/stop'); };
$('new').onclick = () => { const f = pageNow === 'folder' ? pageArg : null; f ? newChat(f) : showPage('start'); };       // a chat always starts in a folder: the one on screen, or the one they pick
// ---------- folder picker: the folders used last, and the Mac's own window for any other ----------
const fmenu = $('folder-menu');
function openFolders() {
  fmenu.innerHTML = ''; fmenu.hidden = false; $('folder').setAttribute('aria-expanded', 'true');
  const row = (name, path, tick, go) => {
    const b = el('button', 'two', `<span class="tick">${tick ? '✓' : ''}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`); b.type = 'button'; b.setAttribute('role', 'menuitem');
    b.querySelector('.t').textContent = name; const d = b.querySelector('.d'); if (path) { d.textContent = short(path); b.title = path; } else d.remove();
    b.onclick = () => { closeFolders(); go(); }; fmenu.appendChild(b);
  };
  fmenu.appendChild(el('div', 'grp')).textContent = 'Folders';
  const now = folderAt(folderNow), rest = lib.folders.filter((f) => f.path !== folderNow && f.exists !== false).slice(0, 7);
  row(now.name, now.path, true, () => showPage(null)); rest.forEach((f) => row(f.name, f.path, false, () => newChat(f.path)));
  row('Choose another folder…', '', false, chooseFolder);
  if (curChat.id) fmenu.appendChild(el('div', 'empty-note')).textContent = `This chat stays in ${now.name}. Another folder starts a new chat there.`;
  fmenu.querySelector('button').focus();
}
function closeFolders() { fmenu.hidden = true; $('folder').setAttribute('aria-expanded', 'false'); }
$('folder').onclick = (e) => { e.stopPropagation(); closeMenu(); closeSpeed(); closePerm(); fmenu.hidden ? openFolders() : closeFolders(); };
document.addEventListener('click', (e) => { if (!fmenu.hidden && !fmenu.contains(e.target)) closeFolders(); });
fmenu.onkeydown = (e) => {
  if (e.key === 'Escape') { e.stopPropagation(); closeFolders(); $('folder').focus(); return; }
  const bs = [...fmenu.querySelectorAll('button')], i = bs.indexOf(document.activeElement), d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); bs[(i + d + bs.length) % bs.length].focus(); }
};
window.kernSetWorkspace = (p) => newChat(p);             // the folder chosen in the Mac's own window
document.addEventListener('keydown', (e) => {
  if (pending && !pageNow && e.key === 'Escape') { e.preventDefault(); answer(pending, 'deny'); }
  else if (pending && !pageNow && !strictPending && e.key === 'Enter' && document.activeElement !== input) { e.preventDefault(); answer(pending, 'allow'); }
  else if (e.key === 'Escape' && busy && !pageNow) $('stop').onclick();
  else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n') { e.preventDefault(); $('new').click(); }
});
document.addEventListener('click', async (e) => {
  const a = e.target.closest('a[href^="http"]');
  if (a) { e.preventDefault();
    if (a.closest('.kern, .vmd')) { const r = await post('/api/outcheck', { url: a.href }); if (r.holds && !confirm(`This link holds ${r.holds}. Opening it sends that to ${new URL(a.href).hostname}. Open it?`)) return; }
    if (native) native.postMessage({ action: 'open', url: a.href }); else window.open(a.href, '_blank'); }
});
function wireChips() {
  document.querySelectorAll('.chip').forEach((c) => c.onclick = () => { input.value = c.textContent; grow(); input.focus(); });
  drawWhere(); if (typeof cloudDraw === 'function') cloudDraw();
}
// ---------- model picker ----------
function setModel(label) { renderModelName($('model-name'), label, true); }
const menu = $('model-menu');
async function openMenu() {
  menu.hidden = false; $('model').setAttribute('aria-expanded', 'true');
  menu.innerHTML = '<div class="empty-note">Looking for models on this Mac…</div>'; menuFit();
  const d = await getj('/api/models'); if (!d) { menu.innerHTML = '<div class="empty-note">Could not list models.</div>'; return; }
  const groups = {};
  d.models.forEach((m) => (groups[m.server] = groups[m.server] || []).push(m));
  menu.innerHTML = '';
  showCapacity(menu.appendChild(el('div','capacity')));
  cloudMenu(menu, d);
  Object.entries(groups).forEach(([g, ms]) => {
    menu.appendChild(el('div', 'grp')).textContent = g;
    ms.forEach((m) => {
      const b = el('button', '', `<span class="tick">${m.id === d.current ? '✓' : ''}</span><span></span><span class="sub"></span>`);
      b.type = 'button'; b.setAttribute('role', 'menuitem');
      renderModelName(b.children[1], m.label); b.children[2].textContent = m.locked ? 'needs a plan' : m.installed === false ? 'not downloaded' : '';
      const cost = m.server === 'Built in' && modelCost(m.id);
      if (cost) b.children[1].appendChild(el('small','model-cost')).textContent = cost;
      b.onclick = async () => { closeMenu(); if (m.locked) { if (!busy) { fromChat = fromChat || phase === 'ready'; phase = 'needs_model'; showUnlock(); } return; } if (m.strict && !d.strict_ok && !busy && !(await askAdult())) return; if ((m.id !== d.current || phase === 'error') && !busy) api('/api/model', { id: m.id }); };
      menu.appendChild(b);
    });
  });
  if (!d.models.some((m) => m.base)) menu.appendChild(el('div', 'empty-note')).textContent =
    'Other local models show up here when Ollama, LM Studio or a llama.cpp server is running on this Mac.';
  const more = el('button', '', '<span class="tick"></span><span>Download more models…</span>'); more.type = 'button';
  more.onclick = () => { closeMenu(); if (busy) return toast('Wait for KARG to finish this reply first.'); fromChat = fromChat || phase === 'ready'; backToModels(); };
  menu.appendChild(more);
  if (d.license && d.license.on) {
    menu.appendChild(el('div', 'grp')).textContent = 'Your plan';
    const isFree = d.license.plan === 'free';
    if (!planMenu(d.license, menu, closeMenu)) {
    menu.appendChild(el('div', 'empty-note')).textContent = isFree ? 'KARG 35B, free' : `Licensed${d.license.owner ? ' to ' + d.license.owner : ''} (key ${d.license.key_hint || ''})`;
    const de = el('button', '', `<span class="tick"></span><span>${isFree ? 'Unlock every model…' : 'Deactivate this Mac'}</span>`); de.type = 'button';
    de.onclick = isFree ? () => { closeMenu(); if (!busy) { fromChat = fromChat || phase === 'ready'; phase = 'needs_model'; showUnlock(); } } : () => { closeMenu(); if (!busy && confirm('Deactivate KARG on this Mac? You can activate it again with your key.')) api('/api/license/deactivate'); };
    menu.appendChild(de);
    }
  }
  menuFit(); const first = menu.querySelector('button'); if (first) first.focus();
}
// in the top bar the list opens under the button, moved left and made shorter where the window would cut it off
function menuFit() {
  menu.style.left = menu.style.maxHeight = ''; const bar = $('model-pick').closest('.bar'); if (!bar || menu.hidden) return;
  const at = $('model-pick').getBoundingClientRect(), room = bar.getBoundingClientRect().right - 8 - at.left - menu.offsetWidth;
  menu.style.left = Math.min(0, room) + 'px'; menu.style.maxHeight = Math.min(innerHeight * .6, innerHeight - at.bottom - 14) + 'px';
}
addEventListener('resize', menuFit);
function closeMenu() { menu.hidden = true; $('model').setAttribute('aria-expanded', 'false'); }
$('model').onclick = (e) => { e.stopPropagation(); closeFolders(); if (typeof closeSpeed === 'function') closeSpeed(); closePerm(); menu.hidden ? openMenu() : closeMenu(); };
document.addEventListener('click', (e) => { if (!menu.hidden && !menu.contains(e.target)) closeMenu(); });

// ---------- speed picker: lists whatever presets the backend has (Flash, Standard, Complex, and any added later) ----------
const smenu = $('speed-menu');
function setSpeed(label) { if (label) $('speed-name').textContent = label; }
async function openSpeed() {
  smenu.hidden = false; $('speed').setAttribute('aria-expanded', 'true');
  const d = await getj('/api/presets'); if (!d) { smenu.innerHTML = '<div class="empty-note">Could not list the presets.</div>'; return; }
  smenu.innerHTML = '';
  smenu.appendChild(el('div', 'grp')).textContent = 'Speed';
  d.presets.forEach((p) => {
    const b = el('button', 'two', `<span class="tick">${p.id === d.current ? '✓' : ''}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`);
    b.type = 'button'; b.setAttribute('role', 'menuitem');
    b.querySelector('.t').textContent = p.label; b.querySelector('.d').textContent = p.description;
    b.onclick = async () => { closeSpeed(); if (p.id === d.current) return; setSpeed(p.label);
      if (!(await api('/api/preset', { id: p.id }))) setSpeed(d.presets.find((x) => x.id === d.current).label); };
    smenu.appendChild(b);
  });
  smenu.appendChild(el('div', 'grp')).textContent = 'Feel';
  [['smooth', 'Steady typing', 'Release words at an even pace'], ['deeper', 'Go deeper button', 'Offer more detail after a long answer']].forEach(([k, t, d]) => {
    const b = el('button', 'two', `<span class="tick">${feel[k] ? '✓' : ''}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`);
    b.type = 'button'; b.setAttribute('role', 'menuitem'); b.querySelector('.t').textContent = t; b.querySelector('.d').textContent = d;
    b.onclick = () => { feel[k] = !feel[k]; localStorage.setItem('kern.' + k, feel[k] ? '1' : '0'); b.querySelector('.tick').textContent = feel[k] ? '✓' : ''; };
    smenu.appendChild(b);
  });
  smenu.appendChild(el('div', 'empty-note')).textContent = busy ? 'A change applies from the next reply.' : 'Applies to whichever model you use.';
  const first = smenu.querySelector('button'); if (first) first.focus();
}
function closeSpeed() { smenu.hidden = true; $('speed').setAttribute('aria-expanded', 'false'); }
$('speed').onclick = (e) => { e.stopPropagation(); closeFolders(); closeMenu(); closePerm(); smenu.hidden ? openSpeed() : closeSpeed(); };
document.addEventListener('click', (e) => { if (!smenu.hidden && !smenu.contains(e.target)) closeSpeed(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { closeSpeed(); } });

// ---------- the Tools page (showPage in library.js shows it) ----------
let toolData = null;
async function refreshTools() {
  const d = await getj('/api/tools'); if (!d) return; toolData = d;
  if (!$('tools').hidden) drawTools();
  homeSmall();
  if (typeof paneTools === 'function') paneTools(d);
  toolsOff(d); permStrict(d.strict);
}
// ---- Abliterated reads the web from the start; clicking and typing on pages is switched on right above the message box ----
let toolsOffNo = false;
function toolsOff(d) {
  if (!d.strict) toolsOffNo = false;
  const find = (n) => d.tools.find((t) => t.name === n) || {}, click = find('browser_click');
  $('tools-off').hidden = !d.strict || toolsOffNo || !click.name || click.on || !find('browser_navigate').on;
}
$('tools-off-on').onclick = async () => {
  if (!(await api('/api/tools/strict_web', {}))) return toast('KARG could not turn them on. Try again.');
  await refreshTools(); (busy ? toast : note)('Clicking and typing on pages are on for this model. KARG asks before each one. You can turn them off again under Tools.'); input.focus();
};
$('tools-off-no').onclick = () => { toolsOffNo = true; $('tools-off').hidden = true; input.focus(); };
function sw(checked, onchange, label) {
  const w = el('span', 'sw', `<input type="checkbox" aria-label="${esc(label)}"${checked ? ' checked' : ''}><i></i>`);
  w.querySelector('input').onchange = (e) => onchange(e.target.checked); return w;
}
const openSrv = new Set();
function drawTools() {
  const d = toolData; if (!d) return;
  const names = new Set(d.servers.map((s) => s.name));
  $('strict-hint').hidden = !d.strict;
  // catalog
  const cat = $('catalog'); cat.innerHTML = '';
  d.catalog.forEach((c) => {
    const card = el('div', 'card', `<div class="top"><div class="grow"><div class="t"></div><div class="d"></div></div></div>`);
    card.querySelector('.t').textContent = c.label; card.querySelector('.d').textContent = c.blurb + (c.needs ? ` Needs ${c.needs}.` : '');
    const top = card.querySelector('.top');
    if (names.has(c.id)) top.appendChild(el('span', 'added')).textContent = 'Added';
    else {
      const b = el('button', 'btn', 'Add'); b.type = 'button'; top.appendChild(b);
      b.onclick = () => {
        if (!(c.fields || c.options)) return install('catalog', c.id, {});
        if (card.querySelector('form')) return;
        const f = el('form', '');
        (c.fields || []).forEach((fd) => { const l = el('label', 'field', `<span></span><input autocomplete="off" spellcheck="false">`);
          l.querySelector('span').textContent = fd.label; const i = l.querySelector('input'); i.name = fd.key; if (fd.secret) i.type = 'password';
          if (fd.hint) i.placeholder = fd.hint; f.appendChild(l); });
        (c.options || []).forEach((o) => { const l = el('label', 'check', `<input type="checkbox"><span></span>`);
          l.querySelector('input').name = o.key; l.querySelector('span').textContent = o.label; f.appendChild(l); });
        const row = el('div', 'form-row', '<button class="btn primary" type="submit">Connect</button><button class="btn" type="button">Cancel</button>');
        row.children[1].onclick = () => f.remove(); f.appendChild(row);
        f.onsubmit = (e) => { e.preventDefault(); const v = {};
          f.querySelectorAll('input').forEach((i) => v[i.name] = i.type === 'checkbox' ? i.checked : i.value);
          install('catalog', c.id, v); f.remove(); };
        card.appendChild(f); const fi = f.querySelector('input'); if (fi) fi.focus();
      };
    }
    cat.appendChild(card);
  });
  // servers (+ built-ins as the first group)
  const box = $('servers'); box.innerHTML = '';
  const groups = [{ name: '', label: 'Built in', state: 'ready', enabled: true, builtin: true, where: 'Files, designs, terminal and web search' }].concat(d.servers);
  groups.forEach((s) => {
    const tl = d.tools.filter((t) => (s.builtin ? t.kind === 'builtin' : t.server === s.name)).sort((a, b) => b.on - a.on);
    const nOn = tl.filter((t) => t.on).length;
    const card = el('div', 'srv' + (openSrv.has(s.name) ? ' open' : ''));
    const top = el('div', 'top', `<span class="sdot ${s.enabled ? s.state : ''}"></span><div class="grow"><div class="t"></div><div class="s"></div></div>`);
    top.querySelector('.t').textContent = s.label;
    const st = top.querySelector('.s');
    st.textContent = !s.enabled ? 'Off' : s.state === 'error' ? 'Did not start' : s.state === 'starting' ? 'Starting…' : `${nOn} of ${tl.length} tools on`;
    if (s.state === 'error') st.classList.add('bad');
    const more = el('button', 'more', openSrv.has(s.name) ? 'Hide' : 'Tools'); more.type = 'button';
    more.onclick = () => { openSrv.has(s.name) ? openSrv.delete(s.name) : openSrv.add(s.name); drawTools(); };
    if (tl.length) top.appendChild(more);
    if (!s.builtin) top.appendChild(sw(s.enabled, (v) => api('/api/servers/enable', { name: s.name, on: v }).then(refreshTools), 'Turn ' + s.label + ' on or off'));
    card.appendChild(top);
    if (s.state === 'error' && s.error) card.appendChild(el('div', 'err')).textContent = s.error;
    if (s.panel != null) {
      const p = el('div', 'panerow', '<span class="grow">Show the browser inside KARG</span>');
      p.appendChild(sw(s.panel, async (v) => { if (!(await api('/api/servers/panel', { name: s.name, on: v }))) toast('Wait for KARG to finish this step first.'); refreshTools(); }, 'Show the browser inside KARG'));
      card.appendChild(p);
    }
    const list = el('div', 'list');
    tl.forEach((t) => {
      const r = el('div', 'trow', `<div class="grow"><div class="n"></div><div class="dd"></div></div><label><input type="checkbox"> Always allow</label>`);
      r.querySelector('.n').textContent = t.name === 'make_design' ? 'image generator' : t.name === 'make_picture' ? 'picture model' : t.name; r.querySelector('.dd').textContent = t.desc; r.querySelector('.dd').title = t.desc;
      const al = r.querySelector('label input'); al.checked = t.always || (!d.strict && t.readonly);
      al.disabled = d.strict || t.readonly || (t.kind === 'builtin' && !['run', 'write_file', 'edit_file', 'make_design', 'make_picture'].includes(t.name));
      al.closest('label').title = d.strict ? (t.always ? 'Reading the web never asks' : 'Not available with Abliterated models') : al.disabled ? 'This tool only reads, so it never asks' : 'Use without asking each time';
      al.onchange = () => api('/api/tools/always', { id: t.id, on: al.checked });
      r.appendChild(sw(t.on, (v) => api('/api/tools/toggle', { id: t.id, on: v }).then(refreshTools), 'Use ' + t.name));
      list.appendChild(r);
    });
    if (!s.builtin) {
      const foot = el('div', 'foot', '<button class="btn" type="button">Settings</button><button class="btn" type="button">Remove</button>');
      foot.children[0].onclick = () => editEnv(s, card);
      foot.children[1].onclick = () => { if (confirm(`Remove ${s.label} from KARG?`)) api('/api/servers/remove', { name: s.name }).then(refreshTools); };
      list.appendChild(foot);
    }
    card.appendChild(list); box.appendChild(card);
  });
}
function editEnv(s, card) {
  if (card.querySelector('.envf')) return;
  const f = el('form', 'envf', `<div style="padding:0 12px 12px"><label class="field"><span>Settings (one KEY=value per line; saved values are not shown)</span>
    <textarea rows="3" style="width:100%;border:1px solid var(--line-strong);border-radius:8px;padding:8px;font:12px var(--mono);background:var(--surface);color:var(--ink)"></textarea></label>
    <div class="form-row"><button class="btn primary" type="submit">Save and restart</button><button class="btn" type="button">Cancel</button></div></div>`);
  f.querySelector('textarea').placeholder = (s.env.length ? s.env : ['API_KEY']).map((k) => k + '=').join('\n');
  f.querySelector('.form-row .btn:not(.primary)').onclick = () => f.remove();
  f.onsubmit = (e) => { e.preventDefault(); const env = {};
    f.querySelector('textarea').value.split('\n').forEach((l) => { const i = l.indexOf('='); if (i > 0) env[l.slice(0, i).trim()] = l.slice(i + 1).trim(); });
    api('/api/servers/env', { name: s.name, env }); f.remove(); };
  card.appendChild(f);
}
let logBox = $('install-log');
function install(kind, value, values) {
  logBox.hidden = false; logBox.innerHTML = '';
  api('/api/install', { kind, value, values });
}
function installEv(ev) {
  logBox.hidden = false;
  if (ev.state === 'running') { const l = el('div'); l.textContent = ev.line; logBox.appendChild(l); while (logBox.children.length > 60) logBox.firstChild.remove(); }
  else { logBox.appendChild(el('div', ev.state === 'done' ? 'done' : 'fail')).textContent = ev.text; $('add-go').disabled = false; refreshTools(); }
  logBox.scrollTop = logBox.scrollHeight;
}
$('add-form').onsubmit = (e) => {
  e.preventDefault(); const v = $('add-input').value.trim(); if (!v) return;
  $('add-go').disabled = true; install('auto', v, {}); $('add-input').value = '';
};

wireChips(); addEventListener('DOMContentLoaded', connect); input.focus();


// ---------- pictures: attach, paste or drop; the picture reader describes them for any model ----------
let pics = [], wholeDoc = false;
function drawTray() {
  const tray = $('tray'); tray.innerHTML = ''; tray.hidden = !pics.length;
  pics.forEach((p, i) => {
    const d = el('div', 'pic'); const im = p.data.startsWith('data:image') ? el('img') : el('div', 'doc');
    if (im.tagName === 'IMG') { im.src = p.data; im.alt = p.name || 'Picture'; } else im.textContent = (p.name.split('.').pop() || 'file').toUpperCase().slice(0, 4);
    const x = el('button'); x.type = 'button'; x.textContent = '×'; x.setAttribute('aria-label', 'Remove this picture');
    x.onclick = () => { pics.splice(i, 1); drawTray(); input.focus(); };
    d.append(im, x); tray.appendChild(d);
  });
  if (pics.some((p) => !p.data.startsWith('data:image'))) {          // a document is attached: KARG searches it, or reads all of it on request
    const w = el('button', 'wholebtn' + (wholeDoc ? ' on' : '')); w.type = 'button';
    w.textContent = wholeDoc ? 'Reading the whole document' : 'Read the whole document';
    w.title = 'KARG normally searches a document for the parts that answer your question. Turn this on for summaries or when it must see everything (slower).';
    w.onclick = () => { wholeDoc = !wholeDoc; drawTray(); };
    tray.appendChild(w);
  }
  syncSend();
}
function addFiles(files) {
  [...files].filter((f) => f.type.startsWith('image/') || /\.(pdf|docx|md|txt|csv|html?|json|rtf|py|js|ts|swift|c|h)$/i.test(f.name)).slice(0, 4 - pics.length).forEach((f) => {
    if (f.size > 20e6) { note('That picture is over 20 MB.'); return; }
    const r = new FileReader();
    r.onload = () => { pics.push({ name: f.name || 'pasted.png', data: r.result }); drawTray(); };
    r.readAsDataURL(f);
  });
}
$('attach').onclick = () => $('file').click();
$('file').onchange = (e) => { addFiles(e.target.files); e.target.value = ''; input.focus(); };
input.addEventListener('paste', (e) => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); addFiles(f); } });
const comp = $('composer');
['dragenter', 'dragover'].forEach((t) => document.addEventListener(t, (e) => { if ([...(e.dataTransfer?.types || [])].includes('Files')) { e.preventDefault(); comp.classList.add('drop'); } }));
['dragleave', 'drop'].forEach((t) => document.addEventListener(t, (e) => { if (t === 'dragleave' && e.relatedTarget) return; comp.classList.remove('drop'); }));
document.addEventListener('drop', (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); addFiles(e.dataTransfer.files); } });

// ---------- voice: macOS speech recognition, on this Mac, types what you say into the box ----------
let dictating = false, dictBase = '', dictIgnore = false;
if (native) $('mic').hidden = false;
function startDictation() {
  dictBase = input.value ? input.value.replace(/\s*$/, ' ') : '';
  dictating = true; dictIgnore = false; $('mic').classList.add('on'); $('mic').setAttribute('aria-label', 'Stop talking');
  native.postMessage({ action: 'dictate', on: true });
}
function stopDictation() {
  dictating = false; $('mic').classList.remove('on'); $('mic').setAttribute('aria-label', 'Talk instead of typing');
  native.postMessage({ action: 'dictate', on: false });
}
$('mic').onclick = () => { dictating ? stopDictation() : startDictation(); input.focus(); };
window.kernDictation = (text, final, err) => {
  if (err) { stopDictation(); note(err); return; }
  if (dictIgnore || (!dictating && !final)) return;
  input.value = dictBase + text; grow(); schedulePrefill();
  if (final) { dictBase = input.value.replace(/\s*$/, ' '); }
};


// ---------- first run: Personalize or Learn as I go ----------
let onboarded = true;
function showOnboard() {
  if (!page.hidden && page.querySelector('.onboard')) return;
  showPage('onboard'); page.innerHTML = `
  <div class="col onboard">${HELMET}
    <h1>Make KARG yours</h1>
    <p class="lede">KARG gets faster and sharper at the things you ask most. Pick how it learns what those are.</p>
    <div class="choices">
      <button type="button" class="choice" id="ob-personalize">
        <strong>Personalize</strong>
        <span>Choose a chat export from ChatGPT, Claude or Gemini. KARG reads your own messages here on this Mac, never uploads them,
        and learns which parts of the model your kind of questions use. Those stay exact and in memory, so your usual requests run faster.
        Works with any model you use in KARG.</span>
      </button>
      <button type="button" class="choice" id="ob-learn">
        <strong>Learn as I go</strong>
        <span>Start now. KARG notes what you ask as you use it, on this Mac only, and tunes itself to that over time.</span>
      </button>
    </div>
    <p class="fine" id="ob-msg"></p>
    <input type="file" id="ob-file" accept=".zip,.json" hidden>
  </div>`;
  const done = async (body) => {
    $('ob-msg').textContent = body.file ? 'Reading your chats on this Mac…' : '';
    const r = await fetch('/api/onboard', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { $('ob-msg').textContent = d.error || 'That file could not be read.'; return; }
    onboarded = true; showPage('home');
    if (d.imported) note(`KARG read ${d.imported} of your messages and will tune itself to them. They stay on this Mac.`);
    input.focus(); if (typeof cloudSetup === 'function') cloudSetup(null, true);
  };
  $('ob-learn').onclick = () => done({ learn: true });
  $('ob-personalize').onclick = () => $('ob-file').click();
  $('ob-file').onchange = (e) => {
    const f = e.target.files[0]; if (!f) return;
    const r = new FileReader(); r.onload = () => done({ learn: true, name: f.name, file: r.result }); r.readAsDataURL(f);
  };
}
