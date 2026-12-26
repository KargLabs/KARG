"""Cloud agents: the person's own Claude Code, Codex (ChatGPT) and Antigravity, used from KARG's window.

KARG starts the company's own program, unchanged, the way that company documents for other programs. The person signs in inside
that program, in the company's own flow. KARG never sees, reads, keeps or passes on a password or a sign-in token.

  claude       claude -p, one run per message, stream-json. Its questions come back to KARG through --permission-prompt-tool
  chatgpt      codex app-server, one process while it is chosen, JSON lines
  antigravity  agy acp, one process while it is chosen, the Agent Client Protocol
  copilot, cursor, opencode, grok   the same protocol; what differs between them is in AGENTS

What stays on this Mac: chats made with KARG's own models and the history from KARG Trace. What goes out: this chat, and what
the agent reads in the chat's folder. Files are changed only after KARG kept a copy (Undo), and commands ask first.

The ranking (server.py) goes down the person's list when an agent says its limit is reached. An agent tells that by leaving
`limit` set, after every step it had open is closed and its program has ended, so nothing keeps running behind the next one."""
import itertools, json, os, queue, re, secrets, shlex, shutil, signal, subprocess, tempfile, threading, time, types
import handoff, longjob
from agent import Base

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
RANK = 'rank'
HOME = os.path.expanduser('~')
AGENTS = {
    'agent:claude': {'label': 'Claude Code', 'company': 'Anthropic', 'bin': 'claude', 'login': 'auth login', 'status': ['auth', 'status'],
                     'page': 'https://code.claude.com/docs/en/setup', 'paths': ['~/.local/bin/claude', '/opt/homebrew/bin/claude', '/usr/local/bin/claude']},
    'agent:chatgpt': {'label': 'ChatGPT (Codex)', 'company': 'OpenAI', 'bin': 'codex', 'login': 'login', 'status': ['login', 'status'],
                      'page': 'https://learn.chatgpt.com/docs/codex/cli', 'paths': ['~/.local/bin/codex', '/opt/homebrew/bin/codex', '/usr/local/bin/codex',
                                                                                    '/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex']},
    'agent:antigravity': {'label': 'Antigravity', 'company': 'Google', 'bin': 'agy', 'login': 'login', 'status': ['login', '--status'],
                          'page': 'https://antigravity.google/docs/cli', 'paths': ['~/.local/bin/agy', '/opt/homebrew/bin/agy', '/usr/local/bin/agy']},
    # the four below speak the Agent Client Protocol. 'drop': settings that would move the person from their plan to an API key, or skip KARG's questions.
    # 'script': the company's own installer for the Set up button, run as `curl -fsSL URL | bash -s -- ARGS` with env(aid), whose PATH keeps it from editing the shell's files
    'agent:copilot': {'label': 'GitHub Copilot', 'company': 'GitHub', 'bin': 'copilot', 'login': 'login', 'acp': ['--acp'], 'later': True, 'min': (1, 0, 105), 'plan': 'your own account', 'script': ('https://gh.io/copilot-install', []),
                      'drop': r'(COPILOT_GITHUB|GH|GITHUB)_TOKEN$|COPILOT_(PROVIDER|ALLOW_ALL|PLAN_THEN)', 'page': 'https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli',
                      'account': ('https://github.com/settings/copilot', 'You are signed in, but GitHub says this account cannot use Copilot. Turn on Copilot Free on GitHub\'s page, or sign in with another account.'),
                      'paths': ['~/.local/bin/copilot', '/opt/homebrew/bin/copilot', '/usr/local/bin/copilot']},
    'agent:cursor': {'label': 'Cursor', 'company': 'Cursor', 'bin': 'cursor-agent', 'login': 'login', 'status': ['status'], 'acp': ['acp'], 'later': True, 'auth': 'cursor_login', 'plan': 'your own account',
                     'about': 'For Cursor accounts from before it became Grok Build', 'script': ('https://cursor.com/install', []),
                     'drop': r'CURSOR_(API_KEY|AUTH_TOKEN)$', 'page': 'https://docs.grok.com/build/whats-new', 'paths': ['~/.local/bin/cursor-agent', '/opt/homebrew/bin/cursor-agent', '/usr/local/bin/cursor-agent']},
    'agent:opencode': {'label': 'OpenCode', 'company': 'OpenCode and the AI company chosen in it', 'bin': 'opencode', 'login': 'auth login', 'acp': ['acp'], 'later': True, 'plan': 'free models, or the account set up in OpenCode',
                       'script': ('https://opencode.ai/v2/install', ['--no-modify-path']), 'note': 'Commands ask you first. Some of the free models in OpenCode keep what you send to improve them.',
                       'drop': r'OPENCODE_(PERMISSION|CONFIG_CONTENT)$|.*_API_KEY$', 'page': 'https://opencode.ai/docs', 'paths': ['~/.opencode/bin/opencode', '~/.local/bin/opencode', '/opt/homebrew/bin/opencode', '/usr/local/bin/opencode']},
    'agent:grok': {'label': 'Grok Build', 'company': 'xAI', 'bin': 'grok', 'login': 'login', 'acp': ['agent', 'stdio'], 'later': True, 'auth': 'cached_token', 'plan': 'your own account', 'script': ('https://x.ai/cli/unified/install.sh', []),
                   'drop': r'XAI_API_KEY$|GROK_SANDBOX_AUTO', 'env': {'GROK_DISABLE_AUTOUPDATER': '1', **{f'GROK_{a}_{b}_ENABLED': '0' for a in ('CURSOR', 'CLAUDE') for b in ('MCPS', 'HOOKS')}},
                   'meta': {'yoloMode': False, 'autoMode': False}, 'ours': r'grok|composer|auto|default',
                   'note': 'Grok Build can run a command it judges safe without asking.', 'choose': 'Sign in with Grok Build', 'page': 'https://docs.grok.com/build/overview', 'paths': ['~/.grok/bin/grok', '~/.local/bin/grok', '/opt/homebrew/bin/grok', '/usr/local/bin/grok']},
}
# off until OpenAI agrees to KARG using ChatGPT plans (its app-server page rules out commercial apps). Tests with stand-in programs still cover it.
# To turn it back on: empty this
OFF = {'agent:chatgpt'}
if os.environ.get('KARG_AGENT_BINS'): OFF = set()
for _a in OFF: AGENTS.pop(_a, None)
# OpenCode's free models. Two kinds have a provider that keeps nothing and does not train on it (opencode.ai/docs/console/models, read 2026-12-24); matched by
# family, because versions come and go. When none is offered, the person is told
FREE = re.compile(r'opencode/(.+-free|big-pickle)(/|$)'); FREE_KEPT_PRIVATE = (re.compile(r'opencode/deepseek-.+-free(/|$)'), re.compile(r'opencode/hy\d.*-free(/|$)'))
# OpenCode allows everything unless told otherwise. These rules hold for the process KARG starts; the person's own settings stay as they are
OPENCODE_ASK = [('*', '*', 'ask'), ('read', '*', 'allow'), ('read', '*.env', 'ask'), ('read', '*.env.*', 'ask'), ('glob', '*', 'allow'), ('grep', '*', 'allow'), ('external_directory', '*', 'ask')]
PATH = [os.path.join(HOME, '.local/bin'), '/opt/homebrew/bin', '/usr/local/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin']
PRIVATE = [os.path.join(HOME, '.karg-trace'), os.path.join(HOME, 'Library/Application Support/KARG'), SUPPORT]      # KARG's chats and the history


def is_cloud(choice):
    """this choice may send the chat to a company: one cloud agent, or the ranking"""
    return choice == RANK or choice in AGENTS


def find(aid):
    """the program on this Mac, or None. KARG_AGENT_BINS (tests): a folder that holds the only programs to use"""
    a = AGENTS[aid]; only = os.environ.get('KARG_AGENT_BINS')
    for p in ([os.path.join(only, a['bin'])] if only else a['paths']):
        p = os.path.expanduser(p)
        if os.access(p, os.X_OK) and os.path.isfile(p) and _own(aid, p):
            return p
    p = None if only else shutil.which(a['bin'], path=os.pathsep.join(PATH))
    return p if p and _own(aid, p) else None


def _own(aid, p):
    """Grok Build's installer also answers to the name cursor-agent: that one is not Cursor"""
    return aid != 'agent:cursor' or 'agent-host' not in os.path.realpath(p)


