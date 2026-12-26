// Work on this with a friend: the invite, the three words, both teams side by side, and what a friend sends into the output chat.
// The backend (friends.py) keeps the connection and decides what may go out; this only draws it. See FRIENDS.md.
let friendsS = null, friendAt = null, friendAsked = '';                  // the state; the objective whose invite link is on screen; the words a dialog already told about
const friendIcon = (p) => `<svg viewBox="0 0 20 20" aria-hidden="true">${p}</svg>`;
const EYE = friendIcon('<path d="M2.5 10S5.3 5 10 5s7.5 5 7.5 5-2.8 5-7.5 5-7.5-5-7.5-5z"/><circle cx="10" cy="10" r="2.2"/>'), LOCK = friendIcon('<rect x="4.5" y="9" width="11" height="7.5" rx="2"/><path d="M7 9V6.8a3 3 0 0 1 6 0V9"/>');
const PAIR = '<span class="duo" aria-hidden="true"><span class="helm"><i></i></span><span class="helm theirs"><i></i></span></span>';
const friendShare = (id) => ((friendsS || {}).shares || []).find((s) => s.id === id);
const friendHere = () => curChat.id && ((friendsS || {}).shares || []).find((s) => s.state === 'on' && s.chat === curChat.id);      // the open chat is shared right now
const friendLevel = (cid) => cid && ((friendsS || {}).levels || {})[cid] || null;                                                             // it is, or was: how much goes ahead there without asking (permissions.js)
const friendName = (s) => (s.friend && s.friend.name) || 'Your friend';
const friendProblem = (s) => ({ pro: 'One of you needs KARG Pro for this. It starts by itself once one of you has it.', off: 'The service that links your Macs is taking a break. KARG tries again by itself.', offline: 'KARG can’t reach the internet right now. It tries again by itself.' }[s.problem] || '');

let friendTurn = 0;
async function friendLoad() { const n = ++friendTurn, s = await getj('/api/friends').catch(() => null); if (s && n === friendTurn) friendSet(s); }           // an answer that was overtaken by a newer one is dropped
async function friendDo(what, body) { const r = await post('/api/friends/' + what, body); if (r.error) { toast(r.error); return null; } friendSet(r); await arenaFresh(); return r; }
function friendSet(s) {
  friendsS = s; friendTurn += 1; friendBar(); const in_ = s.shares.find((x) => arenaAt === 'join:' + x.id && x.oid); if (in_) { arenaGo(in_.oid); toast(`You’re in. You and ${friendName(in_)} work on this together now.`); }
  s.shares.filter((x) => x.state === 'ended' && !x.oid).forEach((x) => { toast(x.note || 'The invite is over.'); post('/api/friends/forget', { id: x.id }); });
  const box = page.querySelector('.arena'); if (box && !arenaNaming && !arenaMenu) { if (arenaData && (!in_ || arenaData.objectives.some((o) => o.id === in_.oid))) arenaDraw(box); arenaLoad(box); }
  const w = s.shares.find((x) => x.role === 'host' && x.state === 'words' && x.words); if (!w) { if (friendAsked) document.querySelectorAll('.frienddlg').forEach((v) => v.remove()); friendAsked = ''; return; }
  if (friendAsked === w.id || friendOnScreen(w)) return; friendAsked = w.id; friendKnock(w);
}
const friendOnScreen = (s) => pageNow === 'tasks' && arenaAt === s.oid && !arenaNaming;
function friendGo(oid) { arenaNaming = null; arenaGo(oid); showPage('tasks'); }
function friendKnock(s) {                             // somebody opened the link while another page is open
  const v = el('div', 'viewer adult phonedlg frienddlg', '<div class="vbox" role="alertdialog" aria-modal="true"><h2></h2><p></p><div class="row"><button class="btn primary" type="button">Compare the words</button><button class="btn" type="button">Later</button></div></div>'), b = v.firstChild, back = document.activeElement;
  b.children[0].textContent = `${friendName(s)} opened your link`; b.children[1].textContent = 'Check that it’s really your friend. Nobody gets in until you say yes.'; b.setAttribute('aria-label', b.children[0].textContent);
  const [yes, no] = b.querySelectorAll('.btn'), end = () => { v.remove(); document.removeEventListener('keydown', key, true); }, key = (e) => { if (!v.isConnected) return end(); if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); if (back) back.focus(); } };
  yes.onclick = () => { end(); friendGo(s.oid); }; no.onclick = () => { end(); if (back) back.focus(); }; document.addEventListener('keydown', key, true); document.body.appendChild(v); no.focus();
}

