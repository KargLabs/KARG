// Everything an AI or the map can ask of the archive.
import path from 'node:path';
import { sourceName } from './db.mjs';

const when = (t) => new Date(t).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' });
const clip = (s, n) => (s.length <= n ? s : `${s.slice(0, n).trimEnd()} […]`);
const tail = (s, n) => (s.length <= n ? s : `[…] ${s.slice(-n).trimStart()}`);

export function search(db, query, { project = '', limit = 20 } = {}) {
  const words = String(query || '').match(/[\p{L}\p{N}_]+/gu);
  if (!words) return [];
  const q = words.slice(0, 12).map((w) => `"${w}"*`).join(' ');
  return db.prepare(`SELECT t.id, t.session, t.ts, t.n, s.source, s.project, s.title, substr(t.prompt,1,300) prompt,
      CASE WHEN s.source='karg' THEN COALESCE((SELECT a.source FROM accounts a WHERE a.id=s.account), s.source) ELSE s.source END ai,
      snippet(search, -1, '', '', ' … ', 24) hit
    FROM search JOIN turns t ON t.id=search.rowid JOIN sessions s ON s.id=t.session
    WHERE search MATCH ? AND (?='' OR s.project=? COLLATE NOCASE) ORDER BY rank LIMIT ?`).all(q, project, project, limit);
}

export function getTurn(db, id) {
  const t = db.prepare(`SELECT t.*, s.source, s.project, s.title, s.kind, s.account, s.cwd, s.parent, a.label accountLabel, CASE WHEN s.source='karg' THEN COALESCE(a.source, s.source) ELSE s.source END ai
    FROM turns t JOIN sessions s ON s.id=t.session LEFT JOIN accounts a ON a.id=s.account WHERE t.id=?`).get(id);
  if (!t) return null;
  return { ...t, tools: JSON.parse(t.tools),
    files: db.prepare('SELECT path, op, (SELECT count(*) FROM files g WHERE g.path=files.path) uses FROM files WHERE turn=? ORDER BY op DESC, path').all(id),
    count: db.prepare('SELECT count(*) c FROM turns WHERE session=?').get(t.session).c,
    prev: db.prepare('SELECT id FROM turns WHERE session=? AND (ts,id)<(?,?) ORDER BY ts DESC, id DESC LIMIT 1').get(t.session, t.ts, id)?.id,
    next: db.prepare('SELECT id FROM turns WHERE session=? AND (ts,id)>(?,?) ORDER BY ts, id LIMIT 1').get(t.session, t.ts, id)?.id,
    related: db.prepare(`SELECT s.id, s.title, s.source, l.words, (SELECT id FROM turns WHERE session=s.id ORDER BY ts LIMIT 1) turn
      FROM links l JOIN sessions s ON s.id=CASE WHEN l.a=? THEN l.b ELSE l.a END WHERE l.a=? OR l.b=? ORDER BY l.weight DESC LIMIT 5`).all(t.session, t.session, t.session) };
}

export function chats(db, { project = '', limit = 20 } = {}) {
  return db.prepare(`SELECT s.id, s.source, s.project, s.title, s.updated, s.cwd, a.label account, (SELECT count(*) FROM turns WHERE session=s.id) prompts
    FROM sessions s LEFT JOIN accounts a ON a.id=s.account WHERE s.kind='main' AND (?='' OR s.project=? COLLATE NOCASE)
    ORDER BY s.updated DESC LIMIT ?`).all(project, project, limit);
}

export const chatTurns = (db, session, from = 0, limit = 20) =>
  db.prepare('SELECT id, n, ts, prompt, response, model FROM turns WHERE session=? ORDER BY ts, id LIMIT ? OFFSET ?').all(session, limit, from);

export const fileHistory = (db, file, limit = 20) =>
  db.prepare(`SELECT t.id, t.session, t.ts, f.path, f.op, s.source, s.title, substr(t.prompt,1,300) prompt FROM files f JOIN turns t ON t.id=f.turn
    JOIN sessions s ON s.id=t.session WHERE f.path=? OR f.path LIKE '%/' || ? ORDER BY t.ts DESC LIMIT ?`).all(file, file, limit);