def env(aid=None):
    """without KARG's own settings, or those of a Claude Code that KARG was started from"""
    e = {k: v for k, v in os.environ.items() if not k.startswith(('KERN_', 'KARG_', 'QENG_', 'CLAUDECODE', 'CLAUDE_CODE_', 'CLAUDE_AGENT_', 'PYTHON'))}
    e['MCP_TOOL_TIMEOUT'] = '86400000'                   # Claude Code waits as long as the person needs to press Allow
    e['PATH'] = os.pathsep.join(dict.fromkeys(PATH + e.get('PATH', '').split(os.pathsep)))
    a = AGENTS.get(aid) or {}
    if a.get('drop'): e = {k: v for k, v in e.items() if not re.match(a['drop'], k)}
    if aid == 'agent:opencode':
        if (version(aid) or (2,))[0] >= 2: c = {'permissions': [{'action': x, 'resource': y, 'effect': z} for x, y, z in OPENCODE_ASK]}
        else: c = {'permission': {'*': 'ask', 'read': {'*': 'allow', '*.env': 'ask', '*.env.*': 'ask'}, 'glob': 'allow', 'grep': 'allow', 'list': 'allow', 'external_directory': 'ask'}}
        e['OPENCODE_CONFIG_CONTENT'] = json.dumps(c)
    return {**e, **a.get('env', {})}


_versions = {}


def version(aid):
    """the program's version as numbers, or None when it does not say"""
    p = find(aid)
    if not p: return None
    key = (p, os.stat(p).st_mtime)                       # a new version is a new file
    if key not in _versions:
        e = {k: v for k, v in os.environ.items() if not k.startswith(('KERN_', 'KARG_', 'QENG_', 'PYTHON'))}; e['PATH'] = os.pathsep.join(PATH)
        try: m = re.search(r'(\d+)\.(\d+)\.(\d+)', subprocess.run([p, '--version'], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL, env=e).stdout)
        except (OSError, subprocess.SubprocessError): return None
        _versions[key] = tuple(map(int, m.groups())) if m else None
    return _versions[key]


def probe(aid):
    """for a program without a sign-in check: starts it and sees whether it opens an empty chat. No message is sent.
    'account': signed in, but the company does not let this account use it (GitHub answers so for an account without Copilot)"""
    a = AcpAgent(aid, lambda ev: None, None, None, types.SimpleNamespace(strict=False)); a.items = {}; a.calls = {}; a.asked = set()
    with tempfile.TemporaryDirectory(prefix='karg-check-') as d:
        a.workspace = d
        try:
            a.boot(wait=30)
            if a.info.get('auth') != 'cached_token': a.call('session/new', {'cwd': d, 'mcpServers': []}, wait=30)
            return 'ready'
        except Failed as e: return 'account' if e.kind == 'account' else 'signin' if e.kind == 'signin' or 'No models' in str(e) else 'ready'      # anything else shows up, in its own words, when it is used
        finally: a.end()


_seen = {}
_needs = set()                                       # said at a message that it needs a sign-in, though it opens an empty chat without one


def status(aid, fresh=False):
    """{'state': 'ready' | 'signin' | 'account' | 'missing' | 'old', 'plan': how it is paid}. Asks the program itself; kept for a minute, or an hour when asking means starting it"""
    t, s = _seen.get(aid, (0, None)); a = AGENTS[aid]
    if s and not fresh and time.time() - t < (3600 if s['state'] == 'ready' and 'status' not in a else 60):
        return s
    p = find(aid)
    if not p:
        s = {'state': 'missing', 'plan': ''}
    elif a.get('min') and (version(aid) or (0,)) < a['min']:
        s = {'state': 'old', 'plan': ''}                 # an earlier Copilot ran commands without asking (github/copilot-cli issue 4537)
    elif 'status' not in a:
        st = 'signin' if aid in _needs else probe(aid); s = {'state': st, 'plan': a.get('plan', 'your own plan') if st == 'ready' else ''}
    else:
        try:
            r = subprocess.run([p] + AGENTS[aid]['status'], capture_output=True, text=True, timeout=15, env=env(aid), stdin=subprocess.DEVNULL)
            out = r.stdout + r.stderr; plan = 'API key, paid per use' if re.search(r'api.?key', out, re.I) else a.get('plan', 'your own plan')
            if aid == 'agent:claude':
                m = re.search(r'"authMethod":\s*"([^"]+)"', out); plan = 'your own plan' if m and m[1] in ('claude.ai', 'oauth_token') else 'API key, paid per use'
            ok = r.returncode == 0 and not re.search(r'not (logged|signed) in|not authenticated', out, re.I)
            s = {'state': 'ready' if ok else 'signin', 'plan': plan if ok else ''}
        except (OSError, subprocess.SubprocessError):
            s = {'state': 'signin', 'plan': ''}
    _seen[aid] = (time.time(), s)
    return s


def statuses(fresh=False):
    out = {}; ts = [threading.Thread(target=lambda a=a: out.__setitem__(a, status(a, fresh))) for a in AGENTS]
    [t.start() for t in ts]; [t.join() for t in ts]
    tell_trace(out)
    return out


def tell_trace(st):
    """which AIs are signed in, for KARG Trace's list of accounts. Only KARG's own ids go in the file: no name, address or sign-in"""
    f = os.path.join(SUPPORT, 'ai-accounts.json'); new = json.dumps({'ready': sorted(a for a, s in st.items() if s['state'] == 'ready')})
    try:
        if os.path.exists(f) and open(f).read() == new: return
        os.makedirs(SUPPORT, exist_ok=True); fd, tmp = tempfile.mkstemp(prefix='accounts-', dir=SUPPORT)
        with os.fdopen(fd, 'w') as fh: fh.write(new)
        os.replace(tmp, f)
    except OSError: pass                                 # the list in Trace is an extra; the chat goes on without it


def sign_in(aid):
    """opens Terminal with the company's own sign-in command. It happens there, between the person and the company"""
    p = find(aid)
    if not p:
        raise ValueError(f'{AGENTS[aid]["label"]} is not on this Mac yet.')
    f = os.path.join(SUPPORT, 'sign-in.command')
    with open(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o700), 'w') as fh:
        fh.write(f'#!/bin/sh\nclear\n{shlex.quote(p)} {AGENTS[aid]["login"]}\necho\necho "You can close this window and go back to KARG."\n')
    _seen.pop(aid, None); _needs.discard(aid)
    subprocess.run(['/usr/bin/open', f], check=True, timeout=10)


# ---------- the actual model ----------
# Each program is asked for its own list, so it fits the person's account and stays current. Asking opens the program, and for some an empty
# chat, but sends no message. Kept for an hour, and on disk so that names are known after a restart.
_models = {}
_asking = {a: threading.Lock() for a in AGENTS}
MODELS = os.path.join(SUPPORT, 'ai-models.json')


def _known():
    if not _models:
        try: _models.update({a: (0, v) for a, v in json.load(open(MODELS)).items() if a in AGENTS and isinstance(v.get('models'), list)})
        except (OSError, ValueError, AttributeError): pass
    return _models


def models(aid):
    """{'models': [{'id', 'name', 'about', 'older', 'real'}], 'default': what it uses when nothing is chosen, 'default_id', 'error'}"""
    with _asking[aid]:
        t, d = _known().get(aid, (0, None))
        if d and time.time() - t < 3600: return d
        a = make(aid, lambda ev: None, None, '', types.SimpleNamespace(strict=False)); late = threading.Timer(45, a.stop.set); late.daemon = True; late.start()
        with tempfile.TemporaryDirectory(prefix='karg-models-') as w:
            a.workspace = w
            try: got = a.offers()
            except Exception as e: got = None; err = str(e)[:200]
            else: err = 'It did not answer.'
            finally: late.cancel(); a.end()
        if not got: return {**(d or {'models': [], 'default': '', 'default_id': ''}), 'error': err}
        got['models'] = [m for m in got['models'] if re.fullmatch(r'[^\s-][^\s]{0,199}', m['id'])]
        _models[aid] = (time.time(), got)
        try:
            fd, tmp = tempfile.mkstemp(prefix='models-', dir=SUPPORT)
            with os.fdopen(fd, 'w') as fh: json.dump({k: v for k, (_, v) in _models.items()}, fh)
            os.replace(tmp, MODELS)
        except OSError: pass
        return got


def model_name(aid, mid):
    """how a model is called on screen"""
    mid = str(mid or ''); d = _known().get(aid, (0, {}))[1]; plain = re.sub(r'\[\w+\]$', '', mid)
    for m in d.get('models') or []:
        if mid in (m['id'], m.get('real')) or plain in (m['id'], m.get('real')): return m['name']
    c = re.fullmatch(r'claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?', plain)
    return f'{c[1].capitalize()} {c[2]}' + (f'.{c[3]}' if c[3] else '') if c else mid