// ---- small pieces ----
const friendBtn = (box, text, go, cls, k) => { const b = box.appendChild(el('button', 'btn' + (cls ? ' ' + cls : ''))); b.type = 'button'; b.textContent = text; b.dataset.k = k || 'friend:' + text; b.onclick = async () => { b.disabled = true; await go(b); b.disabled = false; }; return b; };
function friendFacts(det, title, icon, facts) { det.appendChild(el('h3')).textContent = title; const u = det.appendChild(el('ul', 'facts')); facts.forEach((t) => { u.appendChild(el('li', '', icon + '<span></span>')).lastChild.textContent = t; }); }
function friendWords(box, words) { const w = box.appendChild(el('div', 'words3')); w.setAttribute('aria-label', words.join(', ')); words.forEach((x) => { w.appendChild(el('span')).textContent = x; }); }
function friendSwitch(box, title, sub, on, change) { const l = box.appendChild(el('label', 'swrow card-row', '<span class="grow"><b></b><span class="d"></span></span>')); l.querySelector('b').textContent = title; const d = l.querySelector('.d'); d.textContent = sub || ''; d.hidden = !sub; const s = l.appendChild(sw(on, change, title)); return { l, d, input: s.querySelector('input') }; }
const friendAvatar = (name, theirs) => { const a = el('span', 'who-av' + (theirs ? ' theirs' : '')); a.textContent = ([...(name || '?')][0] || '?').toUpperCase(); a.setAttribute('aria-hidden', 'true'); return a; };
function friendPrivate(det) {
  friendFacts(det, 'Your friend sees', EYE, ['The goal and its parts', 'The output chat, and the names of your agents', 'Documents you switch on']);
  friendFacts(det, 'Stays yours', LOCK, ['Every other objective, chat and file', 'Your Trace map and history', 'Your models, AI accounts and other Macs', 'Permissions: only you choose what your agents may do on your Mac']);
}

