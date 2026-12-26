// The browser: a page of its own, or a panel beside a chat (the globe at its top right): a live view of the browser KARG's model uses. The person can use
// it too, except with Abliterated models, where it only shows the page (the server refuses the rest).
const pane = $('pane'), pimg = $('pane-img'), pview = $('pane-view'), pkeys = $('pane-keys'), purl = $('pane-url');
let beside = false, watching = false, pstate = { open: false }, pTool = false, pStrict = false, pRun = 0, pSeq = 0;
const pageOpen = () => pstate.open && pstate.url && pstate.url !== 'about:blank';

function paneOn(on, keep = true) {
  beside = on; const show = on && !pageNow || pageNow === 'web';          // beside a chat only while that chat is on screen
  pane.hidden = !show; document.body.classList.toggle('pane-on', show && !pageNow);
  const b = $('pane-btn'); b.setAttribute('aria-expanded', String(on)); b.title = on ? 'Hide the browser' : 'Browser';
  if (keep) localStorage.setItem('kern-pane-on', on ? '1' : '0'); paneDraw(); paneFit();
  if (show !== watching) { watching = show; pRun++; if (show) paneWatch(pRun); }
}
const panePage = () => paneOn(beside, false);               // another page was opened (showPage)
function paneState(s) { pstate = s; homeSmall(); if (s.show && pane.hidden) paneOn(true, false);      // KARG is opening a page: bring the panel up
  if (!s.open) { pimg.hidden = true; pimg.removeAttribute('src'); pSize = ''; } paneDraw(); paneFit(); }
function paneTools(d) { pStrict = !!d.strict; pTool = d.servers.some((s) => s.panel && s.enabled && s.state !== 'error'); paneDraw(); }
async function paneHello() { const s = await getj('/api/browser'); if (s) paneState(s); }
function paneDraw() {
  const real = pageOpen(), use = !pStrict && pTool, nav = pTool;
  if (document.activeElement !== purl) purl.value = real ? pstate.url : '';
  purl.readOnly = !nav; purl.placeholder = nav ? 'Search or type an address' : ''; purl.title = real ? pstate.title || '' : '';
  pane.querySelectorAll('[data-nav]').forEach((b) => { b.disabled = !nav || !real; });
  $('pane-out').disabled = !/^https?:/.test(pstate.url || '');
  $('pane-btn').classList.toggle('live', !!real && pane.hidden);
  $('pane-btn').setAttribute('aria-label', real && pane.hidden ? 'Browser, a page is open' : 'Browser');
  pimg.alt = real ? 'Live view of ' + (pstate.title || pstate.url) : '';
  pview.classList.toggle('hands', use); pkeys.hidden = !use || pimg.hidden;
  paneTabs();
  $('pane-empty').hidden = !pimg.hidden; $('pane-setup').hidden = pTool || pstate.open;
  $('pane-note').textContent = pstate.error || (real ? 'Loading the page' : !pTool ? 'Add the Browser tool, or turn it on, to use the browser here.'
    : 'Type an address above, or ask KARG to open a page.');
}

// the open tabs, each with a button that closes it
let pTabs = '';
function paneTabs() {
  const box = $('pane-tabs'), list = pstate.open ? pstate.list || [] : [], key = JSON.stringify([list, pstate.id]); if (key === pTabs) return; pTabs = key;
  const back = box.contains(document.activeElement); box.hidden = !list.length; box.textContent = '';
  for (const t of list) {
    let host = ''; try { host = new URL(t.url).hostname.replace(/^www\./, ''); } catch (e) { /* a blank tab */ }
    const name = t.title || host || 'New tab', on = t.id === pstate.id;
    const d = el('div', 'pane-tab' + (on ? ' on' : ''), '<button class="name" type="button"></button><button class="x" type="button">\u00d7</button>'), [n, x] = d.children;
    n.textContent = name; n.title = t.url; if (on) n.setAttribute('aria-current', 'true');
    x.title = 'Close this tab'; x.setAttribute('aria-label', 'Close tab: ' + name);
    n.onclick = () => { if (t.id !== pstate.id) tabDo({ t: 'tab', id: t.id }); }; x.onclick = () => { x.disabled = true; tabDo({ t: 'close', id: t.id }); };
    box.appendChild(d);
  }
  if (back) (box.querySelector('.on .x') || purl).focus();
}
async function tabDo(a) { const r = await post('/api/browser/do', { do: [a] }).catch(() => ({ error: 'KARG could not reach the browser.' })); if (r.error) { toast(r.error); pTabs = ''; paneTabs(); } }
async function navDo(a) { const r = await post('/api/browser/do', { do: [a] }).catch(() => ({ error: 'KARG could not reach the browser.' })); if (r && r.error) toast(r.error); }