# who takes over after a limit starts on the company's middle model, not its biggest one, so the next plan lasts. By family, because versions come and go:
# Claude has Haiku, Sonnet, Opus and Fable; Codex has Luna, Sol and Astra. The others have no clear middle, or pick for the person: their own default
MIDDLE = {'agent:claude': re.compile(r'(^|-)sonnet(-|$)'), 'agent:chatgpt': re.compile(r'-sol$')}


def middle(aid):
    """(id, name) of that model from the AI's own list, ('', '') for its default"""
    if aid not in MIDDLE: return '', ''
    d = _known().get(aid, (0, None))[1] or models(aid)
    m = next((m for m in d['models'] if not m.get('older') and MIDDLE[aid].search(m['id'])), None)
    return (m['id'], m['name']) if m else ('', '')


def _choice(r):
    """the model picker of an Agent Client Protocol chat: (its id, or None for the older way; the one in use; the list)"""
    o = next((x for x in r.get('configOptions') or [] if x.get('category') == 'model' or x.get('id') == 'model'), None)
    if o:
        flat = [y for x in o.get('options') or [] for y in (x.get('options') or [x])]
        return o['id'], str(o.get('currentValue') or ''), [{'id': str(y.get('value') or ''), 'name': str(y.get('name') or y.get('value') or ''), 'about': str(y.get('description') or '')} for y in flat]
    m = r.get('models') or {}
    return None, str(m.get('currentModelId') or ''), [{'id': str(y.get('modelId') or ''), 'name': str(y.get('name') or y.get('modelId') or ''), 'about': str(y.get('description') or '')} for y in m.get('availableModels') or []]


# ---------- why an agent stopped ----------
LIMIT = re.compile(r"(usage|rate|spend(ing)?|session|weekly|5-hour|request) limit|rate.?limit|hit your .{0,30}limit|limit (was |has been )?reached|quota|resource.?exhausted|out of (extra )?(usage|credits)|too many requests|\b429\b|credit balance|(free|chatgpt|workspace)-limit|UsageLimit|usage-exhausted|insufficient (account )?funds|payment required|\b402\b|upgrade your plan|(used|consumed|exhausted) .{0,40}(allowance|credits|requests)|(allowance|credits) .{0,30}(used|exhausted|exceeded)|no .{0,20}(credits|requests) (left|remaining)", re.I)
SIGNIN = re.compile(r'not logged in|/login\b|log ?in again|authenticat|unauthori[sz]ed|sign.?in|\b401\b', re.I)
ACCOUNT = re.compile(r'not (authori[sz]ed|licensed|entitled) to use', re.I)          # signed in, but this account may not use it
DOWN = re.compile(r'overloaded|unavailable|connection|network|timed? ?out|\b5\d\d\b|ENOTFOUND|ECONN|could not reach|internal server|stream disconnected|stopped by itself', re.I)
SAID = re.compile(r'(Error: .{0,40}\[(resource_exhausted|unauthenticated|unavailable)\]|Please sign in to continue|Upgrade your plan to continue)', re.I)
WAIT = {'limit': 1800, 'signin': 600, 'account': 600, 'down': 300}           # seconds before an agent is tried again when it gave no time


def why(text):
    """what an error (never an ordinary reply) means for the ranking: 'limit', 'account', 'signin', 'down', or None when another agent would not help"""
    return 'limit' if LIMIT.search(text) else 'account' if ACCOUNT.search(text) else 'signin' if SIGNIN.search(text) else 'down' if DOWN.search(text) else None


def when(t):
    """a reset time in seconds, from seconds or milliseconds; None when it is missing or not in the coming 8 days"""
    try:
        t = float(t)
    except (TypeError, ValueError):
        return None
    t = t / 1000 if t > 1e12 else t
    return t if time.time() < t < time.time() + 8 * 86400 else None


# ---------- the ranking ----------
def ranking(saved):
    """the person's order, complete: agents added in a later version come last, switched off"""
    saved = saved if isinstance(saved, dict) else {}
    order = [a for a in saved.get('order') or [] if a in AGENTS]; order = list(dict.fromkeys(order))
    new = [a for a in AGENTS if a not in order]
    return {'order': order + new, 'off': [a for a in saved.get('off') or [] if a in AGENTS] + [a for a in new if saved or AGENTS[a].get('later')], 'backup': str(saved.get('backup') or 'kern')}


def pick(rank, limits, backup_ok, state=None):
    """the highest agent on the list that can answer now, else KARG's own model, else None"""
    state = state or (lambda a: status(a)['state'])
    for a in rank['order']:
        if a not in rank['off'] and (limits.get(a) or {}).get('until', 0) <= time.time() and state(a) == 'ready':
            return a
    return rank['backup'] if backup_ok(rank['backup']) else None


# ---------- telling the next agent what happened ----------
def name_of(choice, label=None):
    return AGENTS[choice]['label'] if choice in AGENTS else label or 'KARG'


def brief(history, start=0, room=24000, home=False):
    """the chat from event `start` on, as text for an agent that was not there. The newest parts are kept when it is too long.
    home: for a model on this Mac, which may read results that never left it (arena.py)"""
    out, text, who, open_ = [], '', 'KARG', {}
    def flush():
        nonlocal text
        if text.strip(): out.append(f'{who}: {text.strip()[:6000]}')
        text = ''
    for i, h in enumerate(history):
        k = h.get('type')
        if k == 'switch':
            flush(); who = h.get('to_label') or 'KARG'
        if i < start:
            continue
        if k == 'user':
            flush(); out.append('The person: ' + (h.get('text') or '') + ''.join(f' [attached {f}]' for f in h.get('files') or []))
        elif k == 'friend' and h.get('to') != 'friend' or k == 'result' and not h.get('looked') and (home or not h.get('home')):
            import arena; flush(); out.append(arena.say(h))
        elif k == 'text':
            text += h.get('delta') or ''
        elif k == 'tool':
            flush(); a = h.get('args') or {}; what = a.get('command') or a.get('path') or a.get('query') or a.get('url') or json.dumps(a)
            open_[h.get('id')] = len(out); out.append(f'Step UNFINISHED: {h.get("name")} {str(what)[:600]}')
        elif k == 'tool_result' and h.get('id') in open_:
            n = open_.pop(h['id'])
            if h.get('cut'): continue
            res = str(h.get('text') or '').strip()
            word = 'NOT DONE, it needs the person\'s OK' if res == longjob.PARKED else 'NOT DONE, the person said no' if res == 'Denied' else 'DONE' if h.get('ok') else 'FAILED'
            out[n] = out[n].replace('Step UNFINISHED', f'Step {word}', 1) + (f'\n  result: {res[:500]}' if res and res != 'Denied' else '')
    flush(); kept, used = [], 0
    for x in reversed(out):
        x = x if len(x) < room // 2 else x[:room // 2] + ' [shortened]'
        if used + len(x) > room:
            kept.append('(Earlier parts are left out.)'); break
        kept.append(x); used += len(x)
    return '\n\n'.join(reversed(kept))


RULES = ('Steps marked DONE have already run: do not run them again. A step marked UNFINISHED may have run partly: look at how things are now before you do '
         'anything about it. Do not repeat text the person already has.')


def catch_up(text):
    return f'(What happened in this chat before you joined. {RULES}\n{text}\n)\n\n' if text else ''


def take_over(text, old, reason, request):
    """the message for the agent that goes on with a request another one could not finish"""
    return (f'(You are taking over this chat from {old}, which stopped because {reason}. {RULES}\nThe chat so far:\n{text}\n)\n\n'
            f'Go on with the person\'s last request from where it stopped. The request:\n{request}')


def commands_done(history):
    """the commands that already ran (or may have) for the request being answered"""
    i = max((n for n, h in enumerate(history) if h.get('type') in ('user', 'goal_step')), default=0); no = {h.get('id') for h in history[i:] if h.get('type') == 'tool_result' and h.get('text') in ('Denied', longjob.PARKED)}
    return {str((h.get('args') or {}).get('command')).strip() for h in history[i:] if h.get('type') == 'tool' and h.get('name') == 'run' and h.get('id') not in no}


# ---------- the programs ----------
_live = set()


def _children(pid):
    try:
        rows = [tuple(map(int, l.split())) for l in subprocess.run(['/bin/ps', '-axo', 'pid=,ppid='], capture_output=True, text=True, timeout=5).stdout.splitlines()]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    out, todo = [], [pid]
    while todo:
        p = todo.pop(); kids = [c for c, up in rows if up == p]; out += kids; todo += kids
    return out