// ---- the owner's side ----
function friendCard(stage, o) {                       // on an objective nobody shares yet
  const f = arenaData.friends, s = o.share, g = o.goal; if (!f || !f.offered || g && g.guest) return;
  if (s && s.state === 'invite') {
    const c = stage.appendChild(el('div', 'pal waiting', '<div class="grow"><strong></strong><p></p></div>')); c.querySelector('strong').textContent = 'Waiting for your friend to open the invite'; c.querySelector('p').textContent = friendProblem(s) || 'Nobody gets in until you say yes.';
    friendBtn(c, 'Show the link', () => { friendAt = o.id; arenaDraw(page.querySelector('.arena')); }); return;
  }
  const c = stage.appendChild(el('div', 'pal', PAIR + '<div class="grow"><p></p></div>')); c.querySelector('p').textContent = 'Your agents and theirs team up. Everything lands in one output chat you both see.';
  friendBtn(c, 'Work on this with a friend', () => friendInvite(o), 'primary', 'pal:' + o.id);
}
function friendSide(det) { det.replaceChildren(); friendPrivate(det); }
function friendInvite(o) {
  const f = el('form', 'pform pal-form', `<h1>Work on this with a friend</h1><p>Your friend brings their own agents. Yours run on your Mac, theirs run on their Mac.</p>
    <label>Your name<input name="name" maxlength="30" required autocomplete="off" placeholder="The name your friend sees"></label>
    <div class="share"><span class="lab">Share from the start</span></div><p class="err" role="alert" hidden></p>
    <div class="form-row"><button class="btn primary" type="submit">Make an invite link</button><button class="btn" type="button">Cancel</button></div>`), list = f.querySelector('.share'), docs = new Set(), err = f.querySelector('.err');
  let work = false; f.elements.name.value = (friendsS || {}).name || arenaData.friends.name || '';
  const w = friendSwitch(list, 'What your agents made so far', 'Looking…', false, (on) => { work = on; });
  post('/api/friends/work', { objective: o.id }).then((r) => { if (!r.error && r.files) w.d.textContent = `${plural(r.files, 'file')}, ${kb(r.size)}`; else { w.d.textContent = r.error || 'Nothing yet'; w.input.disabled = true; } });
  o.docs.forEach((d) => friendSwitch(list, d.name, kb(d.size), false, (on) => { if (on) docs.add(d.name); else docs.delete(d.name); }));
  f.querySelector('[type=button]').onclick = arenaHideForm; f.onkeydown = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); arenaHideForm(); } };
  f.onsubmit = async (e) => {
    e.preventDefault(); const go = f.querySelector('[type=submit]'); go.disabled = true; err.hidden = true;
    const r = await post('/api/friends/invite', { objective: o.id, name: f.elements.name.value, docs: [...docs], work }); go.disabled = false;
    if (r.error) { err.textContent = r.error; err.hidden = false; return; } friendAt = o.id; arenaNaming = null; friendSet(r); arenaFresh();
  };
  arenaShowForm(f); friendSide(page.querySelector('.det')); arenaPanel(page.querySelector('.arena'), true); (f.elements.name.value ? f.querySelector('[type=submit]') : f.elements.name).focus();
}
function friendLink(stage, det, o) {
  const s = o.share; stage.innerHTML = '<h1>Send this link to your friend</h1><div class="linkrow"><input readonly aria-label="Invite link"></div><p></p><div class="pal waiting"><span class="pulse" aria-hidden="true"></span><strong role="status"></strong></div><div class="form-row"></div>';
  const row = stage.children[1], i = row.firstChild, acts = stage.lastChild; i.value = s.link; i.onfocus = () => i.select();
  friendBtn(row, 'Copy link', async (b) => { try { await navigator.clipboard.writeText(s.link); } catch (e) { i.focus(); i.select(); document.execCommand('copy'); } b.textContent = 'Copied'; }, 'primary');
  stage.children[2].textContent = `It works for one person, once, in the next ${s.left > 5400 ? Math.round(s.left / 3600) + ' hours' : Math.max(1, Math.round(s.left / 60)) + ' minutes'}. Nobody gets in until you say yes.`;
  stage.querySelector('strong').textContent = friendProblem(s) || 'Waiting for your friend to open it';
  friendBtn(acts, 'Back to the job', () => { friendAt = null; arenaDraw(page.querySelector('.arena')); }); friendBtn(acts, 'Cancel the invite', () => friendDo('stop', { id: s.id }), 'bad'); friendSide(det);
}
function friendCheck(stage, det, o) {                 // somebody opened it: is it them?
  const s = o.share, who = friendName(s); stage.innerHTML = '<h1></h1><p></p>'; stage.children[0].textContent = `${who} opened your link`; friendSide(det);
  if (!s.words) { stage.children[1].textContent = friendProblem(s) || `Waiting for ${who}’s Mac to be online again.`; friendBtn(stage.appendChild(el('div', 'form-row')), 'Cancel the invite', () => friendDo('stop', { id: s.id }), 'bad'); return; }
  stage.children[1].textContent = `Call ${who}. If ${who} reads you the same three words, it’s really ${who}.`; friendWords(stage, s.words);
  const acts = stage.appendChild(el('div', 'form-row')), allow = () => friendDo('allow', { id: s.id, ok: true, words: s.words });
  friendBtn(acts, `They match, let ${who} in`, () => { if (native) askOwner(`let ${who} work on this with you`, (ok) => { if (ok) allow(); }); else return allow(); }, 'primary'); friendBtn(acts, `That’s not ${who}`, () => friendDo('allow', { id: s.id, ok: false }), 'bad');
  stage.appendChild(el('p', 'd')).textContent = native ? 'Your Mac asks for Touch ID or your password.' : '';
}

