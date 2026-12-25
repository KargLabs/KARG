// Which apps may read the history. Checked at every request, so switching an app off works at once.
import { getMeta, setMeta } from './db.mjs';

export const OFF = 'The user has not allowed this app to read their history. They can turn it on in KARG Trace, under Connections.';
/** The app a connection was made for. Connections made before this switch existed have no name. */
export const appId = (argv = process.argv) => { const i = argv.indexOf('--app'); return i < 0 ? '' : String(argv[i + 1] || 'unknown'); };
const state = (db, id) => getMeta(db, `share:${id}`);
/** A connection without a name was turned on by the user in an older version and keeps working until its app is switched off. */
export const isShared = (db, id) => !id || state(db, id) === '1';
/** Turned on in an older version, and not switched since. */
export const fromBefore = (db, id) => ['karg', 'claude', 'codex', 'antigravity'].includes(id) && state(db, id) === '';
export const setShared = (db, id, on) => setMeta(db, `share:${id}`, on ? '1' : '0');
export const markUsed = (db, id) => { if (id) setMeta(db, `used:${id}`, Date.now()); };
export const lastUsed = (db, id) => Number(getMeta(db, `used:${id}`, 0));
