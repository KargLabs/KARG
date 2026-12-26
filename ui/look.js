// The background picture and light or dark. The backend keeps the choice (/api/look) and writes it into the page before it is drawn:
// localStorage would forget it, because KARG's address changes with every start. The pictures are in ui/look: the picture, a small soft
// copy of it that the glass panels show (much cheaper than blurring live), and a dot for the buttons.
const root = document.documentElement;
const SCENES = [['waves', 'Red waves'], ['silk', 'Red and blue silk'], ['trails', 'Light trails'], ['sky', 'Sky'], ['black', 'Plain black'], ['cream', 'Plain cream'], ['navy', 'Plain navy blue']];
const PLAIN = { black: '#000', cream: '#f3e8d2', navy: '#0f2145' }, FITS = { trails: 'dark', black: 'dark', navy: 'dark', cream: 'light' };      // what each looks best in; the switch still changes it
function lookSet(bg, theme) {
  root.dataset.bg = bg; root.dataset.theme = theme; lookDraw(); post('/api/look', { bg, theme });
}
function lookDraw() {
  const { bg, theme } = root.dataset, box = $('dots');
  box.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.bg === bg)));
  const own = box.querySelector('.own'), there = ownThere();
  if (own) { own.classList.toggle('there', there); own.title = !there ? 'Use your own picture' : bg === 'own' ? 'Change your picture' : 'Your picture'; own.setAttribute('aria-label', own.title); }
  $('theme').querySelector('span').textContent = $('theme').title = theme === 'dark' ? 'Light' : 'Dark';
}
// The person's own picture. It is made smaller here and kept only on this Mac. The panels get as solid as this picture needs for the words
// on them to stay readable, in light and in dark.
const ownFile = el('input'); ownFile.type = 'file'; ownFile.accept = 'image/*'; ownFile.hidden = true; document.body.appendChild(ownFile);
const ownThere = () => !!root.style.getPropertyValue('--own-dot');
const ownPick = () => { ownFile.value = ''; ownFile.click(); };
function ownDraw(img, w, h, q, soft) {
  const c = document.createElement('canvas'), x = c.getContext('2d', { willReadFrequently: !!soft }); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h));
  x.imageSmoothingQuality = 'high'; x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.drawImage(img, 0, 0, c.width, c.height); return [c, () => c.toDataURL('image/jpeg', q)];
}
function ownMake(img) {
  const W = img.naturalWidth, H = img.naturalHeight, f = Math.min(1, 2880 / Math.max(W, H)); if (!W || !H) throw 0;
  const big = ownDraw(img, W * f, H * f, .86)[0];
  let s = big, z = 480 / Math.max(W, H);                                                       // halved step by step, so it stays smooth
  while (s.width * .5 > W * z) s = ownDraw(s, s.width / 2, s.height / 2, 1)[0];
  const k = 28 / Math.max(W, H), tiny = ownDraw(s, Math.max(3, W * k), Math.max(3, H * k), 1, true)[0];      // so small that only soft colors are left
  const px = tiny.getContext('2d').getImageData(0, 0, tiny.width, tiny.height).data; let lo = 255, hi = 0, sum = 0;
  for (let i = 0; i < px.length; i += 4) { const v = .3 * px[i] + .59 * px[i + 1] + .11 * px[i + 2]; lo = Math.min(lo, v); hi = Math.max(hi, v); sum += v; }
  const dim = Math.min(.14, Math.max(0, (sum / (px.length / 4) - 185) / 400)); lo *= 1 - dim;      // a very bright picture is dimmed a little, or white panels would vanish on it
  const side = Math.min(W, H) * f, d = document.createElement('canvas'); d.width = d.height = 88;
  d.getContext('2d').drawImage(big, (big.width - side) / 2, (big.height - side) / 2, side, side, 0, 0, 88, 88);
  let soft = tiny; for (let i = 0; i < 4; i++) soft = ownDraw(soft, soft.width * 2, soft.height * 2, .85)[0];
  return { pictures: { '': big.toDataURL('image/jpeg', .86), '-soft': soft.toDataURL('image/jpeg', .85), '-dot': d.toDataURL('image/jpeg', .85) },
    light: Math.max(.54, (170 - lo) / (255 - lo)), dark: Math.max(.46, (hi - 74) / Math.max(1, hi - 15)), dim };
}
ownFile.onchange = () => {
  const file = ownFile.files[0]; if (!file) return;
  const url = URL.createObjectURL(file), img = new Image(), no = (e) => { URL.revokeObjectURL(url); toast(e && e.error || 'KARG could not open that picture. Try a JPG or PNG.'); };
  img.onerror = () => no(); img.onload = async () => { try { const r = await post('/api/look/own', ownMake(img)); if (!r || !r.ok) return no(r); URL.revokeObjectURL(url); ownTake(r); } catch { no(); } };
  img.src = url;
};
async function ownRemove() { const r = await post('/api/look/own', {}); if (r && r.ok) ownTake(r); }
function ownTake(r) { root.style.cssText = r.style; root.dataset.bg = r.bg; lookDraw(); if (pageNow === 'settings') showPage('settings'); }
SCENES.forEach(([id, name]) => {
  const b = $('dots').appendChild(el('button', '', '<i></i>')); b.type = 'button'; b.dataset.bg = id; b.title = name; b.setAttribute('aria-label', name);
  if (PLAIN[id]) b.firstChild.style.backgroundColor = PLAIN[id]; else b.firstChild.style.backgroundImage = `url(look/${id === 'sky' ? 'sky-day' : id}-dot.jpg)`;
  b.onclick = () => lookSet(id, FITS[id] || root.dataset.theme);
});
const ownDot = $('dots').appendChild(el('button', 'own', '<i><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 5v10M5 10h10"/></svg></i>')); ownDot.type = 'button'; ownDot.dataset.bg = 'own';
ownDot.onclick = () => ownThere() && root.dataset.bg !== 'own' ? lookSet('own', root.dataset.theme) : ownPick();
$('theme').onclick = () => lookSet(root.dataset.bg, root.dataset.theme === 'dark' ? 'light' : 'dark');
root.dataset.bg = root.dataset.bg || 'silk'; root.dataset.theme = root.dataset.theme || 'light'; lookDraw();
document.body.classList.toggle('in-app', !!native);          // room for the window's own three buttons