// the page takes the panel's shape, at a width where sites still show their full layout
let pSize = '', pSizeT = null;
function paneFit() {
  clearTimeout(pSizeT); pSizeT = setTimeout(() => {
    const w0 = pview.clientWidth, h0 = pview.clientHeight; if (pane.hidden || pStrict || !pageOpen() || !w0 || !h0) return;
    const w = Math.round(Math.max(768, Math.min(1440, w0 * 1.6))), h = Math.round(w * h0 / w0), key = w + 'x' + h;
    if (key !== pSize) { pSize = key; hand({ t: 'size', w, h }); }
  }, 200);
}
new ResizeObserver(paneFit).observe(pview);

async function paneWatch(run) {
  pSeq = 0;
  while (run === pRun) {
    if (document.hidden) { await new Promise((ok) => document.addEventListener('visibilitychange', ok, { once: true })); continue; }
    try {
      const r = await fetch('/api/browser/frame?after=' + pSeq, { headers: { 'X-KARG-Token': TOKEN } });
      if (run !== pRun) return;
      if (r.status === 200) {
        pSeq = Number(r.headers.get('X-Seq')); const u = URL.createObjectURL(await r.blob()), old = pimg.src;
        if (run !== pRun || !pstate.open) { URL.revokeObjectURL(u); pSeq = 0; await new Promise((ok) => setTimeout(ok, 250)); continue; }     // the picture came before the news that a page is open: fetch it again
        await new Promise((ok) => { pimg.onload = pimg.onerror = ok; pimg.src = u; }); if (pimg.hidden) { pimg.hidden = false; paneDraw(); }
        if (old.startsWith('blob:')) URL.revokeObjectURL(old);
      } else if (r.status !== 204) throw 0;
    } catch (e) { await new Promise((ok) => setTimeout(ok, 1500)); }
  }
}

