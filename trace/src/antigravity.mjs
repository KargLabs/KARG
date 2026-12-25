// Antigravity's chats, read straight from its files. Each step of a chat is one protobuf record in a small database.
// The field numbers come from agy-reader's published notes on the format (github.com/mjacobs/agy-reader, MIT) and were checked on real chats.
// Only what the map shows is taken: what was asked, what was answered, and which steps were run. Anything unknown is passed over.
import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fields, newTurn, say, short } from './common.mjs';

const USER = 14, ANSWER = 15, WRITES = /write|edit|replace|create|delete|patch/i, READS = /read|view|open/i;
const one = (f, k) => f?.find(([n]) => n === k)?.[1];
const sub = (f, k) => { const v = one(f, k); return typeof v === 'object' ? fields(v) || [] : []; };
const text = (f, k) => { const v = one(f, k); return typeof v === 'object' ? Buffer.from(v).toString('utf8') : ''; };
const time = (f) => (Number(one(f, 1)) || 0) * 1000 + Math.floor((Number(one(f, 2)) || 0) / 1e6);
export const localPath = (u) => { try { return decodeURIComponent(String(u).replace(/^file:\/\//, '')); } catch { return String(u); } };

/** The name Antigravity shows for a chat, from the list it keeps beside its chats. */
function titleOf(file, id) {
  const list = path.join(path.dirname(file), '..', 'conversation_summaries.db');
  if (!fs.existsSync(list)) return '';
  let db;
  try { db = new DatabaseSync(list, { readOnly: true }); return db.prepare('SELECT title FROM conversation_summaries WHERE conversation_id=?').get(id)?.title || ''; } catch { return ''; } finally { db?.close(); }
}

export function antigravityChat(file, id, account) {
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    db.exec('PRAGMA busy_timeout=3000');
    const steps = db.prepare('SELECT idx, step_type, step_payload FROM steps ORDER BY idx').all();
    const blob = db.prepare('SELECT data FROM trajectory_metadata_blob LIMIT 1').get()?.data, about = (blob && fields(blob)) || [];
    const s = { source: 'antigravity', id: db.prepare('SELECT cascade_id id FROM trajectory_meta LIMIT 1').get()?.id || id, account, turns: [] };
    s.parent = text(about, 5) || undefined; s.kind = s.parent ? 'subagent' : 'main';
    s.cwd = localPath(text(about, 7) || text(sub(about, 1), 1)); s.title = titleOf(file, s.id);
    let turn = null, known = 0;
    for (const { idx, step_type: type, step_payload: data } of steps) {
      if (type !== USER && type !== ANSWER) continue;
      const f = data && fields(data), body = f && sub(f, type === USER ? 19 : 20);
      if (!body?.length) continue;
      known++;
      const ts = time(sub(sub(f, 5), 1));
      if (type === USER) {
        const asked = text(body, 2) || body.filter(([k, v]) => k === 3 && typeof v === 'object').map(([, v]) => text(fields(v), 1)).filter(Boolean).join('\n') || text(body, 1);
        s.turns.push(turn = newTurn(`${s.id}#${idx}`, ts, asked.trim() || (body.some(([k]) => k === 9 || k === 5) ? '[image]' : ''))); continue;
      }
      if (!turn) s.turns.push(turn = newTurn(`${s.id}#${idx}`, ts));
      say(turn, text(body, 1));
      for (const [k, v] of body) if (k === 7 && typeof v === 'object') {
        const call = fields(v) || [], name = text(call, 2);
        let i = {};
        try { i = JSON.parse(text(call, 3)) || {}; } catch { /* a call that was cut off */ }
        const at = i.TargetFile || i.AbsolutePath || i.Path || i.path || i.file_path;
        turn.tools.push([name, short(i.CommandLine || at || i.Description || i.query || i.Query || i.Url || i)]);
        if (typeof at === 'string' && path.isAbsolute(localPath(at)) && (WRITES.test(name) || READS.test(name))) turn.files.push({ path: localPath(at), op: WRITES.test(name) ? 'write' : 'read' });
      }
    }
    if (!known && steps.some((x) => x.step_type === USER || x.step_type === ANSWER)) throw new Error('This version of Antigravity saves its chats in a way KARG Trace does not know yet.');
    return s;
  } finally { db.close(); }
}
