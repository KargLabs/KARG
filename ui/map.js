// The Trace tab has two views. "Everything" is the full map from KARG Trace, a separate app on this Mac: the window (HistoryMap in
// app/main.swift) starts it when needed and lays its page over .map-host in a web view of its own, because that page refuses to be framed.
// "KARG files" is KARG's own map (trace.js). This file draws the switch and tells the window where the map goes.
let traceView = 'all', map = null;                    // map: only while "Everything" is on screen

function traceOpen(host, focus) {
  if (focus || !native) traceView = 'files';          // "Show in Trace" on a folder means KARG's own map
  traceClose(); host.innerHTML = '<div class="tr-views"></div><div class="tr-body"></div>';
  const [bar, body] = host.children;
  if (native) {
    bar.innerHTML = '<div class="tr-seg" role="group" aria-label="What Trace shows"><button type="button" data-view="all">Everything</button><button type="button" data-view="files">KARG files</button></div>';
    bar.querySelectorAll('button').forEach((b) => {
      b.setAttribute('aria-pressed', String(b.dataset.view === traceView));
      b.onclick = () => { if (b.dataset.view === traceView) return; traceView = b.dataset.view; traceOpen(host); host.querySelector('[aria-pressed="true"]').focus(); };
    });
  } else bar.remove();
  if (traceView === 'all') mapOpen(body); else filesOpen(body, focus);
}
function traceClose() { filesClose(); mapClose(); }

function mapOpen(host) {
  host.innerHTML = '<div class="map-host"><div class="map-say" role="status"><p></p><button type="button" class="btn" hidden>Try again</button></div></div>';
  const M = map = { root: host.firstElementChild, raf: 0, sent: '' };
  M.root.querySelector('button').onclick = () => { kernMap('starting'); native.postMessage({ action: 'mapRetry' }); };
  kernMap('starting');
  const soon = () => { if (map === M && !M.raf) M.raf = requestAnimationFrame(() => { M.raf = 0; mapPlace(); }); };
  M.ro = new ResizeObserver(soon); M.ro.observe(M.root);
  M.mo = new MutationObserver(soon); M.mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['hidden', 'class'] });
  M.soon = soon; addEventListener('resize', soon); document.addEventListener('animationend', soon);
  mapPlace();
}
function mapClose() {
  const M = map; if (!M) return; map = null;
  cancelAnimationFrame(M.raf); M.ro.disconnect(); M.mo.disconnect(); removeEventListener('resize', M.soon); document.removeEventListener('animationend', M.soon);
  M.root.remove(); native.postMessage({ action: 'mapClose' });
}
// The map lies above this page, so whatever opens over the tab would end up under it. It makes room for the Tools drawer and
// for messages, and steps aside while a menu or dialog is open.
function mapPlace() {
  if (!map) return;
  const r = map.root.getBoundingClientRect(); let right = r.right, bottom = r.bottom, hide = false;
  document.querySelectorAll('.drawer, .toast, .menu, .cmenu, .viewer').forEach((o) => {
    const b = o.getBoundingClientRect();
    if (!b.width || !b.height || b.right <= r.left || b.left >= r.right || b.bottom <= r.top || b.top >= r.bottom) return;
    if (o.matches('.drawer')) right = Math.min(right, b.left); else if (o.matches('.toast')) bottom = Math.min(bottom, b.top - 10); else hide = true;
  });
  const m = { action: 'mapPlace', x: r.left, y: r.top, w: Math.max(0, right - r.left), h: Math.max(0, bottom - r.top), hide: hide || right - r.left < 80 || bottom - r.top < 80 };
  const s = JSON.stringify(m); if (s !== map.sent) { map.sent = s; native.postMessage(m); }
}
window.kernMap = (state, text) => {                   // the window says how it went: starting, ready or failed
  if (!map) return;
  map.root.dataset.state = state; const [p, b] = map.root.firstElementChild.children;
  p.textContent = state === 'failed' ? text : state === 'ready' ? '' : 'Opening your map'; b.hidden = state !== 'failed';
};