// ---- the person's own clicks and typing, sent in order, a few at a time ----
let pOut = [], pSending = false;
function hand(a) {
  if (pStrict) return;
  const last = pOut[pOut.length - 1];
  if (last && a.t === 'move' && last.t === 'move') pOut.pop();
  else if (last && a.t === 'wheel' && last.t === 'wheel') { a.dx += last.dx; a.dy += last.dy; pOut.pop(); }
  pOut.push(a); if (!pSending) sendHands();
}
async function sendHands() {
  pSending = true;
  while (pOut.length) {
    const batch = pOut; pOut = [];
    const r = await post('/api/browser/do', { do: batch }).catch(() => ({ error: 'KARG could not reach the browser.' }));
    if (r.error) { pOut = []; toast(r.error); }
    if (batch.some((a) => a.t === 'move' || a.t === 'wheel')) await new Promise((ok) => setTimeout(ok, 40));
  }
  pSending = false; paneDraw();
}
const at = (e) => { const r = pimg.getBoundingClientRect(); return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height }; };
pimg.onpointerdown = (e) => { if (pStrict) return; e.preventDefault(); pimg.setPointerCapture(e.pointerId); pkeys.focus({ preventScroll: true }); hand({ t: 'down', ...at(e), b: e.button, n: clicks(e) }); };
pimg.onpointerup = (e) => { if (!pStrict) hand({ t: 'up', ...at(e), b: e.button, n: pClick.n }); };
pimg.onpointermove = (e) => hand({ t: 'move', ...at(e) });
pimg.oncontextmenu = (e) => e.preventDefault();
pview.addEventListener('wheel', (e) => { if (pimg.hidden || pStrict) return; e.preventDefault(); const k = e.deltaMode ? 16 : 1; hand({ t: 'wheel', ...at(e), dx: e.deltaX * k, dy: e.deltaY * k }); }, { passive: false });
let pClick = { n: 0, time: 0, x: 0, y: 0 };
function clicks(e) {                                     // double and triple clicks select a word or a line
  const near = e.timeStamp - pClick.time < 400 && Math.abs(e.clientX - pClick.x) + Math.abs(e.clientY - pClick.y) < 8;
  pClick = { n: near ? Math.min(3, pClick.n + 1) : 1, time: e.timeStamp, x: e.clientX, y: e.clientY }; return pClick.n;
}
pkeys.onfocus = () => pview.classList.add('typing'); pkeys.onblur = () => pview.classList.remove('typing');
pkeys.onkeydown = (e) => {
  e.stopPropagation();                                   // Return or Escape typed into a page never answers an Allow card
  if (e.isComposing || e.key === 'Dead' || (e.key === 'Tab' && e.shiftKey)) return;
  const one = [...e.key].length === 1;
  if (e.metaKey || e.ctrlKey) {
    if (!['a', 'z', 'x', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Backspace'].includes(e.key)) return;     // the rest, like paste, works as usual
    e.preventDefault(); hand({ t: 'key', key: (e.shiftKey ? 'Shift+' : '') + 'Meta+' + e.key }); return;
  }
  if (!one && !/^(Enter|Tab|Backspace|Delete|Escape|Arrow(Up|Down|Left|Right)|Home|End|PageUp|PageDown)$/.test(e.key)) return;
  e.preventDefault(); hand(one ? { t: 'key', key: e.key } : { t: 'key', key: (e.shiftKey ? 'Shift+' : '') + (e.altKey ? 'Alt+' : '') + e.key });
};
const typed = () => { if (pkeys.value) hand({ t: 'text', text: pkeys.value }); pkeys.value = ''; };      // paste, accents, other keyboards
pkeys.oninput = (e) => { if (!e.isComposing) typed(); }; pkeys.addEventListener('compositionend', typed);

$('pane-bar').onsubmit = (e) => { e.preventDefault(); const url = purl.value.trim(); if (!url || purl.readOnly) return; purl.blur(); if (!pstate.open) $('pane-note').textContent = 'Opening the browser'; navDo({ t: 'goto', url }); };
purl.onfocus = () => purl.select();
purl.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') { purl.blur(); paneDraw(); } };
pane.querySelectorAll('[data-nav]').forEach((b) => { b.onclick = () => navDo({ t: b.dataset.nav }); });
$('pane-btn').onclick = () => paneOn(!beside);
$('pane-close').onclick = () => { if (pageNow === 'web') return showPage('home'); paneOn(false); $('pane-btn').focus(); };
$('pane-setup').onclick = () => showPage('tools');
$('pane-out').onclick = () => { if (native) native.postMessage({ action: 'open', url: pstate.url }); else window.open(pstate.url, '_blank', 'noopener'); };

// width: drag the edge, or use the arrow keys on it
function paneWidth(px, save) {
  const w = Math.round(Math.max(300, Math.min(px, innerWidth - 380)));
  document.body.style.setProperty('--pane', w + 'px'); if (save) localStorage.setItem('kern-pane', w);
}
if (Number(localStorage.getItem('kern-pane'))) paneWidth(Number(localStorage.getItem('kern-pane')));
const grip = $('pane-grip');
grip.onpointerdown = (e) => { e.preventDefault(); grip.setPointerCapture(e.pointerId); grip.onpointermove = (m) => paneWidth(innerWidth - m.clientX); };
grip.onpointerup = grip.onpointercancel = () => { if (grip.onpointermove) paneWidth(pane.offsetWidth, true); grip.onpointermove = null; };
grip.onkeydown = (e) => { const d = { ArrowLeft: 24, ArrowRight: -24 }[e.key]; if (d) { e.preventDefault(); paneWidth(pane.offsetWidth + d, true); } };
paneOn(localStorage.getItem('kern-pane-on') === '1');
