// How much KARG does without asking: the button by the message box. The backend keeps the level and applies it (permissions.py).
const LEVELS = [
  ['ask', 'Ask me first', 'Asks before it runs a command, acts on a web page or sends something.', ''],
  ['free', 'Hands-free', 'Uses the browser, your files and your tools without asking, also to send forms and messages. Only the terminal asks.', 'M7.3 9.8l2 2 3.5-3.7'],
  ['full', 'Full access', 'Never asks. KARG can do everything, the terminal included.', 'M10 6.6v3.9M10 13v.2'],
];
const pmenu = $('perm-menu');
let perm = { level: 'ask', known: false }, permLocked = false;
const PERM_ALL = 'Full access is on, so commands run without asking, whatever you choose here. Abliterated models still ask.';      // under the forms of a task and a goal
const permHeld = () => permLocked || typeof friendKept === 'function' && friendKept();               // what always asks, whatever was chosen
function permNow() { return permHeld() ? 'ask' : perm.level; }
function permSet(p) { if (p) perm = { level: p.level, known: p.known }; permDraw(); }
function permStrict(on) { permLocked = !!on; permDraw(); }
function permDraw() {
  const [id, name, , mark] = LEVELS.find((l) => l[0] === permNow()) || LEVELS[0], b = $('perm');
  $('perm-name').textContent = name; $('perm-mark').setAttribute('d', mark); b.dataset.level = id;
  b.title = permHeld() ? permLocked ? 'Abliterated models always ask first' : 'A chat shared with a friend always asks first' : 'Choose what KARG does without asking'; b.setAttribute('aria-label', `Permissions: ${name}`);
}
function openPerm() {
  pmenu.hidden = false; $('perm').setAttribute('aria-expanded', 'true'); pmenu.innerHTML = '';
  pmenu.appendChild(el('div', 'grp')).textContent = 'Permissions';
  LEVELS.forEach(([id, name, text]) => {
    const on = id === permNow(), b = pmenu.appendChild(el('button', 'two', `<span class="tick">${on ? '✓' : ''}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`));
    b.type = 'button'; b.setAttribute('role', 'menuitemradio'); b.setAttribute('aria-checked', String(on)); b.disabled = permHeld() && !on;
    b.querySelector('.t').textContent = name; b.querySelector('.d').textContent = text;
    b.onclick = () => { closePerm(); $('perm').focus(); if (!on) permPick(id); };
  });
  pmenu.appendChild(el('div', 'empty-note')).textContent = permHeld() ? permLocked ? 'Abliterated models always ask first. Your choice for the other models is kept.' : 'A chat you share with a friend always asks first. Your choice for your other chats is kept.' : 'KARG remembers this for every chat. Abliterated models always ask first.';
  (pmenu.querySelector('[aria-checked="true"]') || pmenu.querySelector('button')).focus();
}
function closePerm() { pmenu.hidden = true; $('perm').setAttribute('aria-expanded', 'false'); }
$('perm').onclick = (e) => { e.stopPropagation(); closeFolders(); closeMenu(); closeSpeed(); pmenu.hidden ? openPerm() : closePerm(); };
document.addEventListener('click', (e) => { if (!pmenu.hidden && !pmenu.contains(e.target)) closePerm(); });
pmenu.addEventListener('keydown', (e) => {
  const all = [...pmenu.querySelectorAll('button:not(:disabled)')], i = all.indexOf(document.activeElement), to = { ArrowDown: i + 1, ArrowUp: i - 1 }[e.key];
  if (to != null) { e.preventDefault(); all[(to + all.length) % all.length].focus(); }
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePerm(); $('perm').focus(); }        // only the menu closes: Escape would also say no to an open question
});
async function permPick(level) {
  if (level === 'full' && !perm.known && !(await askFull())) return;
  const r = await post('/api/permission', { level, understood: level === 'full' });
  if (r.error) return toast(r.error); permSet(r);
}
function askFull() {                                    // once: after this, Full access is one click
  return new Promise((done) => {
    const v = el('div', 'viewer adult', `<div class="vbox" role="dialog" aria-modal="true" aria-labelledby="full-t"><h2 id="full-t">Give KARG full access?</h2>
      <p>KARG will run terminal commands, change files, use websites you are signed in to and send things, all without asking. That includes your goals, agent tasks, cloud AIs and messages from your phone.</p>
      <p>A web page or a file can hide instructions that fool a model. Undo brings back files in your folder, but not everything a command changes, and nothing that was sent.</p>
      <p>You can switch back at any time with the same button. KARG explains this only once.</p>
      <div class="row"><button class="btn primary" type="button">Turn on Full access</button><button class="btn" type="button">Cancel</button></div></div>`);
    const [go, no] = v.querySelectorAll('.btn'), end = (ok) => { document.removeEventListener('keydown', key, true); v.remove(); $('perm').focus(); done(ok); };
    const key = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(false); }
      if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === go ? no : go).focus(); }
    };
    go.onclick = () => end(true); no.onclick = () => end(false); v.onclick = (e) => { if (e.target === v) end(false); };
    document.addEventListener('keydown', key, true); document.body.appendChild(v); no.focus();
  });
}
permDraw();
