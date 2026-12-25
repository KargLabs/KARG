// The picture of an objective: the lead agent on top, lines down to the others, and under each one what it does now. It only draws what
// arena.py and goal.py report: who works, who waits for an OK, what is done. A click opens the work.
const picShort = (a) => a.ai && a.ai !== a.name ? a.ai.startsWith(a.name + ', ') ? a.ai.slice(a.name.length + 2) : a.ai : '';
const PIC_RANK = ['waiting', 'working', 'loading', 'failed', 'next', 'stopped', 'done', 'idle'], PIC_MOST = 7;

// one entry per agent: {id, name, ai, state, text (its work), more (how many other things), chat | output}
function picNodes(o) {
  const g = o.goal, L = g && g.live, by = new Map(), put = (a) => { const k = a.id || a.name; if (!by.has(k)) by.set(k, { id: a.id, name: a.name, ai: picShort(a), work: [] }); return by.get(k); };
  o.ais.forEach(put);
  o.items.forEach((x) => x.agents.forEach((a) => { const n = put(a); if (['working', 'loading'].includes(a.state) || !o.ais.some((y) => y.id === a.id)) n.ai = picShort(a) || n.ai; n.work.push({ state: a.state, text: x.title, chat: x.chat }); }));
  if (g) {
    const names = [...by.values()], lead = names[0], of = (who) => names.find((n) => n.name === who) || lead;
    if (lead) {
      names.forEach((n) => {
        const mine = g.parts.filter((p) => of(p.who) === n), open = mine.find((p) => p.state === 'open'), last = mine.filter((p) => p.state === 'done').pop(), ask = g.asks.find((a) => of(a.who) === n), on = L && (L.id ? L.id === n.id : n === lead);
        const doing = on && { plan: 'Plans the work', check: 'Tests everything', join: 'Puts the parts together', final: 'Writes the final result' }[L.kind], add = (state, text) => n.work.unshift({ state, text, output: true });
        if (on) { n.ai = L.ai && L.ai !== n.name ? L.ai.startsWith(n.name + ', ') ? L.ai.slice(n.name.length + 2) : L.ai : ''; add('working', doing || g.next || 'Works on the next part'); }
        else if (ask) add('waiting', ask.preview || 'Needs your OK');
        else if (g.state === 'done') { if (last || n === lead) add('done', n === lead ? 'Final result' : last.text); }
        else if (g.state !== 'working' && (open || n === lead)) add('stopped', open ? open.text : 'Leads the team');
        else if (open) add('next', open.text); else if (last) add(last.did === null ? 'failed' : 'done', last.text); else if (n === lead) add('next', 'Leads the team');
        n.goal = n.work[0] && n.work[0].output;
      });
    }
  }
  return [...by.values()].map((n) => {
    const w = [...n.work].sort((a, b) => PIC_RANK.indexOf(a.state) - PIC_RANK.indexOf(b.state) || !!b.output - !!a.output)[0];
    return { ...n, state: w ? w.state : 'idle', text: w ? w.text : 'Nothing to do yet', more: Math.max(0, n.work.length - 1), chat: w && w.chat, output: w && w.output };
  });
}
const picWord = (s) => s === 'idle' ? 'Ready' : WORDS[s];

function arenaPicture(o) {
  const all = picNodes(o), box = el('div', 'pic'); if (!all.length) { box.hidden = true; return box; }
  const [lead, ...rest] = all, kids = rest.slice(0, PIC_MOST), n = kids.length;
  box.classList.toggle('on', !!(o.goal && o.goal.live) || all.some((a) => ['working', 'loading'].includes(a.state))); box.setAttribute('role', 'group'); box.setAttribute('aria-label', `Who does what for ${o.name}`);
  const node = (a, top) => {
    const b = el('button', `pic-node s-${a.state}${top ? ' lead' : ''}`, `<span class="helm"><i></i></span><b></b><span class="ai"></span><span class="job"><svg viewBox="0 0 16 16" aria-hidden="true">${MARKS[a.state] || '<circle cx="8" cy="8" r="2.4"/>'}</svg><span class="st"></span><span class="what"></span></span>`); b.type = 'button';
    b.dataset.k = `pic:${o.id}:${a.id || a.name}`; b.querySelector('b').textContent = a.name; const ai = b.querySelector('.ai'); ai.textContent = a.ai; ai.hidden = !a.ai;
    b.querySelector('.st').textContent = picWord(a.state); b.querySelector('.what').textContent = a.text + (a.more ? `, and ${a.more} more` : '');
    b.title = a.text; b.disabled = !a.chat && !a.output; b.onclick = () => a.output ? [...page.querySelectorAll('[data-k]')].find((x) => x.dataset.k === 'output:' + o.id).click() : openChat(a.chat); return b;
  };
  if (n) box.appendChild(el('p', 'pic-label')).textContent = 'Lead agent';
  box.appendChild(node(lead, true)); if (!n) return box;
  const drop = (i) => n < 3 ? 0 : Math.round(34 * (1 - Math.abs(2 * (i + .5) / n - 1)));      // the outer ones hang higher than the middle
  const row = el('div', 'pic-row'); row.style.setProperty('--n', n);
  const lines = el('div', 'pic-lines', `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${kids.map((k, i) => `<path class="s-${k.state}" vector-effect="non-scaling-stroke" d="M50 0L${((i + .5) / n * 100).toFixed(2)} ${(100 * (56 + drop(i)) / 90).toFixed(1)}"/>`).join('')}</svg>`);
  kids.forEach((k, i) => { const b = node(k); b.style.setProperty('--drop', drop(i) + 'px'); row.appendChild(b); });
  box.append(lines, row); if (rest.length > n) box.appendChild(el('p', 'pic-label')).textContent = `and ${rest.length - n} more below`;
  return box;
}
