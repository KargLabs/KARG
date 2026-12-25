import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const HOME = process.env.KARG_TRACE_HOME || path.join(os.homedir(), '.karg-trace');

const SCHEMA = `
CREATE TABLE IF NOT EXISTS accounts(
  id TEXT PRIMARY KEY, source TEXT NOT NULL, label TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS places(
  path TEXT NOT NULL, source TEXT NOT NULL, account TEXT, PRIMARY KEY(path, source));
CREATE TABLE IF NOT EXISTS seen(
  path TEXT PRIMARY KEY, mtime REAL NOT NULL, size INTEGER NOT NULL, at INTEGER NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, source TEXT NOT NULL, account TEXT NOT NULL, project TEXT NOT NULL,
  cwd TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'main',
  parent TEXT, started INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS turns(
  id INTEGER PRIMARY KEY, uid TEXT NOT NULL UNIQUE, session TEXT NOT NULL, n INTEGER NOT NULL,
  ts INTEGER NOT NULL, prompt TEXT NOT NULL, response TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
  tools TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS turns_session ON turns(session, n);
CREATE TABLE IF NOT EXISTS files(
  turn INTEGER NOT NULL, path TEXT NOT NULL, op TEXT NOT NULL, PRIMARY KEY(turn, path)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS files_path ON files(path);
CREATE TABLE IF NOT EXISTS links(
  a TEXT NOT NULL, b TEXT NOT NULL, weight REAL NOT NULL, words TEXT NOT NULL, PRIMARY KEY(a, b)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS copies(
  native TEXT PRIMARY KEY, chat TEXT NOT NULL, until INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(prompt, response, content='turns', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
  INSERT INTO search(rowid, prompt, response) VALUES (new.id, new.prompt, new.response); END;
CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
  INSERT INTO search(search, rowid, prompt, response) VALUES ('delete', old.id, old.prompt, old.response); END;
CREATE TRIGGER IF NOT EXISTS turns_au AFTER UPDATE OF prompt, response ON turns BEGIN
  INSERT INTO search(search, rowid, prompt, response) VALUES ('delete', old.id, old.prompt, old.response);
  INSERT INTO search(rowid, prompt, response) VALUES (new.id, new.prompt, new.response); END;
`;

export function openDb(home = HOME) {
  fs.mkdirSync(home, { recursive: true, mode: 0o700 });
  const file = path.join(home, 'history.db');
  const db = new DatabaseSync(file);
  db.exec('PRAGMA journal_mode=WAL; PRAGMA busy_timeout=8000; PRAGMA synchronous=NORMAL;');
  db.exec(SCHEMA);
  for (const f of [file, `${file}-wal`, `${file}-shm`]) if (fs.existsSync(f)) fs.chmodSync(f, 0o600);
  return db;
}

export const getMeta = (db, k, fallback = '') => db.prepare('SELECT v FROM meta WHERE k=?').get(k)?.v ?? fallback;
export const setMeta = (db, k, v) =>
  db.prepare('INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v').run(k, String(v));

export function transaction(db, fn) {
  db.exec('BEGIN IMMEDIATE');
  try { const r = fn(); db.exec('COMMIT'); return r; } catch (e) { db.exec('ROLLBACK'); throw e; }
}

// Any AI can read this archive, so keys that were pasted into a chat are masked before they are stored.
const SECRETS = [
  /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/g,
  /\bsk-[A-Za-z0-9_-]{20,}/g, /\bgh[pousr]_[A-Za-z0-9]{30,}/g, /\bgithub_pat_[A-Za-z0-9_]{40,}/g,
  /\bxox[abeprs]-[A-Za-z0-9-]{10,}/g, /\bAKIA[0-9A-Z]{16}\b/g, /\bAIza[0-9A-Za-z_-]{35}/g,
  /\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}/g, /\bsb_secret_[A-Za-z0-9_-]{16,}/g,
  /\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}/g,
];
export const mask = (s) => SECRETS.reduce((t, re) => t.replace(re, '[secret hidden]'), String(s ?? ''));

