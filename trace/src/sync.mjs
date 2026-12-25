import fs from 'node:fs';
import { pathToFileURL } from 'node:url';
import { isMainThread, parentPort } from 'node:worker_threads';
import { openDb, saveSession, ensureAccount, transaction, setMeta, getMeta } from './db.mjs';
import { TOOLS, historyFiles, importExport } from './adapters.mjs';
import { readSignedIn } from './accounts.mjs';

const BIG = 20e6;
/** A database keeps its newest changes in a second file beside it until they are folded in, so both count. */
function look(file) {
  const st = fs.statSync(file), one = { mtimeMs: st.mtimeMs, size: st.size };
  if (file.endsWith('.db')) try { const w = fs.statSync(`${file}-wal`); one.mtimeMs = Math.max(one.mtimeMs, w.mtimeMs); one.size += w.size; } catch { /* nothing waiting */ }
  return one;
}
const context = (db, account, since = 0) => {
  const pending = [];
  return { account, since, addAccount: (a) => pending.push(a), flush: () => pending.splice(0).forEach((a) => ensureAccount(db, a)) };
};
const store = (db, sessions, ctx) => transaction(db, () => { ctx.flush(); return sessions.reduce((n, s) => n + saveSession(db, s), 0); });

export async function sync(db, report = () => {}) {
  const places = db.prepare('SELECT * FROM places').all();
  const seen = db.prepare('SELECT * FROM seen WHERE path=?');
  const mark = db.prepare('INSERT INTO seen VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET mtime=excluded.mtime, size=excluded.size, at=excluded.at, error=excluded.error');
  let added = 0, changed = 0;
  // KARG's chats used to be stored without the AI that answered. They are read once more after the update.
  if (getMeta(db, 'karg-reader') !== '2') { db.prepare("DELETE FROM seen WHERE path LIKE '%/chat.json'").run(); setMeta(db, 'karg-reader', 2); }
  // Antigravity chats that could not be opened before are tried again.
  if (getMeta(db, 'antigravity-reader') !== '1') { db.prepare("DELETE FROM seen WHERE error IS NOT NULL AND path LIKE '%/.gemini/%'").run(); setMeta(db, 'antigravity-reader', 1); }
  for (const source of Object.keys(TOOLS)) {
    const todo = [];
    for (const f of historyFiles(source, places.filter((p) => p.source === source))) {
      let st;
      try { st = look(f.file); } catch { continue; }
      const old = seen.get(f.file);
      if (old && old.mtime === st.mtimeMs && old.size === st.size) continue;
      // A very large chat that is still being written is read again at most once a minute.
      if (old && st.size > BIG && Date.now() - old.at < 60000) continue;
      // One database can hold every chat, so only what changed since the last good read is read again.
      todo.push({ ...f, st, since: old && !old.error ? old.at - 600000 : 0 });
    }
    for (const [i, f] of todo.entries()) {
      report({ source, done: i, total: todo.length });
      const ctx = context(db, f.account, f.since);
      let error = null, retry = false;
      try { added += store(db, await TOOLS[source].read(f.file, ctx), ctx); changed++; }
      catch (e) { error = String(e.message || e).slice(0, 300); retry = !!e.retry; }
      mark.run(f.file, retry ? 0 : f.st.mtimeMs, f.st.size, Date.now(), error);
    }
  }
  const signedIn = readSignedIn(db);
  if (changed) linkSimilar(db);
  if (changed || signedIn) bump(db);
  setMeta(db, 'synced', Date.now());
  report({ idle: true, added });
  return { added, changed };
}

export const bump = (db) => setMeta(db, 'version', Number(getMeta(db, 'version', 0)) + 1);

export function importFile(db, file, name) {
  const ctx = context(db);
  const sessions = importExport(file, name, ctx);
  const added = store(db, sessions, ctx);
  linkSimilar(db); bump(db);
  return { sessions: sessions.length, added };
}

const STOP = new Set(`about above after again against also another because been before being below between both cannot could does doing done down each even every from further have having here into itself just like make makes made more most much need only other over please same should some such than that their them then there these they thing things this those through under until very want wants were what when where which while will with without would your youre dont lets okay sure thanks work working using used user file files code image http https html json users`.split(' '));

/** Joins chats that talk about the same things, by comparing the words that set each chat apart. */
export function linkSimilar(db) {
  const docs = db.prepare("SELECT id, title, parent FROM sessions WHERE kind='main'").all();
  const text = db.prepare('SELECT substr(prompt,1,3000) p FROM turns WHERE session=? ORDER BY n LIMIT 60');
  const df = new Map();
  for (const d of docs) {
    d.tf = new Map();
    const words = `${d.title} ${d.title} ${text.all(d.id).map((r) => r.p).join(' ')}`.toLowerCase().match(/\p{L}[\p{L}\d]{3,23}/gu) || [];
    for (const w of words) if (!STOP.has(w)) d.tf.set(w, (d.tf.get(w) || 0) + 1);
    for (const w of d.tf.keys()) df.set(w, (df.get(w) || 0) + 1);
  }
  const index = new Map();
  docs.forEach((d, i) => {
    const top = [...d.tf].filter(([w]) => df.get(w) > 1).map(([w, n]) => [w, (1 + Math.log(n)) * Math.log(1 + docs.length / df.get(w))]).sort((a, b) => b[1] - a[1]).slice(0, 40);
    const len = Math.hypot(...top.map((t) => t[1])) || 1;
    d.vec = new Map(top.map(([w, v]) => [w, v / len]));
    for (const w of d.vec.keys()) index.has(w) ? index.get(w).push(i) : index.set(w, [i]);
  });
  const rows = new Map();
  docs.forEach((d, i) => {
    const score = new Map();
    for (const [w, v] of d.vec) for (const j of index.get(w)) if (j !== i) {
      const s = score.get(j) || [0, []];
      const part = v * docs[j].vec.get(w); s[0] += part; s[1].push([w, part]); score.set(j, s);
    }
    for (const [j, [w, words]] of [...score].sort((a, b) => b[1][0] - a[1][0]).slice(0, 3)) {
      if (w < 0.16) break;
      const [a, b] = [d.id, docs[j].id].sort();
      rows.set(`${a}\n${b}`, [a, b, w, words.sort((x, y) => y[1] - x[1]).slice(0, 4).map((x) => x[0]).join(', ')]);
    }
  });
  transaction(db, () => {
    db.exec('DELETE FROM links');
    const add = db.prepare('INSERT INTO links VALUES(?,?,?,?)');
    for (const r of rows.values()) add.run(...r);
  });
}

if (!isMainThread && parentPort) {
  const db = openDb();
  let chain = Promise.resolve();
  parentPort.on('message', (m) => {
    chain = chain.then(async () => {
      try {
        const result = m.type === 'import' ? importFile(db, m.file, m.name) : await sync(db, (progress) => parentPort.postMessage({ progress }));
        parentPort.postMessage({ id: m.id, result });
      } catch (e) { parentPort.postMessage({ id: m.id, error: String(e.message || e) }); }
    });
  });
} else if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const db = openDb();
  const r = await sync(db, (p) => p.source && process.stderr.write(`\r${p.source} ${p.done + 1}/${p.total}      `));
  process.stderr.write('\n');
  console.log(r, db.prepare('SELECT a.label, s.source, s.kind, count(DISTINCT s.id) chats, count(t.id) prompts FROM sessions s JOIN turns t ON t.session=s.id LEFT JOIN accounts a ON a.id=s.account GROUP BY 1,2,3').all());
}
