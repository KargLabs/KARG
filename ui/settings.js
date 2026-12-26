// Settings: what belongs to KARG as a whole. Each square uses the same questions and windows as the menus do.
function pageSettings(col) {
  col.classList.add('wide'); col.appendChild(el('h1')).textContent = 'Settings'; const box = col.appendChild(el('div', 'setcards'));
  const card = (title, text) => { const c = box.appendChild(el('section', 'setcard', '<h2></h2><p class="d"></p><div class="pick-more"></div>')); c.children[0].textContent = title; c.children[1].textContent = text; return c; };
  const btn = (c, text, go) => { const b = c.lastChild.appendChild(el('button', 'btn', text)); b.type = 'button'; b.onclick = go; return b; };
  if (native) {
    const c = card('Keep this Mac awake', ''); c.children[1].dataset.awakeText = ''; c.classList.add('tap');
    c.children[1].after(el('p', 'd', 'Agents stop when the Mac sleeps. Keep it plugged in, with the lid open and KARG running. The screen can still turn off. On battery this pauses at 20%.')); awakeSw(c); c.lastChild.previousSibling.remove(); drawAwake();
  }
  const plan = card('Your plan', 'Looking it up…'), line = card('If a model can’t go on', 'Looking it up…'), ais = card('Your AIs', 'Use the AIs you already pay for inside KARG, such as Claude Code.');
  btn(ais, 'Set up', () => cloudSetup());
  if (phoneS && phoneS.offered) { const on = phoneS.phones.length, c = card('Phones', on ? phoneS.phones.map((p) => p.name + (p.on ? ', connected now' : '')).join('. ') + '.' : 'See your agents, write to them and allow a step from anywhere.'); btn(c, on ? 'Your phones' : 'Connect a phone', () => phoneBtn.click()); }
  const own = ownThere(), bg = card('Background', own ? 'Your own picture is saved. It stays on this Mac.' : 'Use a picture of your own behind KARG. It stays on this Mac.');
  btn(bg, own ? 'Change picture' : 'Choose a picture', ownPick); if (own) btn(bg, 'Remove picture', ownRemove);
  const looks = card('Your brand', 'Your logo and colors, for the images and websites KARG makes.'); btn(looks, 'Open', openBrand);
  getj('/api/models').then((d) => {
    if (!d || !box.isConnected) return; const c = d.cloud, L = d.license;
    line.children[1].textContent = c ? `The next one takes over: ${rankWords(c)}.` : 'KARG on this Mac does the work.';
    if (c) { btn(line, 'Change the order', () => { if (busy) return toast('Wait for KARG to finish this reply first.'); askRanking(c); }); btn(ais, 'Choose models', () => askModels(c)); }
    if (!L || !L.on) { plan.remove(); return; }
    plan.children[1].remove(); const lines = el('div', 'planlines'); plan.firstChild.after(lines);
    if (planMenu(L, lines, () => {})) return;
    const free = L.plan === 'free'; lines.appendChild(el('p', 'd')).textContent = free ? 'KARG 35B, free.' : `Licensed${L.owner ? ' to ' + L.owner : ''}${L.key_hint ? ` (key ${L.key_hint})` : ''}.`;
    if (free) btn(plan, 'Unlock every model', () => { if (busy) return toast('Wait for KARG to finish this reply first.'); fromChat = fromChat || phase === 'ready'; phase = 'needs_model'; showUnlock(); });
    else btn(plan, 'Deactivate this Mac', () => { if (!busy && confirm('Deactivate KARG on this Mac? You can activate it again with your key.')) api('/api/license/deactivate'); });
  });
}