const NAMES = { claude: 'Claude Code', 'claude-app': 'Claude app', codex: 'Codex', chatgpt: 'ChatGPT', antigravity: 'Antigravity',
  copilot: 'GitHub Copilot', grok: 'Grok Build', opencode: 'OpenCode', cursor: 'Cursor', karg: 'KARG' };
export const sourceName = (s) => NAMES[s] || s;

export function ensureAccount(db, { id, source, label, detail = '' }) {
  db.prepare('INSERT INTO accounts VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING').run(id, source, label || sourceName(source), detail);
}

/* ---------- the same chat, saved twice ---------- */
// KARG hands a chat to the company's own tool, and that tool saves it too. KARG's copy is the one that is kept, because it has the
// whole chat even when several AIs took part. What the person typed in the tool itself, outside KARG, stays.
const flat = (t) => mask(t).replace(/\s+/g, ' ').trim();
/** How KARG begins a message that it adds something to (cloud.py, longjob.py and team.py in KARG). */
const FROM_KARG = /^\((What happened in this chat before you joined\.|You are taking over this chat from |You are .{1,80}, an agent the person made in KARG\.)|^Go on with the same task from where it stopped\. Do not repeat what is done\./;
function copyOf(t, mine, until) {
  if (t.ts > until + 5000) return false;
  const p = flat(t.prompt);
  if (!p) return true;
  // An answer that KARG did not get to save stays where it is.
  if (FROM_KARG.test(p)) { const same = mine.filter((k) => k.prompt && p.includes(k.prompt)); return !t.response || !same.length || same.some((k) => k.response); }
  return mine.some((k) => (p === k.prompt || (k.prompt.length >= 20 && p.includes(k.prompt))) && (k.response || !t.response));
}
const mineIn = (db, chat) => db.prepare('SELECT prompt, response FROM turns WHERE session=?').all(chat).map((t) => ({ prompt: flat(t.prompt), response: t.response }));

/** After a KARG chat was saved: takes out what the companies' tools stored of it, and files the chat under the account they name. */
function dropCopies(db, chat, s) {
  const mine = mineIn(db, chat), from = Math.min(...s.turns.map((t) => t.ts)) - 60000;
  const link = db.prepare('INSERT INTO copies VALUES(?,?,?) ON CONFLICT(native) DO UPDATE SET chat=excluded.chat, until=excluded.until');
  for (const id of s.copies) link.run(id, chat, s.until);
  // A tool can lose a chat and start another one for the same work. That one is known by its folder, its time and its first words.
  const tools = new Set(s.copies.map((id) => id.split(':')[0]));
  if (s.cwd) for (const x of db.prepare("SELECT id, source FROM sessions WHERE cwd=? AND kind='main' AND started BETWEEN ? AND ? AND id NOT IN (SELECT native FROM copies)").all(s.cwd, from, s.until + 5000)) {
    const t = tools.has(x.source) && db.prepare('SELECT ts, prompt, response FROM turns WHERE session=? ORDER BY ts, id LIMIT 1').get(x.id), p = t && flat(t.prompt);
    if (p && mine.some((k) => k.prompt.length >= 12 && (p === k.prompt || (FROM_KARG.test(p) && p.includes(k.prompt))))) link.run(x.id, chat, s.until);
  }
  for (const { native } of db.prepare('SELECT native FROM copies WHERE chat=?').all(chat)) {
    const x = db.prepare('SELECT * FROM sessions WHERE id=?').get(native);
    db.prepare('UPDATE sessions SET parent=? WHERE parent=?').run(chat, native);
    if (!x) continue;
    if (!x.account.endsWith(':local')) nameAccount(db, chat, x.account);
    for (const t of db.prepare('SELECT id, ts, prompt, response FROM turns WHERE session=?').all(native)) if (copyOf(t, mine, s.until)) {
      db.prepare('DELETE FROM files WHERE turn=?').run(t.id); db.prepare('DELETE FROM turns WHERE id=?').run(t.id);
    }
    if (!db.prepare('SELECT 1 FROM turns WHERE session=? LIMIT 1').get(native)) db.prepare('DELETE FROM sessions WHERE id=?').run(native);
  }
}
/** The tool's own file can say which account a chat belongs to. KARG's copy then goes there too, if it is filed under the same tool. */
const nameAccount = (db, chat, account) => db.prepare("UPDATE sessions SET account=? WHERE id=? AND account LIKE '%:local' AND (SELECT source FROM accounts WHERE id=sessions.account)=(SELECT source FROM accounts WHERE id=?)").run(account, chat, account);

/**
 * Saves one normalized session. Nothing is ever deleted: if a tool later removes its own copy, this one stays.
 * A prompt that another session already owns (a forked or resumed chat, or a chat made in KARG) is not stored twice.
 */
export function saveSession(db, s) {
  let turns = s.turns.filter((t) => t.prompt || t.response || t.tools?.length || t.files?.length);
  const id = `${s.source}:${s.id}`, twin = db.prepare('SELECT chat, until FROM copies WHERE native=?'), known = twin.get(id);
  if (known) {
    const mine = mineIn(db, known.chat);
    if (!s.account.endsWith(':local')) nameAccount(db, known.chat, s.account);
    turns = turns.filter((t) => !copyOf(t, mine, known.until));
  }
  if (!turns.length) return 0;
  const parent = s.parent ? `${s.source}:${s.parent}` : null;
  const owner = db.prepare('SELECT id, session, prompt, response FROM turns WHERE uid=?');
  const insert = db.prepare('INSERT INTO turns(uid,session,n,ts,prompt,response,model,tools) VALUES(?,?,?,?,?,?,?,?)');
  const update = db.prepare('UPDATE turns SET n=?, ts=?, prompt=?, response=?, model=?, tools=? WHERE id=?');
  const addFile = db.prepare(`INSERT INTO files VALUES(?,?,?) ON CONFLICT(turn,path) DO UPDATE SET op=
    CASE WHEN excluded.op='write' THEN 'write' ELSE op END`);
  let added = 0, kept = 0, firstPrompt = '';
  turns.forEach((t, n) => {
    const uid = `${s.source}:${t.uid}`;
    const old = owner.get(uid);
    if (old && old.session !== id) return;
    kept++;
    const prompt = mask(t.prompt), response = mask(t.response);
    if (!firstPrompt) firstPrompt = prompt;
    const tools = mask(JSON.stringify((t.tools || []).slice(0, 300)));
    let turn = old?.id;
    if (!old) { turn = Number(insert.run(uid, id, n, t.ts, prompt, response, t.model || '', tools).lastInsertRowid); added++; }
    // An older backup of the same chat must not shorten what is already stored.
    else if (response.length + prompt.length >= old.response.length + old.prompt.length)
      update.run(n, t.ts, prompt, response, t.model || '', tools, turn);
    for (const f of t.files || []) if (f.path) addFile.run(turn, f.path.slice(0, 1000), f.op);
  });
  if (!kept) return 0;
  const title = mask(s.title || firstPrompt || 'Untitled').replace(/\s+/g, ' ').trim().slice(0, 140) || 'Untitled';
  const project = s.project || (s.cwd ? path.basename(s.cwd) : '') || 'No project';
  const times = turns.map((t) => t.ts);
  const started = times.reduce((a, b) => Math.min(a, b)), updated = times.reduce((a, b) => Math.max(a, b));
  db.prepare(`INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
    account=CASE WHEN account LIKE '%:local' THEN excluded.account ELSE account END, project=excluded.project, cwd=excluded.cwd, title=excluded.title, kind=excluded.kind,
    parent=COALESCE(excluded.parent, parent), started=MIN(started, excluded.started), updated=MAX(updated, excluded.updated)`)
    .run(id, s.source, s.account, project, s.cwd || '', title, s.kind || 'main', (parent && twin.get(parent)?.chat) || parent, started, updated);
  if (s.copies?.length) dropCopies(db, id, { ...s, turns });
  return added;
}
