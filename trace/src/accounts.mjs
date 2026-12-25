// The AIs the person is signed in to through KARG. KARG writes their names and whether each is ready into one small file.
// It holds no name, address, password or sign-in token, and KARG Trace never opens the tools' own sign-in files.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { ensureAccount, getMeta, setMeta } from './db.mjs';
import { SIGNED_IN } from './adapters.mjs';

const FILE = () => path.join(os.homedir(), 'Library/Application Support/KARG/ai-accounts.json');

/** Notes who is signed in now. True when that changed. */
export function readSignedIn(db) {
  let ready;
  try { ready = JSON.parse(fs.readFileSync(FILE(), 'utf8')).ready; } catch { return false; }
  if (!Array.isArray(ready)) return false;
  const now = ready.filter((id) => SIGNED_IN[id]).sort().join(' ');
  if (now === getMeta(db, 'signed-in')) return false;
  for (const id of now.split(' ').filter(Boolean)) {
    const [source, label] = SIGNED_IN[id];
    // One that already has an account here, with chats in it, needs no second line.
    if (!db.prepare('SELECT 1 FROM accounts WHERE source=? LIMIT 1').get(source)) ensureAccount(db, { id: `${source}:local`, source, label, detail: 'Signed in through KARG' });
  }
  setMeta(db, 'signed-in', now);
  return true;
}

/** The accounts the map lists: every one with prompts, and the ones that are signed in but have no chat yet. */
export function shownAccounts(db) {
  const all = db.prepare('SELECT a.*, (SELECT count(*) FROM turns t JOIN sessions s ON s.id=t.session WHERE s.account=a.id) prompts FROM accounts a ORDER BY source, prompts DESC').all();
  const used = new Set(all.filter((a) => a.prompts).map((a) => a.source)), ready = new Set(getMeta(db, 'signed-in').split(' ').map((id) => SIGNED_IN[id]?.[0]));
  return all.filter((a) => a.prompts || (ready.has(a.source) && !used.has(a.source) && used.add(a.source)));
}