// ---- the friend's side ----
const friendJobs = () => ((friendsS || {}).shares || []).filter((s) => s.role === 'guest' && ['join', 'words'].includes(s.state)).map((s) => ({ id: 'join:' + s.id, name: s.title || 'Invite', text: s.words ? 'Tell the words' : 'Opening', ask: !!s.words, join: s }));
function friendPaste(stage, link) {                   // on the page for a new job, and from a clicked link
  const f = stage.appendChild(el('form', 'pal paste', '<div class="grow"><strong>Got an invite?</strong><p>Click the link your friend sent, or paste it here.</p></div><div class="fields"><input name="link" required autocomplete="off" spellcheck="false" aria-label="Invite link" placeholder="Invite link"><input name="name" required maxlength="30" autocomplete="off" aria-label="Your name" placeholder="Your name"><button class="btn primary" type="submit">Join</button></div><p class="err" role="alert" hidden></p>')), E = f.elements, err = f.querySelector('.err');
  E.link.value = link || ''; E.name.value = (friendsS || {}).name || ''; f.oninput = () => { arenaNaming = f; };           // what is typed here is not drawn over
  f.onsubmit = async (e) => {
    e.preventDefault(); const b = f.querySelector('button'); b.disabled = true; err.hidden = true; const r = await post('/api/friends/join', { link: E.link.value, name: E.name.value }); b.disabled = false;
    if (r.error) { err.textContent = r.error; err.hidden = false; return; } arenaNaming = null; arenaGo('join:' + r.id); friendSet(r); arenaFresh();
  };
  return f;
}
function friendJoin(stage, det, s) {
  const who = friendName(s), good = agentsMade.filter((a) => a.friend && !a.problem), left = agentsMade.length - good.length;
  if (s.state === 'words' && !s.ais) { s.ais = good.slice(0, 3).map((a) => a.id); post('/api/friends/bring', { id: s.id, ais: s.ais }).then((r) => { if (r.error) { s.ais = []; toast(r.error); } }); }
  if (s.state === 'join') { stage.innerHTML = '<h1>Opening the invite</h1><p role="status"></p>'; stage.children[1].textContent = friendProblem(s) || 'Waiting for your friend’s Mac. It needs to be on, with KARG open.'; } else {
    stage.innerHTML = '<div class="hi"><h1></h1></div><p class="big"></p><h2>Bring your agents</h2><div class="pals"></div><p class="d"></p><h2></h2>'; const k = stage.children;
    k[0].prepend(friendAvatar(who, true)); k[0].lastChild.textContent = `${who} wants to team up with you`; k[1].textContent = s.title;
    const put = (id, on) => { const next = on ? [...s.ais, id] : s.ais.filter((x) => x !== id); return friendDo('bring', { id: s.id, ais: next }); };
    good.forEach((a) => { const r = friendSwitch(k[3], a.name, a.role, (s.ais || []).includes(a.id), async (on) => { if (!await put(a.id, on)) r.input.checked = !on; }); r.input.dataset.k = 'bring:' + a.id; });
    k[4].textContent = !good.length ? 'KARG itself works on it for you. You can choose agents later.' : left ? `${plural(left, 'agent')} can’t be kept to one folder yet, so ${left > 1 ? 'they stay' : 'it stays'} out. Agents on Claude Code or on a model on this Mac can join.` : ''; k[4].hidden = !k[4].textContent;
    k[5].textContent = `Tell ${who} these words`; if (s.words) { friendWords(stage, s.words); stage.appendChild(el('p')).textContent = `You’re in when ${who} says they match.`; } else stage.appendChild(el('p')).textContent = friendProblem(s) || `Waiting for ${who}’s Mac to be online again.`;
  }
  friendBtn(stage.appendChild(el('div', 'form-row')), 'Don’t join', () => friendDo('stop', { id: s.id }));
  friendFacts(det, 'Good to know', LOCK, ['Your agents run on your Mac, with your models', `They ask you, never ${who === 'Your friend' ? 'your friend' : who}, before running a command`, `${who} sees only what your agents send to the output chat`, 'They work in one new folder and leave the rest of your Mac alone', 'You can leave whenever you like']);
}
window.kernJoin = (link) => { friendsS && friendsS.offered === false ? toast('Working with a friend is not available in this version of KARG.') : (friendGo('new'), setTimeout(() => { const f = page.querySelector('.paste'); if (!f) return; f.elements.link.value = String(link || ''); arenaNaming = f; (f.elements.name.value ? f.querySelector('button') : f.elements.name).focus(); }, 0)); };      // a clicked link only fills the box: joining takes a press

