// The ring of an objective: the lead agent in the middle, lines out to the others, and under each one what it does now. It only draws what
// arena.py and goal.py report: who works, who waits for an OK, what is done. A click shows that agent on the right (arena.js).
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
        else if (g.state === 'done') { if (last || n === lead) add('done', n === lead && !(g.guest && last) ? 'Final result' : last.text); }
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

const RING = [[[82, 47]], [[18, 47], [82, 47]], [[19, 19], [81, 19], [81, 67]], [[19, 19], [81, 19], [19, 67], [81, 67]]];      // where up to four stand, in % of the ring
const RING_MORE = [[11, 19], [89, 19], [11, 67], [89, 67], [31, 19], [69, 19], [31, 67]];                            // and five to seven, smaller
function arenaPicture(o) {
  const all = picNodes(o), [lead, ...rest] = all, kids = rest.slice(0, PIC_MOST), n = kids.length, spots = n > 4 ? RING_MORE : RING[n - 1] || [];
  const box = el('div', 'ring' + (n > 4 ? ' many' : '')); box.setAttribute('role', 'group'); box.setAttribute('aria-label', `Who does what for ${o.name}`);
  const line = (k, [x, y]) => `<path class="s-${k.state}" vector-effect="non-scaling-stroke" d="${y === 47 ? `M50 47L${x} 47` : y < 47 ? `M50 47C50 ${y + 4} ${x > 50 ? 62 : 38} ${y} ${x} ${y}` : `M50 47C${x > 50 ? 70 : 30} 47 ${x} 50 ${x} ${y}`}"/>`;
  box.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${[[49, 48], [44.5, 42.5], [40, 37]].map(([a, b]) => `<ellipse vector-effect="non-scaling-stroke" cx="50" cy="50" rx="${a}" ry="${b}"/>`).join('')}${kids.map((k, i) => line(k, spots[i])).join('')}</svg>`;
  if (!all.length) { box.appendChild(el('p', 'nobody')).textContent = 'Nobody is on this job yet. Choose who works on it, or add a chat or task.'; return box; }
  const node = (a, [x, y], top) => {
    const key = 'a:' + (a.id || a.name), b = el('button', `spot s-${a.state}${top ? ' lead' : ''}`, `<span class="helm"><i></i>${MARKS[a.state] ? `<svg viewBox="0 0 16 16" aria-hidden="true">${MARKS[a.state]}</svg>` : ''}</span><b></b><span class="st"></span><span class="what"></span>`); b.type = 'button';
    b.dataset.k = `pic:${o.id}:${key}`; b.style.left = x + '%'; b.style.top = y + '%'; b.setAttribute('aria-pressed', String(arenaSel === key)); b.querySelector('b').textContent = a.name;
    b.querySelector('.st').textContent = picWord(a.state); b.querySelector('.what').textContent = a.text + (a.more ? `, and ${a.more} more` : ''); b.title = a.text; b.onclick = () => arenaTo(o.id, arenaSel === key ? null : key); return b;
  };
  box.appendChild(node(lead, [50, 47], true)); kids.forEach((k, i) => box.appendChild(node(k, spots[i])));
  if (rest.length > n) box.appendChild(el('p', 'nobody')).textContent = `and ${rest.length - n} more`;
  return box;
}