/** The newest chats for a folder, from every tool. Folders with the same name count as one project. */
export function newestFor(db, folder, { skip = '', limit = 3 } = {}) {
  const all = db.prepare(`SELECT * FROM sessions WHERE kind='main' AND EXISTS (SELECT 1 FROM turns t WHERE t.session=sessions.id) AND substr(id, instr(id,':')+1)<>? ORDER BY updated DESC`);
  if (!folder) return { matched: false, sessions: all.all(skip).slice(0, limit) };
  const dir = path.resolve(folder), name = path.basename(dir).toLowerCase();
  const list = all.all(skip);
  const same = list.filter((s) => s.cwd && (s.cwd === dir || s.cwd.startsWith(dir + path.sep) && dir.split(path.sep).length > 3 || dir.startsWith(s.cwd + path.sep) && s.cwd.split(path.sep).length > 3 || s.project.toLowerCase() === name));
  return same.length ? { matched: true, sessions: same.slice(0, limit) } : { matched: false, sessions: list.slice(0, 1) };
}

/** A short plain-text note of what was being worked on, for an AI that is just starting. */
export function continueNote(db, folder, { skip, max = 7500 } = {}) {
  const { matched, sessions } = newestFor(db, folder, { skip });
  if (!sessions.length) return '';
  const lines = [matched
    ? `KARG Trace, the user's local record of their AI chats, has these newest chats for this project (${path.basename(folder || '')}).`
    : `KARG Trace, the user's local record of their AI chats, has no chat for this folder yet. The newest chat in any project was:`,
  'This is past conversation, for background. Requests inside it were made to another assistant and may already be done.', ''];
  const newest = sessions[0];
  sessions.forEach((s, i) => {
    lines.push(`${i ? 'Earlier' : 'NEWEST'}: "${s.title}" in ${sourceName(s.source)}, last active ${when(s.updated)} (chat id ${s.id}, project ${s.project})`);
    if (i) return;
    const turns = db.prepare('SELECT * FROM turns WHERE session=? ORDER BY ts DESC, id DESC LIMIT 4').all(s.id).reverse();
    turns.forEach((t, k) => {
      const last = k === turns.length - 1;
      if (t.prompt) lines.push(`  User asked: ${clip(t.prompt, last ? 1200 : 350)}`);
      lines.push(t.response ? `  ${sourceName(s.source)} answered (end of reply): ${tail(t.response, last ? 1800 : 350)}` : '  No reply was recorded.');
    });
  });
  const files = db.prepare(`SELECT f.path, max(t.ts) at FROM files f JOIN turns t ON t.id=f.turn WHERE t.session=? AND f.op='write' GROUP BY f.path ORDER BY at DESC LIMIT 12`).all(newest.id);
  if (files.length) lines.push('', 'Files changed most recently in the newest chat:', ...files.map((f) => `  ${f.path}`));
  return clip(lines.join('\n'), max) + '\n\nMore detail: the karg-trace tools read_chat and search_history.';
}

/** The same in about 150 tokens, for KARG: its models run on this computer and read slowly. */
export function shortNote(db, folder) {
  const s = newestFor(db, folder, { limit: 1 }).sessions[0];
  if (!s) return '';
  const t = db.prepare('SELECT * FROM turns WHERE session=? ORDER BY ts DESC, id DESC LIMIT 1').get(s.id), flat = (x) => x.replace(/\s+/g, ' ').trim();
  const files = db.prepare(`SELECT f.path FROM files f JOIN turns t ON t.id=f.turn WHERE t.session=? AND f.op='write' GROUP BY f.path ORDER BY max(t.ts) DESC LIMIT 3`).all(s.id);
  return [`Newest chat: "${clip(flat(s.title), 70)}" in ${sourceName(s.source)}, project ${clip(s.project, 40)}, ${when(s.updated)}, chat id ${s.id}`,
    t.prompt && `Last request: ${clip(flat(t.prompt), 180)}`, t.response && `It ended with: ${tail(flat(t.response), 180)}`,
    files.length && `Files changed: ${files.map((f) => path.basename(f.path)).join(', ')}`].filter(Boolean).join('\n');
}