// ---- together ----
function friendMate(name, what, state, word, theirs, go, k) {
  const b = el(go ? 'button' : 'div', `mate s-${state}${theirs ? ' theirs' : ''}`, '<span class="helm"><i></i></span><span class="grow"><b></b><span class="what"></span><span class="st"></span></span>'); if (go) { b.type = 'button'; b.onclick = go; b.dataset.k = k; b.setAttribute('aria-pressed', String(arenaSel === k.slice(5))); }
  b.querySelector('b').textContent = name; b.querySelector('.what').textContent = b.title = what; b.querySelector('.what').hidden = !what; b.querySelector('.st').textContent = word; return b;
}
function friendTogether(stage, o) {                   // the middle: both teams
  const s = o.share, who = friendName(s), g = o.goal, guest = s.role === 'guest';
  stage.innerHTML = '<header><div class="grow"><h1></h1><p class="d"></p></div><div class="acts"></div></header><div class="goalbox"></div><div class="asks"></div><div class="teams"></div>'; const [h, box, asks, teams] = stage.children, acts = h.querySelector('.acts');
  stage.setAttribute('aria-label', o.name); h.querySelector('h1').textContent = o.name; h.querySelector('.d').textContent = h.querySelector('.d').title = g && g.goal || (guest ? `${who} sets the goal. Your agents start when there is a part for them.` : 'Set the goal, and both teams start.');
  goalActs(o, acts, box); acts.appendChild(arenaOutput(o)); if (g) g.asks.forEach((a) => asks.appendChild(goalAsk({ ...a, goal: o.id }, g.ask))); s.held.forEach((x) => asks.appendChild(friendHeld(s, x)));
  const team = (name, theirs, note) => { const t = teams.appendChild(el('section', 'team', '<h2></h2>')), hh = t.firstChild; hh.append(friendAvatar(theirs ? who : (friendsS || {}).name, theirs), name); if (note) t.appendChild(el('p', 'd')).textContent = note; return t; };
  const mine = team('Your team'), nodes = picNodes(o); nodes.forEach((a) => { const k = 'a:' + (a.id || a.name); mine.appendChild(friendMate(a.name, a.state === 'idle' && !a.work.length ? '' : a.text, a.state, picWord(a.state), false, () => arenaTo(o.id, arenaSel === k ? null : k), `mate:${k}`)); });
  const col = teams.appendChild(el('div', 'team-col')), f = s.friend, away = !s.here; teams.appendChild(col); const wait = away ? f.asleep ? `${who}’s Mac is asleep. This team goes on when it wakes.` : `${who}’s Mac is offline. This team may go on, and you see it when it’s back.` : '';
  const their = team(`${who}’s team`, true, wait); col.appendChild(their); f.agents.forEach((a) => their.appendChild(friendMate(a.name, a.part || a.role, away && a.state === 'working' ? 'stopped' : a.state, a.state === 'waiting' ? `Waiting for ${who}’s OK` : away && a.state === 'working' ? f.asleep ? 'Asleep' : 'Not reachable now' : picWord(a.state), true)));
  if (!f.agents.length) their.appendChild(el('p', 'd')).textContent = `${who} has no agent on this yet.`;
  if (!guest) stage.appendChild(arenaDocs(stage, o));
  const free = s.parts.filter((p) => p.team === 'free' && p.state !== 'done'); if (!free.length) return;
  const fr = col.appendChild(el('section', 'team free', '<h2>Nobody has these yet</h2>')); free.forEach((p) => { const r = fr.appendChild(el('div', 'mate', '<span class="grow"><b></b></span>')); r.querySelector('b').textContent = p.text; friendBtn(r, 'Give to my team', () => friendDo('take', { id: s.id, part: p.id }), 'small', 'take:' + p.id).setAttribute('aria-label', `Give “${p.text}” to my team`); });
}
function friendHeld(s, x) {                           // something of yours that did not go out by itself
  const who = friendName(s), c = el('section', 'goal-ask', '<strong></strong><p></p><pre></pre><p class="at"></p><div class="ask-row"></div>'); c.setAttribute('aria-label', 'Not sent yet'); c.children[0].textContent = `${x.who ? x.who + '’s answer' : 'Your message'} was not sent to ${who}`; c.children[1].textContent = x.why;
  c.children[2].textContent = x.text.length > 400 ? x.text.slice(0, 400) + '…' : x.text; c.children[2].hidden = !x.text; c.children[3].textContent = x.files.length ? `With ${x.files.length > 3 ? plural(x.files.length, 'file') : andList(x.files)}` : ''; c.children[3].hidden = !x.files.length;
  const row = c.lastChild, go = (send) => () => friendDo('held', { id: s.id, held: x.id, send }); friendBtn(row, `Send to ${who}`, go(true), '', 'held-yes:' + x.id); friendBtn(row, 'Keep it here', go(false), '', 'held-no:' + x.id); return c;
}
function friendPerm(det, s) {                         // the same choice as the button in the output chat, where the questions are answered
  const now = friendLevel(s.chat); if (!now) return;
  det.appendChild(el('h3')).textContent = 'Permissions on this Mac'; const w = det.appendChild(el('select', 'permsel')), d = det.appendChild(el('p', 'd')); w.setAttribute('aria-label', 'Permissions on this Mac'); w.dataset.k = 'friend-perm:' + s.id;
  LEVELS.forEach(([id, name]) => { const x = w.appendChild(el('option')); x.value = id; x.textContent = name; }); w.value = now.level; d.textContent = FRIEND_LEVELS[now.level];
  w.onchange = async () => { const go = w.value; w.value = now.level; if (await permPick(go, now.oid)) await arenaFresh(); };
}
function friendDet(det, o) {                          // the right: how far it is, who is there, what each side sees
  const s = o.share, who = friendName(s), done = s.parts.filter((p) => p.state === 'done').length, all = s.parts.length, f = s.friend, guest = s.role === 'guest';
  const h = det.appendChild(el('div', 'togeth', '<div><h2>Together</h2><span></span></div><div class="goal-bar"><i></i></div>')); h.querySelector('div > span').textContent = all ? `${done} of ${all} parts done` : 'No parts yet'; h.querySelector('i').style.width = (all ? done / all * 100 : 0) + '%';
  const person = (name, text, theirs) => { const p = det.appendChild(el('div', 'person', '<div><b></b><span class="d"></span></div>')); p.prepend(friendAvatar(theirs ? who : (friendsS || {}).name, theirs)); p.querySelector('b').textContent = name; p.querySelector('.d').textContent = text; };
  person('You', friendProblem(s) || 'Here now'); person(who, s.here ? 'Here now' : f.asleep ? 'Mac asleep' : 'Not here right now', true); if (s.waiting) det.appendChild(el('p', 'd')).textContent = `${plural(s.waiting, 'message')} waiting. ${who} gets ${s.waiting > 1 ? 'them' : 'it'} when their Mac is back.`; if (s.coming) det.appendChild(el('p', 'd')).textContent = `${plural(s.coming, 'file')} on the way to this Mac.`;
  if (all) { det.appendChild(el('h3')).textContent = 'Parts'; const u = det.appendChild(el('ul', 'facts parts')); s.parts.forEach((p) => { const li = u.appendChild(el('li', p.state === 'done' ? 'done' : '', friendIcon(`<circle cx="10" cy="10" r="7"/>${p.state === 'done' ? '<path d="M6.6 10.3l2.4 2.4 4.6-5"/>' : ''}`) + '<span><b></b><span class="d"></span></span>')); li.querySelector('b').textContent = p.text; li.querySelector('.d').textContent = p.team === 'free' ? 'Nobody yet' : p.who ? `${p.who}, ${p.mine ? 'your team' : `${who}’s team`}` : p.mine ? 'Your team' : `${who}’s team`; }); }
  friendPerm(det, s); goalSide(o, det); const team = det.appendChild(arenaWho(o)); team.firstChild.textContent = 'Your agents on this'; team.lastChild.remove();
  if (!guest && o.docs.length) { det.appendChild(el('h3')).textContent = `Documents ${who} can open`; const box = det.appendChild(el('div', 'pals')); o.docs.forEach((d) => { friendSwitch(box, d.name, '', s.docs.includes(d.name), (on) => friendDo('docs', { id: s.id, docs: on ? [...s.docs, d.name] : s.docs.filter((x) => x !== d.name) })).input.dataset.k = 'give:' + d.name; }); }
  friendFacts(det, 'You both see', EYE, ['The goal and its parts', 'The output chat and what’s in it']); friendFacts(det, 'Only you see', LOCK, ['Your other work, files and chats', 'Which models and accounts your agents use']);
  friendBtn(det, guest ? 'Leave' : 'Stop working together', () => { if (confirm(`${guest ? 'Leave this objective?' : `Stop working with ${who}?`} The link between your Macs ends right away. You each keep what’s already in the output chat.`)) return friendDo('stop', { id: s.id }); }, 'bad', 'friend-stop:' + o.id);
}
function friendEnded(stage, o) { const s = o.share, c = stage.appendChild(el('div', 'pal', '<div class="grow"><p></p></div>')); c.querySelector('p').textContent = `${s.note || 'You stopped working together.'} What was in the output chat is still on your Mac.`; friendBtn(c, 'OK', () => friendDo('forget', { id: s.id })); }
// what arena.js asks: is there a page of ours to show for this job? true when it was drawn
function friendDraw(stage, det, at) {
  if (at.join) { friendJoin(stage, det, at.join); return true; }
  const s = at.o && at.o.share; if (!s) return false;
  if (s.state === 'words') { friendCheck(stage, det, at.o); return true; } if (s.state === 'invite' && friendAt === at.o.id) { friendLink(stage, det, at.o); return true; }
  if (s.state !== 'on') return false; friendTogether(stage, at.o); if (arenaSel) arenaSide(det, at.o); else friendDet(det, at.o); return true;
}

