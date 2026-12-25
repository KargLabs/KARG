// Cloud agents (Claude Code, Codex, Antigravity, Copilot, Cursor, OpenCode, Grok Build) and the person's ranking: the model menu's top group, the two dialogs, and the
// strip that says where a chat goes. The rules themselves are kept by the backend (cloud.py).
let cloudNow = null;
const andList = (a) => a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1];
const thenList = (a) => a.join(', then ');
function cloudState(c) { cloudNow = c || null; cloudDraw(); }
function cloudDraw() {
  const c = cloudNow, strip = $('cloud-strip'), away = c && !c.local;
  strip.hidden = !c; $('model').classList.toggle('is-cloud', !!c && c.mode !== 'team');
  if (c) {
    const t = strip.querySelector('strong'), d = strip.querySelector('.d');
    if (c.mode === 'team') { t.textContent = 'Cloud agents work on this chat.'; d.textContent = ` It can go to ${andList(c.companies)}. ${c.note || ''}`; }
    else if (c.mode === 'rank') { t.textContent = c.local ? 'Ranking: KARG on this Mac is answering for now.' : `Ranking: ${c.label}${c.pick ? `, ${c.pick},` : ''} is answering.`; d.textContent = ` This chat can go to ${andList(c.companies)}.`; }
    else { t.textContent = `Cloud: ${c.label}${c.pick ? `, ${c.pick}` : ''}.`; d.textContent = ` This chat and the files it reads go to ${andList(c.companies)}.`; }
    $('cloud-change').hidden = c.mode === 'team'; $('cloud-change').textContent = c.mode === 'rank' ? 'Change' : 'Change model';
  }
  $('speed').closest('.pick').hidden = !!away;
  input.placeholder = away ? `Ask ${c.label}` : 'Ask KARG to do something';
  if (typeof crewDraw === 'function') crewDraw();
  const p = document.querySelector('#empty > p');
  if (p) { p.dataset.home = p.dataset.home || p.textContent;
    p.textContent = away ? (c.mode === 'team' && crew.ids.length > 1 ? `${c.label} work in your folder through your own accounts. They can read and edit files there. ${c.note || 'They ask before they run commands.'}` : `${c.label} works in your folder through your own account. It can read and edit files there. ${c.note || 'It asks before it runs commands.'}`) : p.dataset.home; }
}
function cloudAsk(ev) {
  const who = esc(ev.cloud), p = esc((ev.args || {}).path || 'a file');
  return ev.name === 'run' ? `${who} wants to run this command` : ev.name === 'write_file' ? `${who} wants to write <b>${p}</b>` : ev.name === 'edit_file' ? `${who} wants to edit <b>${p}</b>`
    : ev.name === 'delete_file' ? `${who} wants to delete <b>${p}</b>` : ev.name === 'read_file' ? `${who} wants to read <b>${p}</b>` : `${who} wants to use <b>${esc(pretty(ev.name))}</b>`;
}
function switchNote(t) { closeMsg(); add(el('div', 'switch-note', '<span></span>')).querySelector('span').textContent = t; stick(); }
// fills a <select> with the actual models of one AI. The AI's own program gives the list, so it fits the account; '' is the one it uses by itself
const aiModels = {};
async function modelList(id) {
  const old = aiModels[id]; if (old && Date.now() - old.t < 6e5) return old.d;
  const d = await getj('/api/cloud/models?id=' + encodeURIComponent(id)); if (d && !d.error && d.models.length) aiModels[id] = { t: Date.now(), d };
  return d || { models: [], error: true };
}
async function fillModels(sel, a, pick, name, takes) {        // takes: this AI takes over from another, so its default is the middle model
  sel.dataset.ai = a.id; sel.innerHTML = ''; sel.disabled = true; sel.appendChild(el('option')).textContent = 'Looking for models…';
  const d = await modelList(a.id); if (!sel.isConnected || sel.dataset.ai !== a.id) return;
  sel.innerHTML = ''; const opt = (to, id, text, tip) => { const o = el('option'); o.value = id; o.textContent = text; if (tip) o.title = tip; to.appendChild(o); };
  const many = d.models.length > 1; opt(sel, '', d.error && !d.models.length ? 'Default (the list could not be read)' : !many ? `${a.label} picks the model` : takes && d.middle ? `Middle model (${d.middle})` : 'Default' + (d.default ? ` (${d.default})` : ''));
  const warn = (m) => m.name + (/^(Free\. May keep|May be paid)/.test(m.about) ? `. ${m.about.replace(/\.$/, '')}` : '');
  if (many) d.models.filter((m) => !m.older).forEach((m) => opt(sel, m.id, warn(m), m.about));
  const old = d.models.filter((m) => m.older); if (old.length) { const g = el('optgroup'); g.label = 'Older models'; old.forEach((m) => opt(g, m.id, warn(m), m.about)); sel.appendChild(g); }
  if (pick && ![...sel.options].some((o) => o.value === pick)) opt(sel, pick, name || pick);
  sel.value = pick || ''; sel.disabled = sel.options.length < 2;
}
function askModels(c, only) {                             // which model each AI uses: for the menu, the ranking and tasks
  const list = c.agents.filter((a) => a.state === 'ready' && (!only || a.id === only)); if (!list.length) return toast('Set up an AI first.');
  const [v, end] = cloudDialog('rankdlg', `<h2 id="cloud-t"></h2><p>Used in the model menu, your ranking and Agent Tasks. Agents you built keep their own model. An AI that takes over from another starts on its middle model unless you choose one here.</p>
    <ul class="ranks"></ul><p class="dl-err" role="alert" hidden></p><div class="row"><button class="btn primary" type="button">Save</button><button class="btn" type="button">Cancel</button></div>`, () => {});
  v.querySelector('h2').textContent = only ? `Model for ${list[0].label}` : 'Choose models'; const [go, no] = v.querySelectorAll('.row .btn'), err = v.querySelector('.dl-err');
  list.forEach((a) => {
    const li = el('li', 'rank', '<span class="grow"><span class="t"></span></span><select></select>'), s = li.querySelector('select'); li.querySelector('.t').textContent = a.label; s.setAttribute('aria-label', `Model for ${a.label}`);
    v.querySelector('.ranks').appendChild(li); fillModels(s, a, a.pick, a.pick_name);
  });
  no.onclick = () => end(null); go.focus();
  go.onclick = async () => {
    const picks = {}; v.querySelectorAll('select').forEach((s) => { if (!s.disabled) picks[s.dataset.ai] = s.value; });
    go.disabled = true; const r = await post('/api/cloud/pick', { picks }); if (r.error) { err.hidden = false; err.textContent = r.error; go.disabled = false; return; } end(true);
  };
}
const limited = (a) => a.until && a.until * 1000 > Date.now();
function agentSub(a) {
  const also = a.about ? `. ${a.about}` : '';
  if (a.state === 'missing') return 'Not on this Mac' + also;
  if (a.state === 'old') return 'Needs an update';
  if (a.state === 'account') return 'This account cannot use it';
  if (a.state === 'signin') return 'Sign in' + also;
  if (!limited(a)) return (a.pick_name ? a.pick_name + ' · ' : '') + (a.plan || 'Ready');
  const t = new Date(a.until * 1000), today = t.toDateString() === new Date().toDateString();
  return 'Limit reached, back ' + (today ? 'at ' : t.toLocaleDateString(undefined, { weekday: 'long' }) + ' at ') + t.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
}
const openOut = (url) => native ? native.postMessage({ action: 'open', url }) : window.open(url, '_blank');
async function cloudSignin(a) {
  if (a.state === 'missing') { toast(`${a.label} is not on this Mac. Its install page is open in your browser.`); openOut(a.page); return; }
  if (a.state === 'old') { toast(`This version of ${a.label} is too old to use safely here. Its install page is open in your browser.`); openOut(a.page); return; }
  const r = await post('/api/cloud/signin', { id: a.id });
  toast(r.error || `Terminal opened ${a.company}'s own sign-in. Finish there, then choose ${a.label} here.`);
}
function rankWords(c) {
  const on = c.ranking.order.filter((id) => !c.ranking.off.includes(id)).map((id) => (c.agents.find((a) => a.id === id) || {}).label).filter(Boolean);
  const b = c.backups.find((x) => x.id === c.ranking.backup); return thenList([...on, b ? b.label : 'KARG on this Mac']);
}
function cloudMenu(menu, d) {
  const c = d.cloud; if (!c) return;
  menu.appendChild(el('div', 'grp')).textContent = 'Cloud agents (chats leave this Mac)';
  const row = (title, sub, tick, go) => {
    const b = el('button', 'two', `<span class="tick">${tick ? '✓' : ''}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`); b.type = 'button'; b.setAttribute('role', 'menuitem');
    b.querySelector('.t').textContent = title; if (sub) b.querySelector('.d').textContent = sub; else b.querySelector('.d').remove();
    b.onclick = () => { closeMenu(); go(); }; menu.appendChild(b);
  };
  const wait = () => busy && (toast('Wait for KARG to finish this reply first.'), true);
  const retry = (id) => id !== d.current || phase === 'error';
  row('Your ranking', rankWords(c), d.current === 'rank', () => { if (wait()) return; if (!c.ranked_ok) return askRanking(c); if (retry('rank')) api('/api/model', { id: 'rank' }); });
  c.agents.forEach((a) => row(a.label, a.state === 'ready' ? agentSub(a) : setupSub(a), d.current === a.id, async () => {
    if (a.state !== 'ready') return cloudSetup([a.id]);
    if (wait()) return;
    if (!a.ok) { if (!(await askCloud(a))) return; const r = await post('/api/cloud/consent', { id: a.id }); if (r.error) return toast(r.error); }
    if (retry(a.id)) api('/api/model', { id: a.id });
  }));
  row('Choose models…', '', false, () => { if (!wait()) askModels(c); });
  row('Set up your AIs…', '', false, () => cloudSetup());
  row('Change your ranking…', '', false, () => { if (!wait()) askRanking(c); });
}
function cloudDialog(cls, html, done) {                   // a dialog: Escape cancels, Tab stays inside, focus goes back
  const back = document.activeElement; document.querySelectorAll('.clouddlg').forEach((x) => x.remove());
  const v = el('div', 'viewer adult clouddlg ' + cls, `<div class="vbox" role="dialog" aria-modal="true" aria-labelledby="cloud-t">${html}</div>`);
  const end = (x) => { document.removeEventListener('keydown', key, true); v.remove(); (back && back.isConnected && back.offsetParent ? back : input).focus(); done(x); };
  const key = (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(null); return; }
    if (e.key !== 'Tab') return;
    const f = [...v.querySelectorAll('button, input, select')].filter((x) => !x.disabled), a = document.activeElement;
    if (!v.contains(a) || (e.shiftKey ? a === f[0] : a === f[f.length - 1])) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
  };
  document.addEventListener('keydown', key, true); document.body.appendChild(v); return [v, end];
}
function askCloud(a) {
  return new Promise((done) => {
    const [v, end] = cloudDialog('', `<h2 id="cloud-t"></h2><p class="a"></p>
      <p>Chats you made with KARG's own models and your saved AI history are not sent.</p>
      <p class="c"></p><p class="b"></p>
      <div class="row"><button class="btn primary" type="button"></button><button class="btn" type="button">Cancel</button></div>`, (x) => done(!!x));
    v.querySelector('h2').textContent = `${a.label} runs in the cloud`;
    v.querySelector('.a').textContent = `This chat, what you attach, and the files it reads in the chat's folder go to ${a.company} under your own account.`;
    v.querySelector('.c').textContent = a.note ? `${a.note} File changes it asks about have Undo.` : 'Commands ask you first. File changes in the folder have Undo.';
    v.querySelector('.b').textContent = `Agent Tasks use ${a.label} too while it is chosen.`;
    const [go, no] = v.querySelectorAll('.btn'); go.textContent = `Use ${a.label}`; go.onclick = () => end(true); no.onclick = () => end(null); go.focus();
  });
}
function askRanking(c) {
  const order = [...c.ranking.order], off = new Set(c.ranking.off), by = Object.fromEntries(c.agents.map((a) => [a.id, a]));
  const [v, end] = cloudDialog('rankdlg', `<h2 id="cloud-t">Your ranking</h2>
    <p>KARG starts with the first one. When it runs out of usage, the next one goes on with the same chat, on its middle model unless you choose another.</p>
    <ol class="ranks"></ol>
    <div class="rank last"><span class="grow"><span class="t">KARG on this Mac</span><span class="d">Steps in when the others are out</span></span><select aria-label="KARG model that steps in"></select></div>
    <p class="who"></p><p class="dl-err" role="alert" hidden></p>
    <div class="row"><button class="btn primary" type="button">Save and use ranking</button><button class="btn" type="button">Cancel</button></div>`, () => {});
  const ol = v.querySelector('.ranks'), sel = v.querySelector('select'), go = v.querySelector('.row .primary'), err = v.querySelector('.dl-err');
  c.backups.forEach((b) => { const o = el('option'); o.value = b.id; o.textContent = b.label; o.selected = b.id === c.ranking.backup; sel.appendChild(o); });
  if (!c.backups.length) { sel.appendChild(el('option')).textContent = 'No model downloaded'; sel.disabled = true; }
  const picks = Object.fromEntries(c.agents.map((a) => [a.id, a.pick || '']));
  const draw = (focus) => {
    ol.innerHTML = ''; let n = 0;
    order.forEach((id, i) => {
      const a = by[id]; if (!a) return; const on = !off.has(id), li = el('li', 'rank' + (on ? '' : ' off'), `<span class="n">${on ? ++n : ''}</span><span class="grow"><span class="t"></span><span class="d"></span></span>`);
      li.querySelector('.t').textContent = a.label; li.querySelector('.d').textContent = `${a.company} · ${agentSub(a)}`;
      [['up', -1, 'M6 12l4-4 4 4'], ['down', 1, 'M6 8l4 4 4-4']].forEach(([w, by_, path]) => {
        const b = el('button', 'ghost icon', `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="${path}"/></svg>`); b.type = 'button'; b.dataset.k = id + w; b.setAttribute('aria-label', `Move ${a.label} ${w}`);
        b.disabled = !order[i + by_]; b.onclick = () => { [order[i], order[i + by_]] = [order[i + by_], order[i]]; draw([id + w, id + (w === 'up' ? 'down' : 'up')]); }; li.appendChild(b);
      });
      const s = sw(on, (x) => { x ? off.delete(id) : off.add(id); draw([id + 'sw']); }, `Use ${a.label}`); s.querySelector('input').dataset.k = id + 'sw'; li.appendChild(s); ol.appendChild(li);
      if (on && a.state === 'ready') {
        const m = el('select'); m.setAttribute('aria-label', `Model for ${a.label}`); li.querySelector('.grow').appendChild(m); m.onchange = () => { picks[id] = m.value; }; fillModels(m, a, picks[id], a.pick_name, n > 1);
      }
    });
    const used = order.filter((id) => by[id] && !off.has(id)); go.disabled = !used.length;
    v.querySelector('.who').textContent = used.length ? `Each one that takes over gets the chat so far, so it can go to ${andList(used.map((id) => by[id].company))}. When a limit resets, a chat KARG answered can go back up to them. ${used.map((id) => by[id].note).filter(Boolean).join(' ')}`.trim() : 'Turn on at least one.';
    if (focus) { const b = focus.map((k) => ol.querySelector(`[data-k="${k}"]`)).find((x) => x && !x.disabled); if (b) b.focus(); }
  };
  draw(); go.disabled ? v.querySelector('.row .btn:last-child').focus() : go.focus();
  v.querySelector('.row .btn:last-child').onclick = () => end(null);
  go.onclick = async () => {
    go.disabled = true; const changed = Object.fromEntries(c.agents.filter((a) => picks[a.id] !== (a.pick || '')).map((a) => [a.id, picks[a.id]]));
    const m = Object.keys(changed).length ? await post('/api/cloud/pick', { picks: changed }) : {}; if (m.error) { err.hidden = false; err.textContent = m.error; go.disabled = false; return; }
    const r = await post('/api/cloud/ranking', { order, off: [...off], backup: sel.disabled ? c.ranking.backup : sel.value });
    if (r.error) { err.hidden = false; err.textContent = r.error; go.disabled = false; return; }
    end(true); if (!(await api('/api/model', { id: 'rank' }))) toast('Saved. KARG is busy, so choose Your ranking when it is done.');
  };
}
$('cloud-change').onclick = async () => { if (busy) return toast('Wait for KARG to finish this reply first.'); const d = await getj('/api/models'); if (d && d.cloud) (cloudNow && cloudNow.mode === 'agent' ? askModels(d.cloud, cloudNow.active) : askRanking(d.cloud)); };
if (window.cloudFirst) cloudState(window.cloudFirst);        // the backend answered before this file was loaded
