// Websites and graphics KARG made (backend/design.py): the preview in the chat, and the form for the person's own brand.
let hasBrand = null;
fetch('/api/brand?token=' + encodeURIComponent(TOKEN)).then((r) => r.json()).then((d) => { hasBrand = !!Object.values(d.brand || {}).some(Boolean); }).catch(() => {});

function designCard(toolEl, ev) {
  const site = ev.files.find((f) => /index\.html$/.test(f)), pics = ev.files.filter((f) => /\.(png|jpg)$/.test(f) && !/\/images\//.test(f)), pdf = ev.files.find((f) => /\.pdf$/.test(f));
  const main = site || pics[0] || ev.file, name = main.split('/').slice(ev.painted ? -1 : -2)[0], c = el('div', 'filecard design');
  const strip = c.appendChild(el('div', 'dstrip' + (site ? ' site' : pics.length > 1 ? ' many' : '')));
  (site ? [ev.preview] : pics).filter(Boolean).forEach((p, i) => {
    const b = el('button', 'dpic'), im = el('img'); b.type = 'button'; b.setAttribute('aria-label', site ? 'Open the website' : `Look at picture ${i + 1}`);
    im.alt = ''; im.loading = 'lazy'; im.src = fileUrl(p) + '&v=' + encodeURIComponent(ev.id); im.onerror = () => b.remove(); im.onload = stick; b.appendChild(im);
    if (/ different \w+ options, /.test(ev.text || '')) { b.classList.add('opt'); b.appendChild(el('span', 'dnum')).textContent = i + 1; }
    b.onclick = () => (site ? fileAct('openFile', site) : viewFile(p)); strip.appendChild(b);
  });
  const row = c.appendChild(el('div', 'drow', '<span class="fname"></span><span class="fact"></span>')), act = row.querySelector('.fact');
  row.querySelector('.fname').textContent = name;
  const add = (t, f) => { const b = el('button', 'flink'); b.type = 'button'; b.textContent = t; b.onclick = f; act.appendChild(b); };
  add(site ? 'Open website' : 'Open', () => fileAct('openFile', main));
  if (pdf) add('Open PDF', () => fileAct('openFile', pdf));
  if (native) add('Show in Finder', () => fileAct('revealFile', main));
  if (ev.painted) add('Save a copy', () => fileAct('saveCopy', main));
  if (hasBrand === false && !ev.painted) add('Use my logo and colors', openBrand);
  if (ev.check && ev.check.length) {
    const w = c.appendChild(el('div', 'dcheck', '<b>Check these before you use it.</b> You did not mention them, so the model may have made them up.<ul></ul>'));
    ev.check.forEach((t) => { w.querySelector('ul').appendChild(el('li')).textContent = t; });
  }
  toolEl.after(c);
}

function openBrand() {
  showPage('tools');
  setTimeout(() => { $('brand').scrollIntoView({ block: 'center' }); const i = $('brand').querySelector('input'); if (i) i.focus({ preventScroll: true }); }, 250);
}

async function drawBrand() {
  let d; try { d = await (await fetch('/api/brand?token=' + encodeURIComponent(TOKEN))).json(); } catch (e) { return; }
  const b = d.brand, f = $('brand'); hasBrand = Object.values(b).some(Boolean); f.innerHTML = '';
  f.appendChild(el('p', 'hint')).textContent = 'Your images and websites use this look by themselves. It stays on this Mac. If you add a logo and no colors, KARG takes the colors from the logo.';
  const field = (label, input) => { const l = el('label', 'field', '<span></span>'); l.querySelector('span').textContent = label; l.appendChild(input); f.appendChild(l); return input; };
  const text = (v, ph) => { const i = el('input'); i.value = v || ''; i.placeholder = ph; i.autocomplete = 'off'; i.spellcheck = false; return i; };
  const pick = (list, v, none) => { const s = el('select'); [['', none], ...list.map((x) => [x, x[0].toUpperCase() + x.slice(1)])].forEach(([k, t]) => { const o = el('option'); o.value = k; o.textContent = t; s.appendChild(o); }); s.value = v || ''; return s; };
  const name = field('Name', text(b.name, 'Your business or your own name'));
  const box = el('div', 'swatches'), cols = (b.colors || '').match(/#[0-9a-f]{6}/gi) || [];
  const draw = () => {
    box.innerHTML = '';
    cols.forEach((c, n) => {
      const w = el('span', 'sw1'), i = el('input'); i.type = 'color'; i.value = c; i.setAttribute('aria-label', `Color ${n + 1}`); i.oninput = () => { cols[n] = i.value; };
      const x = el('button', 'flink', 'Remove'); x.type = 'button'; x.onclick = () => { cols.splice(n, 1); draw(); }; w.append(i, x); box.appendChild(w);
    });
    if (cols.length < 4) { const a = el('button', 'btn', 'Add a color'); a.type = 'button'; a.onclick = () => { cols.push(['#1b5cff', '#11161c', '#ffffff', '#f2b66d'][cols.length]); draw(); }; box.appendChild(a); }
  };
  draw(); const cw = el('div', 'field', '<span>Colors</span>'); cw.appendChild(box); f.appendChild(cw);
  const style = field('Style', pick(d.looks, b.style, 'Let KARG choose')), font = field('Font', pick(d.fonts, b.font, 'Let KARG choose')), handle = field('Handle on posts', text(b.handle, '@yourname'));
  const logo = el('input'); logo.type = 'file'; logo.accept = 'image/png,image/jpeg,image/svg+xml'; field(b.logo ? 'Logo (saved; choose a file to replace it)' : 'Logo', logo);
  const row = el('div', 'form-row', '<button class="btn primary" type="submit">Save</button><button class="btn" type="button">Clear</button>'); f.appendChild(row);
  row.children[1].onclick = async () => { if (hasBrand && confirm('Forget your saved brand? Designs you already made stay as they are.')) { await post('/api/brand', { clear: true }); drawBrand(); } };
  f.onsubmit = async (e) => {
    e.preventDefault(); const body = { name: name.value, colors: cols.join(' '), style: style.value, font: font.value, handle: handle.value };
    if (logo.files[0]) body.logo_data = await new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(logo.files[0]); });
    const r = await post('/api/brand', body); if (r && r.error) return toast(r.error); toast('Saved. New designs will use it.'); drawBrand();
  };
}
new MutationObserver(() => { if (!$('tools').hidden) drawBrand(); }).observe($('tools'), { attributes: true, attributeFilter: ['hidden'] });