// ---- in the output chat (kern.js) ----
const friendTo = $('friend-to');
const FRIEND_HINT = { both: 'Tell every agent something', mine: 'Tell only your agents', friend: 'No agent reads this' };
function friendBar() {                                // who reads what you write: only in a chat that is shared now
  permDraw(); const s = friendHere(), was = friendTo.hidden, h = $('friend-held'), n = s ? s.held.length : 0; h.hidden = !n; if (n) { h.firstChild.textContent = n > 1 ? `${n} things here were not sent to ${friendName(s)}.` : `${s.held[0].who ? s.held[0].who + '’s answer' : 'Your message'} was not sent to ${friendName(s)}.`; h.lastChild.onclick = () => friendGo(s.oid); }
   friendTo.hidden = !s; if (s) { friendTo.options[2].textContent = `Only ${friendName(s)}`; if (was || friendTo.dataset.of !== s.id) { friendTo.value = 'both'; friendTo.dataset.of = s.id; } friendTo.title = s.here ? '' : `${friendName(s)} gets it when their Mac is back.`; input.placeholder = FRIEND_HINT[friendTo.value]; } else if (!was) goalLive(goalBusy);
}
friendTo.onchange = () => { friendBar(); input.focus(); };
const friendSaid = (to, who) => ({ both: 'To both teams', mine: 'To your team', friend: `Only to ${who}` }[to] || '');
function friendMsg(ev) {
  if (ev.mine) { const m = userMsg(ev.text, null, ev.files), s = friendHere(); m.prepend(Object.assign(el('div', 'said'), { textContent: friendSaid('friend', s ? friendName(s) : 'your friend') })); stick(true); return; }
  closeMsg(); const c = add(el('article', ev.person ? 'pal-said' : 'result pal-made', '<header><b></b> <span class="d"></span></header><div class="md"></div><div class="pal-files"></div>')), h = c.firstChild; c.dataset.post = ev.k;
  h.prepend(friendAvatar(ev.from, true)); h.querySelector('b').textContent = ev.who; h.querySelector('.d').textContent = [ev.person ? ev.to === 'friend' ? 'Only to you' : '' : `${ev.from}’s team`, ev.part, ev.when ? ago(ev.when) : ''].filter(Boolean).join('  ·  ');
  const body = c.children[1]; if (ev.person) body.textContent = ev.text || ''; else body.innerHTML = md(ev.text || ''); body.hidden = !ev.text;
  if ((ev.text || '').length > 900 && !ev.person) { body.classList.add('cut'); const m = el('button', 'flink', 'Show all'); m.type = 'button'; m.setAttribute('aria-expanded', 'false'); m.onclick = () => { const cut = body.classList.toggle('cut'); m.textContent = cut ? 'Show all' : 'Show less'; m.setAttribute('aria-expanded', String(!cut)); }; body.after(m); }
  friendFiles(ev, c); stick();
}
function friendFiles(ev, c) {
  c = c || [...log.querySelectorAll('[data-post]')].find((x) => x.dataset.post === ev.k); if (!c) return; const box = c.querySelector('.pal-files'); box.replaceChildren(); const mark = box.appendChild(el('i')); mark.hidden = true;
  (ev.files || []).slice().reverse().forEach((f) => fileCard(mark, f)); (ev.coming || []).forEach((n) => { box.appendChild(el('p', 'd')).textContent = `${n} is on its way`; });
}
friendLoad(); if (native) native.postMessage({ action: 'joinReady' });