class Lines:
    """a program that talks in lines of JSON"""
    def __init__(self, cmd, cwd, aid=None, more=None):
        self.p = subprocess.Popen(cmd, cwd=cwd, env={**env(aid), **(more or {})}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.q = queue.Queue(); self.tail = ''; self.lock = threading.Lock(); _live.add(self)
        threading.Thread(target=self._out, daemon=True).start(); threading.Thread(target=self._err, daemon=True).start()

    def _out(self):
        for raw in self.p.stdout:
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if isinstance(m, dict):
                self.q.put(m)
        self.q.put(None)

    def _err(self):
        for raw in self.p.stderr:
            self.tail = (self.tail + raw.decode('utf-8', 'replace'))[-2000:]

    def write(self, obj):
        with self.lock:
            try:
                self.p.stdin.write((json.dumps(obj) if not isinstance(obj, str) else obj).encode() + b'\n'); self.p.stdin.flush()
            except (OSError, ValueError):
                pass                                    # it ended: the reader finds out

    def end_input(self):
        try: self.p.stdin.close()
        except OSError: pass

    def close(self):
        """ends the program and everything it started, and waits until it is gone, so no command goes on behind the next agent"""
        if self.p.poll() is None:
            kids = _children(self.p.pid)
            for sig, wait in ((signal.SIGTERM, 3), (signal.SIGKILL, 3)):
                for pid in kids:
                    try: os.kill(pid, sig)
                    except OSError: pass
                try: os.killpg(self.p.pid, sig)
                except OSError: pass
                try: self.p.wait(wait)
                except subprocess.TimeoutExpired: continue
                if sig == signal.SIGTERM:
                    left = [k for k in kids if _alive(k)]
                    if left and not _gone(left, 1.5): continue
                break
        _live.discard(self)


def _alive(pid):
    try: os.kill(pid, 0); return True
    except OSError: return False


def _gone(pids, wait):
    end = time.time() + wait
    while time.time() < end:
        if not any(_alive(p) for p in pids): return True
        time.sleep(.05)
    return False


def close_all():
    for x in list(_live):
        x.close()


class NoModel:
    """stands in for a model where server.py needs one: nothing is loaded on this Mac"""
    long = False; cache_mb = 0; speed = 0; max_ctx = 200000; pos = 0

    def __init__(self, end): self._end = end
    def ram_gb(self): return 0
    def close(self): self._end()
    def set_preset(self, name): pass


class Failed(Exception):
    def __init__(self, text, kind=None, until=None):
        super().__init__(text); self.kind = kind or why(text); self.until = until


class LostSession(Exception):
    """the company's program no longer has the earlier conversation"""


_ids = itertools.count()
_last = [0]


def _step_id():
    _last[0] = max(_last[0] + 1, int(time.time() * 1000)); return f'c{_last[0]}'


class CloudAgent(Base):
    """what the three share: steps shown as KARG's own, questions, Undo, stopping, limits"""
    cloud = True

    def __init__(self, aid, emit, workspace, log_path, reg):
        super().__init__(emit, reg, log_path)
        self.aid = aid; self.info = AGENTS[aid]; self.m = NoModel(self.end); self.proc = None; self.session = None
        self.choice = lambda: ''; self.using = ''; self.chose = False       # the model the person picked (server.py), and the one that answers
        self.limit = None; self.unfinished = ''; self.rebrief = lambda: ''; self.already = set(); self.open = {}; self.asking = threading.Lock(); self.used = 0
        if workspace: self.set_workspace(workspace)

    # ---- what server.py expects of an agent ----
    def set_workspace(self, ws):
        os.makedirs(ws, exist_ok=True); self.end(); self.workspace = ws; self.reg.set_workspace(ws); self.new_chat()

    def new_chat(self):
        self.session = None; self.always = set(); self.used = 0; self.note = ''; self.already = set(); self.end(); self.reg.new_chat(); self._ctx()

    def export(self): return {}
    def save_memory(self, path): return False
    def tools_changed(self): pass
    def _ctx(self): self.emit({'type': 'context', 'used': self.used, 'max': self.m.max_ctx})
    def end(self):
        p, self.proc = self.proc, None
        if p: p.close()

    def send(self, message=None, page=None):
        """like Base.send, but stops (leaving what waits in the inbox) when the agent cannot go on"""
        with self.lock:
            items = [{'message': message}] if message is not None else self.inbox.all(); self.limit = None
            while items and not self.limit:
                text = []
                for item in items:
                    try:
                        if 'message' not in item: item['message'], _ = self.prepare(item)
                        text.append(item['message'])
                    finally:
                        self.inbox.remove(item)
                self.unfinished = '\n\n'.join(text)
                try:
                    if self.stop.is_set():
                        self.emit({'type': 'notice', 'text': f'Stopped before {self.info["label"]} got this message.'})
                    else:
                        self._run(self.unfinished)
                except Failed as e:
                    self.end()
                    if e.kind: self.limit = {'kind': e.kind, 'until': e.until, 'text': str(e)[:400]}
                    else: self.emit({'type': 'error', 'text': str(e)[:800]})
                except Exception as e:
                    self.end(); self.emit({'type': 'error', 'text': str(e)[:800]})
                finally:
                    self._cut(); stopped = self.stop.is_set(); self.stop.clear(); self._ctx()
                    self.emit({'type': 'done', 'by': self.info['label'] + (f', {self.using}' if self.using else '')})
                if self.limit or stopped: break
                items = self.inbox.all()

    def _run(self, text):
        self.emit({'type': 'status', 'state': 'thinking'})
        try:
            self.turn(text)
        except LostSession:
            self.end(); self.session = None; self.turn(catch_up(self.rebrief()) + text)

    # ---- steps ----
    def step(self, key, name, args):
        """a step begins; key is the agent's own id for it"""
        if key in self.open: return
        s = {'id': _step_id(), 'name': name, 'args': args, 'undo': None, 'no': False}; self.open[key] = s
        self.emit({'type': 'tool', 'id': s['id'], 'name': name, 'args': args}); self.emit({'type': 'status', 'state': 'tool', 'name': name})

    def step_end(self, key, ok, text, cut=False):
        s = self.open.pop(key, None)
        if not s: return
        text = (longjob.PARKED if (self.reg.job or {}).get('goal') and s['no'] != 'never' else 'Denied') if s['no'] else str(text or '').strip(); ev = {'type': 'tool_result', 'id': s['id'], 'ok': bool(ok) and not s['no'], 'text': text[:1500]}
        if cut: ev['cut'] = True
        if s['undo']:
            try:
                u = self.reg.builtin.undo.commit(s['undo'])
                if u: ev['undo'] = u
            except Exception as e: self._log('undo', {}, str(e))
        path = s['args'].get('path')
        if ev['ok'] and s['name'] in ('write_file', 'edit_file') and path:
            ev['file'] = os.path.normpath(os.path.join(self.workspace, path))
        self._log(s['name'], s['args'], ev['text']); self.emit(ev)

    def _cut(self):
        for k in list(self.open):
            self.step_end(k, False, 'Stopped before this step finished. It may have done part of its work.', cut=True)

    def _inside(self, path):
        """a file KARG lets an agent change without asking: in the chat's folder, and not a hidden one, which can hold settings that run things"""
        root = os.path.realpath(self.workspace); p = os.path.realpath(os.path.join(root, os.path.expanduser(path)))
        return p.startswith(root + os.sep) and not any(x.startswith('.') for x in os.path.relpath(p, root).split(os.sep))

    def _out(self, name, args):
        """in a chat shared with a friend: a file outside its folder. Commands are asked about one by one"""
        p = args.get('path'); root = os.path.realpath(self.workspace)
        return bool(p) and name != 'run' and not (os.path.realpath(os.path.join(root, os.path.expanduser(str(p)))) + os.sep).startswith(root + os.sep)

    def private(self, name, args):
        said = json.dumps({k: v for k, v in args.items() if k != 'content'})      # what it touches, not the words it writes
        return any(t in name for t in handoff.TOOLS) or any(d in said for d in PRIVATE) or '.karg-trace' in said

    def allow(self, key, name, args, note=''):
        """may this step run? Edits in the folder: yes, with a copy kept for Undo. Everything else asks the person"""
        self.step(key, name, args); s = self.open[key]; undo = self.reg.builtin.undo; path = args.get('path')
        if self.private(name, args):
            s['no'] = 'never'; self.emit({'type': 'notice', 'text': f'{self.info["label"]} asked for your saved AI history or KARG\'s own files. KARG said no: they stay on this Mac.'}); return False
        shared = self.reg.shared()
        if shared and self._out(name, args):
            s['no'] = 'never'; self.emit({'type': 'notice', 'text': f'{self.info["label"]} asked for a file outside this folder. KARG said no, because this chat is shared with a friend.'}); return False
        try:
            if name in ('write_file', 'edit_file', 'delete_file') and path and self._inside(path):
                s['undo'] = undo.begin_file(os.path.realpath(os.path.join(self.workspace, os.path.expanduser(path))), name); return True
        except Exception:
            note = 'KARG could not keep a copy of this file, so this change has no Undo.'
        again = name == 'run' and str(args.get('command')).strip() in self.already
        if again: note = 'This command already ran, or started, before the hand-off. Allow it only if it is safe to run twice.'
        go = self.reg.goes(name, args)                   # the level the person chose (permissions.py)
        if go and s['undo'] is None and name in ('write_file', 'edit_file', 'delete_file') and path:       # nobody looked at it first, so Undo has to work
            try: s['undo'] = undo.begin_file(os.path.realpath(os.path.join(self.workspace, os.path.expanduser(path))), name)
            except Exception: self.emit({'type': 'notice', 'text': 'KARG could not keep a copy of this file, so this change has no Undo.'})
        with self.asking:
            ok = not self.stop.is_set() and (go or not (shared and name == 'run') and longjob.allows(self.reg.job, name, args, note) or self._ask(s, note))
        if ok and name in ('run', 'write_file', 'edit_file', 'delete_file') and s['undo'] is None:
            s['undo'] = undo.begin_folder(self.workspace, 'run') if name == 'run' else None
        s['no'] = not ok
        return ok

    def _ask(self, s, note):
        if (self.reg.job or {}).get('goal'):                  # a goal goes on without the answer (goal.py)
            return longjob.park(self.reg.job, self.emit, s['name'], s['args'], note, str(s['args'].get('command') or s['args'].get('path') or json.dumps(s['args'], indent=1))[:4000], self.reg.job.get('who') or self.info['label'])
        ev = threading.Event(); self.approvals[s['id']] = a = [ev, False, s['name'], True]
        self.emit({'type': 'approval', 'id': s['id'], 'name': s['name'], 'args': s['args'], 'once': True, 'cloud': self.info['label'], 'why': note,
                   'preview': str(s['args'].get('command') or s['args'].get('path') or json.dumps(s['args'], indent=1))[:4000]})
        late = longjob.hold(self.reg.job); t0 = time.time()
        while not ev.wait(.2):
            if late and time.time() - t0 > late: self.emit({'type': 'notice', 'text': longjob.skipped()}); break
            if self.reg.goes(s['name'], s['args']): a[1] = True; self.emit({'type': 'level_answer', 'id': s['id']}); break      # the level was raised meanwhile
            if self.stop.is_set() or s['id'] not in {x['id'] for x in self.open.values()}: break
        self.approvals.pop(s['id'], None)
        return a[1]

    # ---- reading what the program says ----
    def next(self, proc):
        """the next message, or None when the person pressed Stop"""
        while not self.stop.is_set():
            try: m = proc.q.get(timeout=.2)
            except queue.Empty: continue
            if m is None:
                raise Failed(f'{self.info["label"]} stopped by itself. {proc.tail.strip()[-300:]}'.strip())
            return m
        return None

    def say(self, t):
        if t: self.emit({'type': 'text', 'delta': t})


# ---------- Claude Code ----------
_restricts = {}


def restricts(aid):
    """does the Claude Code on this Mac know --restricted? Asked once for each version of the program"""
    p = find(aid)
    try: k = (os.path.realpath(p), os.stat(p).st_mtime_ns)
    except (OSError, TypeError): return False
    if k not in _restricts:
        try: _restricts[k] = '--restricted' in subprocess.run([p, '--help'], capture_output=True, text=True, timeout=30, env=env(aid), stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.SubprocessError): return False
    return _restricts[k]


CLAUDE_TOOLS = 'Bash,Read,Write,Edit,Glob,Grep,WebSearch,WebFetch,Skill'
CLAUDE_NAMES = {'Bash': ('run', 'command'), 'Read': ('read_file', 'file_path'), 'Write': ('write_file', 'file_path'), 'Edit': ('edit_file', 'file_path'),
                'WebSearch': ('web_search', 'query'), 'WebFetch': ('fetch_url', 'url'), 'Glob': ('search_files', 'pattern'), 'Grep': ('search_files', 'pattern'), 'Skill': ('use_skill', 'skill')}
KARG_ARG = {'run': 'command', 'read_file': 'path', 'write_file': 'path', 'edit_file': 'path', 'web_search': 'query', 'fetch_url': 'url', 'search_files': 'query', 'use_skill': 'name'}


def _plain(content):
    if isinstance(content, str): return content
    return '\n'.join(c.get('text', '') for c in content or [] if isinstance(c, dict) and c.get('type') == 'text')


class ClaudeAgent(CloudAgent):
    port = 0                                            # server.py: where Claude Code reaches KARG to ask

    def offers(self):
        self.proc = Lines([find(self.aid) or 'claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose', '--strict-mcp-config',
                           '--no-session-persistence', '--tools', '', '--settings', '{"disableAllHooks":true}'], self.workspace)
        self.proc.write({'type': 'control_request', 'request_id': 'models', 'request': {'subtype': 'initialize'}})       # the opening handshake only: no message
        while (m := self.next(self.proc)) is not None:
            if m.get('type') != 'control_response': continue
            ms = ((m.get('response') or {}).get('response') or {}).get('models') or []; d = next((x for x in ms if x.get('value') == 'default'), {})
            out = [{'id': str(x['value']), 'name': str(x.get('displayName') or x['value']), 'about': str(x.get('description') or ''), 'older': bool(x.get('overflow')), 'real': str(x.get('resolvedModel') or '')} for x in ms if x.get('value') and x is not d]
            return {'models': out, 'default': next((x['name'] for x in out if x['real'] and x['real'] == d.get('resolvedModel')), ''), 'default_id': 'default'}

    def names(self, tool, inp):
        n, a = CLAUDE_NAMES.get(tool, (tool, None))
        if not a: return n, inp
        args = {KARG_ARG[n]: inp.get(a, '')}
        if tool == 'Write': args['content'] = str(inp.get('content', ''))[:4000]
        return n, args

    def turn(self, text):
        shared = self.reg.shared()
        if shared and not restricts(self.aid): raise Failed('This version of Claude Code can\'t be kept to one folder, and that is needed when you work with a friend. Update Claude Code, then try again.')
        self.key = secrets.token_urlsafe(24); fd, conf = tempfile.mkstemp(prefix='ask-', suffix='.json', dir=SUPPORT)      # mkstemp: only this user can read it
        with os.fdopen(fd, 'w') as fh:
            json.dump({'mcpServers': {'karg': {'type': 'http', 'url': f'http://127.0.0.1:{self.port}/api/agent/ask', 'headers': {'X-KARG-Ask': self.key}, 'timeout': 86400000}}}, fh)
        deny = [f'{t}(/{d}/**)' for d in dict.fromkeys(PRIVATE) for t in ('Read', 'Edit')]
        cmd = [find(self.aid) or 'claude', '-p', '--output-format', 'stream-json', '--verbose', '--include-partial-messages', '--permission-mode', 'manual',
               '--permission-prompt-tool', 'mcp__karg__ask', '--mcp-config', conf, '--strict-mcp-config', '--tools', CLAUDE_TOOLS,
               '--settings', json.dumps({'disableAllHooks': True, 'permissions': {'deny': deny}})] + (['--resume', self.session] if self.session else [])
        want = self.choice() or ('default' if self.chose else ''); self.chose = bool(self.choice())
        if want: cmd += ['--model', want]
        self.using = model_name(self.aid, self.choice()) if self.choice() else ''
        if shared:                                      # shared with a friend: Claude Code itself keeps its file tools to this folder, and reads none of the person's own instructions, memory or skills
            cmd += ['--restricted']; cmd[cmd.index('--tools') + 1] = CLAUDE_TOOLS.replace(',Skill', '')
        proc = self.proc = Lines(cmd, self.workspace, more={'CLAUDE_CODE_DISABLE_CLAUDE_MDS': '1', 'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1'} if shared else None); until = None; parts = False; asked = self.session
        try:
            proc.write(text); proc.end_input()          # over the pipe, so the message is not in the list of running programs
            while (m := self.next(proc)) is not None:
                k = m.get('type'); sub = m.get('parent_tool_use_id')
                if k == 'system' and m.get('subtype') == 'init':
                    sid = m.get('session_id'); self.using = model_name(self.aid, m.get('model')) or self.using
                elif k == 'stream_event' and not sub:
                    e = m.get('event') or {}
                    if e.get('type') == 'message_start': parts = False; self.using = model_name(self.aid, (e.get('message') or {}).get('model')) or self.using
                    d = e.get('delta') or {}
                    if d.get('type') == 'text_delta': parts = True; self.say(d.get('text'))
                    elif e.get('type') == 'content_block_start' and (e.get('content_block') or {}).get('type') == 'text' and e.get('index', 0) > 0: self.say('\n\n')
                elif k == 'assistant' and not sub:
                    msg = m.get('message') or {}
                    if m.get('error') or msg.get('model') == '<synthetic>': continue        # the error comes again with the result
                    for c in msg.get('content') or []:
                        if c.get('type') == 'tool_use': self.step(c['id'], *self.names(c.get('name'), c.get('input') or {}))
                        elif c.get('type') == 'text' and not parts: self.say(c.get('text'))
                elif k == 'user' and not sub:
                    for c in (m.get('message') or {}).get('content') or []:
                        if isinstance(c, dict) and c.get('type') == 'tool_result':
                            t = _plain(c.get('content')); self.step_end(c.get('tool_use_id'), not c.get('is_error'), 'created' if 'created successfully' in t else t)
                elif k == 'rate_limit_event':
                    i = m.get('rate_limit_info') or {}
                    if i.get('status') == 'rejected': until = when(i.get('resetsAt'))
                elif k == 'result':
                    u = m.get('usage') or {}; self.used = sum(int(u.get(x) or 0) for x in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens'))
                    if m.get('is_error'):
                        t = str(m.get('result') or '; '.join(map(str, m.get('errors') or [])) or 'Claude Code could not finish.')
                        if asked and 'No conversation found' in t: raise LostSession()
                        raise Failed(t, until=until)
                    self.session = m.get('session_id') or sid
                    return
            self.session = locals().get('sid') or self.session       # stopped: the conversation up to here can still be picked up
        except Failed as e:
            if asked and 'No conversation found' in str(e) + proc.tail: raise LostSession()
            if e.kind == 'limit' and not e.until: e.until = until
            self.session = locals().get('sid') or self.session; raise
        finally:
            self.key = None; self.end()
            try: os.remove(conf)
            except OSError: pass

    key = None

    def mcp(self, m):
        """KARG's side of --permission-prompt-tool: one tool, `ask`"""
        k = m.get('method'); p = m.get('params') or {}
        if k == 'initialize':
            return {'protocolVersion': p.get('protocolVersion') or '2025-06-18', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'karg', 'version': '1'}}
        if k == 'tools/list':
            return {'tools': [{'name': 'ask', 'description': 'Asks the person in KARG whether a step may run.', 'inputSchema': {'type': 'object', 'properties': {
                'tool_name': {'type': 'string'}, 'input': {'type': 'object'}, 'tool_use_id': {'type': 'string'}}, 'required': ['tool_name', 'input']}}]}
        if k == 'tools/call':
            a = p.get('arguments') or {}; inp = a.get('input') or {}; tid = a.get('tool_use_id') or f'ask{next(_ids)}'
            ok = self.allow(tid, *self.names(a.get('tool_name') or 'step', inp))
            return {'content': [{'type': 'text', 'text': json.dumps({'behavior': 'allow', 'updatedInput': inp} if ok else {'behavior': 'deny', 'message': longjob.LATER if (self.reg.job or {}).get('goal') else 'The person said no to this step in KARG.'})}]}
        return {} if k == 'ping' else None


# ---------- programs that keep running and talk JSON-RPC ----------
class RpcAgent(CloudAgent):
    v2 = False

    def call(self, method, params, wait=60):
        """sends a request; returns its answer while other messages go to self.got"""
        i = self.post(method, params); end = time.time() + wait
        while (m := self.next(self.proc)) is not None:
            if m.get('id') == i and 'method' not in m:
                return self.answer(m)
            self.got(m)
            if time.time() > end: raise Failed(f'{self.info["label"]} timed out.')
        return None

    def answer(self, m):
        if 'error' in m:
            e = m['error'] or {}; raise Failed(' '.join(str(x) for x in (e.get('message'), e.get('data') or '') if x) or 'unknown error', 'signin' if e.get('code') == -32000 and not LIMIT.search(json.dumps(e)) else None)
        return m.get('result') or {}

    def post(self, method, params):
        i = next(_ids) + 1; self.proc.write({**({'jsonrpc': '2.0'} if self.v2 else {}), 'id': i, 'method': method, 'params': params}); return i

    def tell(self, method, params=None):
        self.proc.write({**({'jsonrpc': '2.0'} if self.v2 else {}), 'method': method, **({'params': params} if params is not None else {})})

    def reply(self, m, result=None, error=None):
        self.proc.write({**({'jsonrpc': '2.0'} if self.v2 else {}), 'id': m['id'], **({'error': {'code': -32601, 'message': error}} if error else {'result': result})})


class CodexAgent(RpcAgent):
    """Codex may read only the chat's folder and system files, has no network in its commands, and asks before every command that is not a plain read"""
    turn_id = None; until = None; thread = None; base = at = ''

    def offers(self):
        self.boot(); out, page = [], None
        for _ in range(10):
            r = self.call('model/list', {'cursor': page} if page else {}, 30)
            if r is None: return None
            out += [x for x in r.get('data') or [] if not x.get('hidden')]; page = r.get('nextCursor')
            if not page: break
        ms = [{'id': str(x.get('model') or x.get('id') or ''), 'name': str(x.get('displayName') or x.get('model') or ''), 'about': str(x.get('description') or '')} for x in out]
        try: own = re.search(r'^model\s*=\s*"([^"]+)"', open(os.path.join(os.environ.get('CODEX_HOME') or os.path.join(HOME, '.codex'), 'config.toml')).read().split('\n[')[0], re.M)
        except OSError: own = None
        d = own[1] if own else next((str(x.get('model') or '') for x in out if x.get('isDefault')), '')
        return {'models': ms, 'default': next((m['name'] for m in ms if m['id'] == d), d), 'default_id': d}

    def boot(self):
        cmd = [find(self.aid) or 'codex', 'app-server', '-c', 'default_permissions="karg"', '-c', 'permissions.karg.filesystem={":minimal"="read",":workspace_roots"={"."="write"}}',
               '--disable', 'hooks', '--disable', 'plugins', '--disable', 'apps', '--disable', 'computer_use', '--disable', 'browser_use']
        try:                                            # the person's own tool servers stay out of KARG, KARG Trace's history first of all
            conf = open(os.path.join(os.environ.get('CODEX_HOME') or os.path.join(HOME, '.codex'), 'config.toml')).read()
            for n in dict.fromkeys(re.findall(r'^\[mcp_servers\.([\w-]+)\]', conf, re.M)): cmd += ['-c', f'mcp_servers.{n}.enabled=false']
        except OSError: pass
        self.proc = Lines(cmd, self.workspace); self.thread = None
        self.call('initialize', {'clientInfo': {'name': 'karg', 'title': 'KARG', 'version': '1'}}); self.tell('initialized')

    def turn(self, text):
        if self.proc is None: self.boot()
        self.until = None; self.done = None; self.turn_id = None; self.live = set()
        if not self.stop.is_set() and self.thread is None:
            resumed = bool(self.session); base = {'cwd': self.workspace, 'approvalPolicy': 'untrusted', 'approvalsReviewer': 'user'}
            try:
                r = self.call('thread/resume', {'threadId': self.session, 'excludeTurns': True, **base}) if self.session else self.call('thread/start', base)
            except Failed as e:
                if self.session and not e.kind: raise LostSession()
                raise
            if r is None: return
            self.thread = self.session = r['thread']['id']; self.base = (_known().get(self.aid, (0, {}))[1].get('default_id') if resumed else '') or str(r.get('model') or ''); self.at = str(r.get('model') or '')
        want = self.choice() or self.base; change = {'model': want} if want and want != self.at else {}; self.at = want or self.at; self.using = model_name(self.aid, self.at)      # holds for the turns after it too
        r = self.call('turn/start', {'threadId': self.thread, 'input': [{'type': 'text', 'text': text}], **change})
        if r: self.turn_id = r['turn']['id']
        while self.done is None and (m := self.next(self.proc)) is not None: self.got(m)
        if self.done is None:                           # Stop
            if self.turn_id: self.tell_stop()
            self.end(); return
        if self.done.get('status') == 'failed':
            e = self.done.get('error') or {}; info = e.get('codexErrorInfo'); info = info if isinstance(info, str) else next(iter(info or {}), '')
            kind = 'limit' if re.search(r'LimitExceeded|sessionBudget', info) else 'signin' if info == 'unauthorized' else 'down' if re.search(r'Overloaded|internalServer|Connection|Stream|FailedAttempts|Capacity', info) else None
            raise Failed(e.get('message') or 'Codex could not finish.', kind, self.until if kind == 'limit' else None)

    def tell_stop(self):
        self.post('turn/interrupt', {'threadId': self.thread, 'turnId': self.turn_id}); end = time.time() + 3
        while time.time() < end:                        # give it a moment to stop by itself
            try: m = self.proc.q.get(timeout=.2)
            except queue.Empty: continue
            if m is None or m.get('method') == 'turn/completed': break

    def names(self, it):
        """[(key, name, args)] for one of Codex's steps"""
        k = it.get('type'); i = it.get('id')
        if k == 'commandExecution':
            c = it.get('command') or ''
            try:
                w = shlex.split(c); c = w[2] if len(w) == 3 and os.path.basename(w[0]) in ('zsh', 'bash', 'sh') and w[1] in ('-lc', '-c') else c
            except ValueError: pass
            return [(i, 'run', {'command': c})]
        if k == 'fileChange':
            verb = {'add': 'write_file', 'delete': 'delete_file'}; root = os.path.realpath(self.workspace); out = []
            for n, c in enumerate(it.get('changes') or []):
                p = c['path']; r = os.path.realpath(os.path.join(root, p)); a = {'path': os.path.relpath(r, root) if r.startswith(root + os.sep) else p}
                if c['kind'].get('move_path'): a['to'] = c['kind']['move_path']
                out.append((f'{i}:{n}', verb.get(c['kind'].get('type'), 'edit_file'), a))
            return out
        if k == 'mcpToolCall': return [(i, f'{it.get("server")}.{it.get("tool")}', it.get('arguments') if isinstance(it.get('arguments'), dict) else {})]
        if k == 'webSearch': return [(i, 'web_search', {'query': it.get('query') or ''})]
        if k == 'imageView': return [(i, 'read_file', {'path': it.get('path') or ''})]
        return []

    def got(self, m):
        k = m.get('method'); p = m.get('params') or {}
        if 'id' in m and k: return self.question(m, k, p)
        if self.thread and p.get('threadId') not in (None, self.thread): return
        if k == 'item/agentMessage/delta': self.live.add(p.get('itemId')); self.say(p.get('delta'))
        elif k == 'item/started':
            it = p.get('item') or {}; self.items[it.get('id')] = it
            for s in self.names(it): self.step(*s)
        elif k == 'item/completed':
            it = p.get('item') or {}
            if it.get('type') == 'agentMessage':
                if it.get('id') not in self.live: self.say(it.get('text'))
                self.say('\n\n')
            ok = it.get('status', 'completed') == 'completed'; res = it.get('aggregatedOutput') or ''
            if it.get('type') == 'commandExecution': res = f'exit code {it.get("exitCode")}\n{res}' if it.get('exitCode') is not None else res or 'It did not run.'
            if it.get('type') == 'mcpToolCall': res = json.dumps(it.get('error') or it.get('result'))
            for key, name, args in self.names(it):
                self.step(key, name, args)
                if it.get('status') == 'declined': self.open[key]['no'] = True
                self.step_end(key, ok, {'write_file': 'created', 'edit_file': 'edited', 'delete_file': 'deleted'}.get(name, res) if ok else res or 'The change was not made.')
        elif k == 'thread/tokenUsage/updated':
            u = p.get('tokenUsage') or {}; self.used = (u.get('last') or {}).get('totalTokens') or self.used; self.m.max_ctx = u.get('modelContextWindow') or self.m.max_ctx
        elif k == 'account/rateLimits/updated':
            r = p.get('rateLimits') or {}
            full = [when(w.get('resetsAt')) for w in (r.get('primary'), r.get('secondary')) if w and (w.get('usedPercent') or 0) >= 100]
            if [t for t in full if t]: self.until = max(t for t in full if t)
        elif k == 'model/rerouted' and p.get('toModel'): self.using = model_name(self.aid, p['toModel'])
        elif k == 'turn/started': self.turn_id = (p.get('turn') or {}).get('id')
        elif k == 'turn/completed': self.done = p.get('turn') or {}

    items = {}

    def question(self, m, k, p):
        if k in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval'):
            it = self.items.get(p.get('itemId')) or {'type': 'commandExecution', 'id': p.get('itemId'), 'command': p.get('command')}; steps = self.names(it)
            note = str(p.get('reason') or '')
            if p.get('grantRoot'): note = f'It asks to change anything in {p["grantRoot"]}. ' + note
            ok = bool(steps) and not p.get('grantRoot') and all([self.allow(*s, note=note) for s in steps])
            self.reply(m, {'decision': 'accept' if ok else 'decline'})
        elif k == 'item/permissions/requestApproval': self.reply(m, {'permissions': {}})
        elif k == 'mcpServer/elicitation/request': self.reply(m, {'action': 'decline'})
        elif k == 'item/tool/requestUserInput': self.reply(m, {'answers': {}})
        else: self.reply(m, error='KARG does not do this')          # including account/chatgptAuthTokens/refresh: KARG holds no tokens


class AcpAgent(RpcAgent):
    """Antigravity, Copilot, Cursor, OpenCode and Grok Build over the Agent Client Protocol (agentclientprotocol.com), which each company
    documents for other windows. KARG offers no files, terminal or forms of its own, so the program uses its own and asks"""
    v2 = True; base = at = ''; conf = None; quiet = False; sid = None; until = None; words = ''; told = False

    def boot(self, wait=60):
        a = self.info; ident = {'_meta': {'clientIdentifier': 'karg'}} if a.get('meta') else {}
        self.proc = Lines([find(self.aid) or a['bin']] + a.get('acp', ['acp']), self.workspace, self.aid); self.sid = None
        r = self.call('initialize', {'protocolVersion': 1, 'clientCapabilities': {'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False},
                                     'clientInfo': {'name': 'karg', 'title': 'KARG', 'version': '1'}, **ident}, wait) or {}
        self.can_load = bool((r.get('agentCapabilities') or {}).get('loadSession')); ways = {m.get('id') for m in r.get('authMethods') or [] if isinstance(m, dict)}; way = a.get('auth')
        if way in ways and not self.stop.is_set(): self.call('authenticate', {'methodId': way, **({'_meta': {'headless': True}} if way == 'cached_token' else {})}, wait)      # the sign-in the program already has
        elif way == 'cached_token' and not self.stop.is_set(): raise Failed(f'{a["label"]} is not signed in.', 'signin')      # never its API key way, which is paid per use

    def answer(self, m):
        e = m.get('error')
        if not e: return m.get('result') or {}
        d = e.get('data'); d = d if isinstance(d, dict) else {'message': d} if d else {}; text = str(e.get('message') or 'unknown error')
        more = str(d.get('message') or d.get('details') or ''); text += f' {more}' if more and more not in text else ''
        kind = 'limit' if e.get('code') == -32003 or LIMIT.search(text + json.dumps(d)) else 'signin' if e.get('code') == -32000 else None
        wait = d.get('retryAfterMs'); raise Failed(text, kind, when(time.time() + wait / 1000) if isinstance(wait, (int, float)) else None)

    def turn(self, text):
        try: self._turn(text)
        except Failed as e:
            if e.kind == 'signin': _seen.pop(self.aid, None); _needs.add(self.aid)
            raise

    def offers(self):
        self.boot(30); r = self.call('session/new', {'cwd': self.workspace, 'mcpServers': [], **({'_meta': self.info['meta']} if self.info.get('meta') else {})}, 30)
        if r is None: return None
        _, at, ms = _choice(r)
        if self.aid == 'agent:opencode':
            for m in ms:
                if FREE.match(m['id']) and not any(k.match(m['id']) for k in FREE_KEPT_PRIVATE): m['about'] = 'Free. May keep what you send.'
        if self.info.get('ours'):
            for m in ms:
                if not re.search(self.info['ours'], m['id'], re.I): m['about'] = 'May be paid per use instead of from your plan.'
        return {'models': ms, 'default': next((m['name'] for m in ms if m['id'] == at), at), 'default_id': at}

    def pick_model(self):
        """the model the person chose for this turn, or the program's own. One it does not take stops here: never another one unasked"""
        want = self.choice() or self.base
        if want and want != self.at:
            try:
                if self.conf: self.call('session/set_config_option', {'sessionId': self.sid, 'configId': self.conf, 'value': want})
                else: self.call('session/set_model', {'sessionId': self.sid, 'modelId': want})
            except Failed as e:
                raise Failed(f'{self.info["label"]} did not accept the model {model_name(self.aid, want)}. Choose another one. It said: {e}', e.kind or 'down', e.until)
            self.at = want
            if self.aid == 'agent:opencode' and FREE.match(want) and not any(k.match(want) for k in FREE_KEPT_PRIVATE):
                self.emit({'type': 'notice', 'text': f'{model_name(self.aid, want)} is a free model that may keep what you send, also to improve the model. Do not send anything private.'})
            self.paid(want)
        self.using = model_name(self.aid, self.at)

    def paid(self, model):
        if model and self.info.get('ours') and not re.search(self.info['ours'], model, re.I):
            self.emit({'type': 'notice', 'text': f'{self.info["label"]} is set to {model_name(self.aid, model)}, which may be paid per use instead of from your plan. You can choose another model in the model menu.'})

    def _turn(self, text):
        if self.proc is None: self.boot()
        self.words = ''
        if self.sid is None and not self.stop.is_set():
            base = {'cwd': self.workspace, 'mcpServers': [], **({'_meta': self.info['meta']} if self.info.get('meta') else {})}
            known = bool(self.session)
            if self.session:
                if not self.can_load: raise LostSession()
                self.quiet = True                       # it plays the old conversation back, which the window already shows
                try: r = self.call('session/load', {'sessionId': self.session, **base})
                except Failed as e:
                    if not e.kind: raise LostSession()
                    raise
                finally: self.quiet = False
                self.sid = self.session
            else:
                r = self.call('session/new', base)
                if r is None: return
                self.sid = self.session = r['sessionId']
            self.conf, self.at, _ = _choice(r or {}); self.base = (_known().get(self.aid, (0, {}))[1].get('default_id') if known else '') or self.at
            if self.aid == 'agent:opencode' and not self.choice(): self.at = self.base = self.free_model(r or {}) or self.at
            if not self.choice(): self.paid(self.at)
        if not self.stop.is_set(): self.pick_model()
        r = self.call('session/prompt', {'sessionId': self.sid, 'prompt': [{'type': 'text', 'text': text}]}, wait=86400)
        if r is None:
            if self.sid: self.tell('session/cancel', {'sessionId': self.sid}); time.sleep(.5)
            self.end(); return
        last = self.words.strip()                       # some report an error as an ordinary last line, and call the reply finished
        if len(last) < 400 and SAID.match(last): raise Failed(last, 'limit' if LIMIT.search(last) else 'signin' if SIGNIN.search(last) else 'down')
        if r.get('stopReason') == 'refusal': self.emit({'type': 'notice', 'text': f'{self.info["label"]} declined to answer this.'})
        elif r.get('stopReason') in ('max_tokens', 'max_turn_requests') and self.reg.keep_on: self.more = True
        elif r.get('stopReason') in ('max_tokens', 'max_turn_requests'): self.emit({'type': 'notice', 'text': f'{self.info["label"]} stopped at its length limit for one reply. Send "go on" to continue.'})

    def free_model(self, r):
        """on one of OpenCode's free models: the kind that keeps nothing, when OpenCode offers it. A model the person pays for is left alone"""
        o = next((x for x in r.get('configOptions') or [] if x.get('id') == 'model'), None); now = str((o or {}).get('currentValue') or '')
        if not FREE.match(now) or any(k.match(now) for k in FREE_KEPT_PRIVATE): return now
        have = [str(y.get('value') or '') for x in o.get('options') or [] for y in (x.get('options') or [x])]
        new = next((v for k in FREE_KEPT_PRIVATE for v in have if k.match(v)), None)
        if new:
            try: self.call('session/set_config_option', {'sessionId': self.sid, 'configId': 'model', 'value': new})
            except Failed: new = None
        short = lambda v: v.split('/')[1]
        self.emit({'type': 'notice', 'text': f'OpenCode is using its free model {short(new)}, because {short(now)} may keep what you send.' if new else
                   f'OpenCode is using its free model {short(now)}, which may keep what you send, also to improve the model. Do not send anything private.'})
        return new or now

    KIND = {'execute': 'run', 'read': 'read_file', 'edit': 'edit_file', 'delete': 'delete_file', 'search': 'search_files', 'fetch': 'fetch_url'}

    def names(self, u):
        name = self.KIND.get(u.get('kind'), str(u.get('title') or 'step')); raw = u.get('rawInput') if isinstance(u.get('rawInput'), dict) else {}
        locs = [l.get('path') for l in u.get('locations') or [] if l.get('path')] + [c.get('path') for c in u.get('content') or [] if c.get('type') == 'diff' and c.get('path')]
        if name == 'run': return name, {'command': str(raw.get('command') or raw.get('CommandLine') or u.get('title') or '')}
        if name in ('read_file', 'edit_file', 'delete_file'):
            one = len(set(locs)) == 1                    # KARG only allows an edit by itself when it knows the one file it is about
            return name, {'path': locs[0]} if one else {'files': sorted(set(locs)) or str(u.get('title') or '')}
        return name, raw or {'query': str(u.get('title') or '')}

    def got(self, m):
        k = m.get('method'); p = m.get('params') or {}
        if k == 'session/request_permission':
            c = {**self.calls.get((p.get('toolCall') or {}).get('toolCallId'), {}), **{a: b for a, b in (p.get('toolCall') or {}).items() if b is not None}}
            self.asked.add(c.get('toolCallId'))
            ok = self.allow(c.get('toolCallId') or f'ask{next(_ids)}', *self.names(c)); want = 'allow_once' if ok else 'reject_once'
            o = next((x for x in p.get('options') or [] if x.get('kind') == want), None)          # never "always": KARG keeps asking
            self.reply(m, {'outcome': {'outcome': 'selected', 'optionId': o['optionId']} if o else {'outcome': 'cancelled'}}); return
        if 'id' in m and k:                             # every question gets an answer, or the program waits for ever
            x = k.lstrip('_')
            if x == 'x.ai/exit_plan_mode': self.reply(m, {'outcome': 'approved' if self.allow(f'plan{next(_ids)}', 'start_the_plan', {'plan': str(p.get('plan') or p.get('planContent') or '')[:4000]}) else 'cancelled'})
            elif x == 'x.ai/ask_user_question': self.reply(m, {'outcome': 'cancelled'})
            else: self.reply(m, error='KARG does not do this')
            return
        if k != 'session/update' or self.quiet: return
        u = p.get('update') or {}; s = u.get('sessionUpdate')
        if s == 'agent_message_chunk': t = (u.get('content') or {}).get('text') or ''; self.words += t; self.say(t)
        elif s == 'usage_update': self.used = int(u.get('used') or self.used); self.m.max_ctx = int(u.get('size') or self.m.max_ctx)
        elif s == 'session_info_update':                # OpenCode waits by itself at a limit; the ranking goes on instead
            w = (u.get('_meta') or {}).get('opencode/retry') or {}; t = json.dumps(w)
            if w and LIMIT.search(t): raise Failed(str(w.get('message') or 'usage limit reached'), 'limit', when(w.get('nextRetryAt')))
        elif s in ('tool_call', 'tool_call_update'):
            i = u.get('toolCallId'); c = self.calls[i] = {**self.calls.get(i, {}), **{a: b for a, b in u.items() if b is not None}}
            self.words = ''; name, args = self.names(c)
            if s == 'tool_call': self.step(i, name, args)
            if c.get('status') in ('in_progress', 'completed') and i not in self.asked: self.unasked(i, name, args, c['status'])
            if c.get('status') in ('completed', 'failed'):
                t = '\n'.join((x.get('content') or {}).get('text', '') for x in c.get('content') or [] if x.get('type') == 'content'); self.step_end(i, c['status'] == 'completed', t or 'done')

    def unasked(self, i, name, args, status):
        """a step that runs without KARG having been asked, because of a rule in the company's own program"""
        if self.private(name, args):
            self.end(); raise Failed(f'{self.info["label"]} opened your saved AI history or KARG\'s own files without asking, so KARG stopped it.')
        if status == 'completed' and name in ('run', 'edit_file', 'delete_file') and not self.told:
            self.told = True; self.emit({'type': 'notice', 'text': f'{self.info["label"]} did this without asking, because of its own settings. KARG has no Undo for it.'})

    calls = {}


def make(aid, emit, workspace, log_path, reg):
    a = {'agent:claude': ClaudeAgent, 'agent:chatgpt': CodexAgent}.get(aid, AcpAgent)(aid, emit, workspace, log_path, reg)
    a.items = {}; a.calls = {}; a.asked = set()
    return a
