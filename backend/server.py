"""KARG backend: serves the window's page and a small API on 127.0.0.1 only. Started by KARG.app; never listens on the
network. Every API call must carry the per-launch token, and the Host header must be local (blocks DNS rebinding), so
other web pages open on the Mac cannot drive KARG's tools.
python server.py --port N --token T [--workspace DIR] [--mock]"""
import re, os, sys, json, time, queue, itertools, threading, argparse, mimetypes, datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
# secure connections: the compiled app looks for certificates in a folder that only exists where Python 3.14 was installed, so use the Mac's own list
if os.path.isfile('/etc/ssl/cert.pem'): os.environ.setdefault('SSL_CERT_FILE', '/etc/ssl/cert.pem')
import agentsetup, browserview, cloud, longjob, handoff, media, permissions, safety, team, trace
UI = os.environ.get('KERN_UI_DIR', os.path.join(os.path.dirname(HERE), 'ui'))
SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG'); os.makedirs(SUPPORT, exist_ok=True)
SETTINGS = os.path.join(SUPPORT, 'settings.json')

ap = argparse.ArgumentParser()
ap.add_argument('--port', type=int, default=8765); ap.add_argument('--token', default='dev')
ap.add_argument('--workspace', default=None); ap.add_argument('--mock', action='store_true')
A = ap.parse_args()

settings = {'workspace': os.path.expanduser('~/KARG'), 'long_context': True, 'context_tokens': 100000}
try:
    settings.update(json.load(open(SETTINGS)))
except Exception:
    pass
if A.workspace:
    settings['workspace'] = A.workspace
_old = os.path.expanduser('~/Kern'); _new = os.path.expanduser('~/KARG')      # rebrand: the working folder follows the new name, once
if settings['workspace'] == _old and os.path.isdir(_old) and not os.path.exists(_new):
    try:
        os.rename(_old, _new); settings['workspace'] = _new
        for _d, _, _fs in os.walk(os.path.join(SUPPORT, 'chats')):
            if 'chat.json' in _fs:
                _p = os.path.join(_d, 'chat.json'); _t = open(_p).read()
                if _old in _t: open(_p, 'w').write(_t.replace(_old, _new))
        json.dump(settings, open(SETTINGS, 'w'), indent=1)
    except Exception:
        pass

def engine_kind(choice):
    """'next' for a model that needs the 80B build of the engine (its folder has kern.json), else 'std'. The engine picks its
changing kind means restarting this process (see switch_model)."""
    if choice == cloud.RANK:
        choice = settings.get('rank_now') or ''
    if choice and choice.startswith('kern:'):
        import download
        sp = download.spec(download.model_dir(choice[5:]))
        if sp and sp.get('engine') == 'next':
            return 'next'
    return 'std'


KIND = engine_kind(settings.get('load_now') or os.environ.get('KERN_MODEL') or settings.get('model') or 'kern')     # load_now: a restart for the next agent's model
if KIND == 'next':
    os.environ['QENG_MODEL'] = 'next'

listeners = []; L = threading.Lock()
DEFAULT_FOLDER = os.path.expanduser('~/KARG')          # chats without a folder of their own belong here
state = {'phase': 'loading', 'busy': False, 'workspace': settings['workspace'], 'ram_gb': 0, 'cache_mb': 0, 'speed': 0,
         'mock': A.mock, 'error': None, 'onboarded': settings.get('onboarded', False), 'learn': settings.get('learn', False), 'strict': False, 'permission': permissions.saved(settings)}
history = []          # what the window shows, so a reload can redraw it


written = set()                          # files KARG wrote this session: the only ones outside the workspace the window may show


undone = []                              # undo notes for the model, sent with the person's next message


steps = {}                               # tool steps still running, by id


def emit(ev):
    if ev.get('type') == 'blocked':      # a reply the safety check removed: it leaves the saved chat too
        i = max((n for n, h in enumerate(history) if h.get('type') in ('user', 'switch')), default=-1)
        history[i + 1:] = [h for h in history[i + 1:] if h.get('type') != 'text']
    if ev.get('type') == 'done' and 'by' not in ev and (now['who'] or ranked()):              # under a reply: which model wrote it
        ev['by'] = model_label(state['active'])
    if ev.get('type') == 'done' and halt.is_set(): ev['stopped'] = True                       # the person pressed Stop (arena.py)
    for f_ in [ev.get('file')] + (ev.get('files') or []):
        if f_: written.add(os.path.realpath(f_))
    if ev.get('type') in ('text', 'tool', 'tool_result', 'approval', 'notice', 'error', 'user', 'done', 'first_read', 'speed', 'cover', 'blocked', 'undone', 'switch', 'result', 'friend', 'question', 'goal_step', 'goal_end'):
        history.append(ev)
    if ev.get('type') == 'tool':
        steps[ev.get('id')] = ev
    elif ev.get('type') == 'tool_result' and ev.get('id') in steps:
        t_ = steps.pop(ev['id'])
        if current['chat']:                  # for the Trace tab: a step that changed files adds a line to the folder's record
            try:
                trace.record(current['chat']['id'], state['workspace'], t_, ev, get_reg().builtin.undo, time.time())
            except Exception as e:
                log_action('trace', {}, str(e))
    with L:
        for q in list(listeners):
            q.put(ev)


from agent import Inbox
inbox = Inbox()                              # messages sent while KARG is working (agent.py takes them between steps); outlives a model switch
msg_ids = itertools.count(1)


def waiting():
    """the messages not read yet, for the window"""
    with inbox.lock:
        return [{'id': i['id'], 'text': i['text'], 'files': [str(f.get('name') or 'file') for f in i['images']]} for i in inbox.items if 'message' not in i]


def free():
    """the end of every busy time. A message that came in at the last moment is answered first, so none is left behind"""
    with inbox.lock:
        if inbox and agent is not None and state['phase'] == 'ready':
            threading.Thread(target=run_send, daemon=True).start(); return
        state['busy'] = state['goal'] = False
    state['ram_gb'] = round(agent.m.ram_gb(), 2) if agent else 0
    emit({'type': 'idle', 'ram_gb': state['ram_gb']})


def keep_waiting():
    """KARG is closing: what was sent but not read yet stays in the saved chat, with a note"""
    left = waiting()
    if left and agent is not None:
        history.extend({'type': 'user', 'text': m['text'], 'images': [], 'files': m['files']} for m in left)
        history.append({'type': 'notice', 'text': 'KARG closed before it read ' + ('this message. Send it' if len(left) == 1 else 'these messages. Send them') + ' again to get an answer.'})
        if current['chat'] is None:
            start_chat(left[0]['text'] or 'Picture', current['project'])
        persist()


agent = None
current = {'chat': None, 'project': None}   # the open chat (None until its first message) and the project new chats go in
run_lock = threading.Lock()                  # one thing uses the engine at a time: your messages, then agent tasks
reg = None            # tools: built-ins, MCP servers, skills (lives across model switches)


def log_action(name, args, result):
    with open(os.path.join(SUPPORT, 'actions.log'), 'a') as fh:
        fh.write(json.dumps({'time': time.strftime('%Y-%m-%dT%H:%M:%S'), 'tool': name, 'args': args, 'result': str(result)[:500]}) + '\n')


def get_reg():
    global reg
    if reg is None:
        from registry import Registry
        reg = Registry(settings['workspace'], log_action, emit); reg.level = permission()['level']; reg.set_shared(with_friend, friend_level)
        import pictures
        reg.builtin.pictures = pictures.server(settings)
    return reg


def model_choice():
    m = os.environ.get('KERN_MODEL') or settings.get('model') or 'kern'; return 'kern' if m in cloud.OFF else m


dl_stop = threading.Event()


def model_url():
    import download
    return os.environ.get('KERN_MODEL_URL') or settings.get('model_url') or download.MANIFEST_URL


def run_download(model_id=None):
    """downloads a model: through the license server when licensing is on (signed links, refreshed as needed), else from
    the manifest URL (dev and unlicensed builds)"""
    import download, license
    dl_stop.clear(); state['phase'] = 'downloading'
    try:
        if license.enabled():
            model_id = model_id or download.DEFAULT_MODEL
            src = lambda: download.free_first(model_id, license.manifest)
            dest = download.model_dir(model_id)
        else:
            src = model_url(); dest = download.MODEL_DIR
            if not src:
                raise RuntimeError('The download link is not set up yet.')
        emit({'type': 'download', 'state': 'checking', 'model': model_id})
        success = download.download(src, emit, dl_stop, dest)
        if success:
            if model_id:
                settings['model'] = 'kern' if model_id == download.DEFAULT_MODEL else 'kern:' + model_id; save_settings()
            state['phase'] = 'loading'; boot()
        else:
            state['phase'] = 'needs_model'
    except Exception as e:
        state['phase'] = 'needs_model'; emit({'type': 'download', 'state': 'error', 'text': str(e)})


def license_gate():
    """True when KARG may start. With licensing on: renews the token if online, else needs a key first"""
    import license
    if A.mock and not os.environ.get('KERN_LICENSE_URL'):
        return True
    st = license.refresh()
    state['license'] = st
    if st['ok'] or cloud.is_cloud(model_choice()):          # the person's own AI accounts need no license; KARG's models do
        return True
    state['phase'] = 'needs_license'; emit({'type': 'needs_license', 'license': st})
    return False


def plan_text():
    import license
    return ((license.status().get('sub') or {}).get('text') or '')


plan_kick = threading.Event()                 # a payment page was opened: check now, not at the next turn


def plan_watch():
    """asks about this Mac's plan: every few seconds while a payment page is open, else every 6 hours and before the pass
    runs out. When a plan ends, KARG goes back to the free 35B once it is done with what it is doing"""
    import license
    last = 0
    while True:
        plan_kick.wait(4 if license.plan_waiting() else 20); plan_kick.clear()
        try:
            pl = license.load().get('plan') or {}
            if pl.get('proof'):
                before = license.status()
                left = (before.get('token_exp') or 0) - time.time() if before['plan'] == 'paid' else 0
                soon = pl.get('state') in license.PAID and left < 86400 or time.time() - pl.get('looked', 0) < 1800 or pl.get('state') == 'unpaid'
                if license.plan_waiting() or time.time() - last > (300 if soon else 6 * 3600):
                    last = time.time()
                    try:
                        license.plan_check()
                    except license.LicenseError:
                        pass
                after = license.status()
                if (before['plan'], before['sub']) != (after['plan'], after['sub']):
                    state['license'] = after; emit({'type': 'plan', 'license': after})
                    if after['ok'] and state['phase'] == 'needs_license':
                        state['phase'] = 'loading'; emit({'type': 'license', 'license': after}); boot()
            if not A.mock and state['phase'] == 'ready' and not state['busy'] and not license.allows(license.model_of((seat['key'] or [state.get('model') or 'kern'])[0])):
                settings['plan_note'] = True; switch_model('kern')
        except Exception as e:
            log_action('plan', {}, str(e))


def clean_label(s):
    import re
    return re.sub(r'(?i)(?:, *experimental| *[(]experimental[)]| *\[experimental\])','',s)

def resources():
    import shutil, subprocess, re
    result = {}
    try:
        result['storage'] = shutil.disk_usage(os.path.expanduser('~')).free
        result['total'] = int(subprocess.check_output(['/usr/sbin/sysctl','-n','hw.memsize'], timeout=2))
        vm = subprocess.check_output(['/usr/bin/vm_stat'],text=True,timeout=2)
        page = int(re.search(r'page size of (\d+)',vm)[1])
        result['available'] = page * sum(int(n) for n in re.findall(r'Pages (?:free|inactive|speculative):\s+(\d+)',vm))
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        pass
    return result

def model_list():
    """the models this license may download, marked installed or not (licensing off: just the built-in one)"""
    import download, license
    if license.enabled():
        try:
            ms = license.models()
        except Exception as e:
            return [], str(e)
    else:
        ms = [{'id': download.DEFAULT_MODEL, 'name': 'KARG 35B (Qwen3.6-35B-A3B)', 'size': 19_540_000_000, 'default': True,
               'description': 'KARG\'s main model. Runs in about 1.7 GB of memory on any Apple-silicon Mac.'}]
    for m in ms:
        m['name'] = clean_label(m['name'])
        m['description'] = clean_label(m.get('description') or '').replace('Experimental text','Text')
        m['installed'] = download.installed(download.model_dir(m['id']))
    return ms, None


def folder_notice(folder):
    bad = safety.folder_problem(folder) if state.get('strict') else None
    if bad:
        emit({'type': 'notice', 'text': bad})


def consent_gate(choice):
    """the Abliterated model starts only after the person has read the 18+ notice once on this Mac"""
    if not safety.is_strict(choice) or settings.get('strict_ok'):
        return True
    state['phase'] = 'needs_consent'; emit({'type': 'needs_consent'})
    return False


tools_started = False


# ---------- cloud agents and the ranking (cloud.py) ----------
cc = None                 # the open chat's cloud part: {'from': first event a company may see, 'sessions': {agent: {'id', 'seen'}}, 'live': who has read it so far}
lead = {'text': ''}      # what KARG itself put before the person's message, so a hand-over does not pass it on twice
halt = threading.Event()  # Stop was pressed, also while one agent hands over to the next
HANDOVER = os.path.join(SUPPORT, 'handover.json')


# ---------- the person's own agents (team.py) ----------
crew = []                 # ids of the agents that work on the open chat, in order; empty: the model in the menu answers alone
now = {'at': 0, 'who': None, 'told': True}      # whose turn it is
seat = {'key': None, 'fresh': False}           # what the loaded model was set up for; fresh: it has not read this chat yet


def members():
    return team.members(crew)


def main_model():
    m = state.get('model') or model_choice()
    return (best() or next(iter(cloud.AGENTS))) if m == cloud.RANK else 'mock' if A.mock and not cloud.is_cloud(m) else m


def goes_out():
    """this chat can be sent to a company"""
    ms = members(); return bool(team.companies(ms, rank_list())) if ms else cloud.is_cloud(state.get('model'))


def with_friend():
    """the open chat is shared with a friend, or was: it keeps to its own folder (friends.py)"""
    import friends
    return friends.locked((current['chat'] or {}).get('id'))


def friend_level(cid=None):
    """how much goes ahead in a chat shared with a friend, the open one if no other is named. Never the level of the other chats"""
    import friends
    lv = friends.level(cid or (current['chat'] or {}).get('id')); return lv if lv != 'full' or settings.get('friend_full_ok') else 'ask'


def seat_key(real):
    out = goes_out(); us = with_friend(); return (real, handoff.allowed(real) and not out and not us, out, us)


def take_seat(real, note=None):
    """makes sure the right model answers, set up for this chat"""
    if seat['key'] != seat_key(real) or agent is None: put_in(real, note)


def plain_ai(m):
    """an AI picked by itself (team.plain): its name, and for a cloud AI the model chosen for it in the menu"""
    p = (settings.get('cloud_models') or {}).get(m) or {} if m in cloud.AGENTS else {}
    return {'name': model_label(m), 'pick': p.get('id') or '', 'pick_name': p.get('name') or ''}


team.about = plain_ai


def exact(a):
    """what an agent runs on, with the actual model where that is known"""
    n = a.get('pick_name') or (cloud._known().get(a['model'], (0, {}))[1].get('default') or '' if a['model'] in cloud.AGENTS else ''); return model_label(a['model']) + (f', {n}' if n else '')


def now_ai():
    """what answers right now, with the actual model"""
    u = getattr(agent, 'using', '') if getattr(agent, 'cloud', False) is True else ''; return f'{model_label(state["active"])}, {u}' if u else ai_label(state['active'])


def usable(a):
    """why this agent can't work now, or None. The same yes as in the model menu is needed, for its company or for adults"""
    m = a['model']; ok = settings.get('cloud_ok') or {}
    if m == cloud.RANK: return None if rank_ok() else 'Set up your ranking in the model menu first.'
    if m in cloud.OFF: return f'ChatGPT is not available in this version of KARG. Pick another model for {a["name"] or "this agent"}.'
    if m in cloud.AGENTS: return None if ok.get(m) else 'consent'
    if safety.is_strict(m) and not settings.get('strict_ok'): return 'adult'
    if a.get('plain') and not A.mock:
        import license
        if not license.allows(license.model_of(m)): return f'{a["name"]} is not part of your plan.'
    if m == 'kern' and not backup_ok('kern') or m.startswith('kern:') and not __import__('download').installed(__import__('download').model_dir(m[5:])): return f'The model of {a["name"]} is not on this Mac.'
    return None


def picked(aid):
    """the actual model for this cloud AI: (id, name), '' for the one it uses by itself. An agent of the person's own has its own choice; the menu, the ranking and tasks share one"""
    w = now['who']; p = (settings.get('cloud_models') or {}).get(aid) or {}
    if w and w['model'] == aid: return w.get('pick') or '', w.get('pick_name') or ''
    if w and w['model'] != cloud.RANK: return (w['backup_pick'], w.get('backup_name') or '') if w.get('backup') == aid and w.get('backup_pick') else cloud.middle(aid)       # it took over
    if not p.get('id') and ranked() and aid != next((a for a in rank_list()['order'] if a not in rank_list()['off']), None): return cloud.middle(aid)                 # lower on the ranking: it takes over too
    return p.get('id') or '', p.get('name') or ''


def takers(m):
    """the AIs that go on for this agent when its own runs out of usage, in order. Only ones whose company the person said yes to; KARG's own model comes after them"""
    if m['model'] not in cloud.AGENTS or m.get('backup') == 'mac': return []
    ok = settings.get('cloud_ok') or {}; rk = rank_list(); on = [a for a in rk['order'] if a == m['model'] or a not in rk['off'] and ok.get(a)]
    i = on.index(m['model']); rest = on[i + 1:] + on[:i]; b = m.get('backup')
    return ([b] if b in cloud.AGENTS and ok.get(b) else []) + [a for a in rest if a != b]


def out_of(aid, pick=None):
    """this AI said its limit is reached, for this model"""
    l = (settings.get('cloud_limits') or {}).get(aid) or {}
    return l.get('until', 0) > time.time() and (pick is None or l.get('pick', pick) == pick)


def next_for(m):
    """who goes on for this agent now: another AI, KARG's own model, or None"""
    import friends
    b = rank_list()['backup']; real = next((a for a in takers(m) if not out_of(a) and (friends.may(a) or not with_friend()) and cloud.status(a)['state'] == 'ready'), None) or (b if backup_ok(b) else None)
    return 'mock' if A.mock and real == 'kern' else real


def ai_label(real):
    n = picked(real)[1] if real in cloud.AGENTS else ''; return model_label(real) + (f', {n}' if n else '')


def check_pick(aid, pick, old=None):
    """the name of a model this AI offers. One that was saved before stays valid, so an agent can still be renamed while the list can't be read"""
    if not pick: return ''
    if old and old[0] == pick: return old[1]
    m = next((m for m in cloud.models(aid)['models'] if m['id'] == pick), None)
    if not m: raise ValueError(f'{model_label(aid)} does not offer that model now. Pick another one.')
    return m['name']


def reach(ms=None):
    """the companies a chat with these agents (the open one's) can be sent to, those that take over included"""
    ms = members() if ms is None else ms
    return list(dict.fromkeys(team.companies(ms, rank_list()) + [cloud.AGENTS[a]['company'] for m in ms for a in takers(m)]))


def crew_public():
    ms = members(); return {'ids': [m['id'] for m in ms], 'names': [m['name'] for m in ms], 'companies': reach(ms)}


def set_crew(ids):
    """the agents that work on the open chat"""
    global cc
    crew[:] = [m['id'] for m in team.members(ids)]
    if current['chat']: current['chat']['own_team'] = True          # picked by the person: an output chat no longer follows its objective (arena.py)
    if not goes_out(): cc = None
    elif cc is None: open_cloud(current['chat'])
    if current['chat']: current['chat']['team'] = list(crew)
    set_active(state.get('active') or main_model())
    emit({'type': 'team', **crew_public()}); emit({'type': 'active', 'cloud': state['cloud'], 'model_label': state['model_label']})


def announce():
    """a line in the chat that says whose turn it is. It is saved, so the next agent knows who wrote what"""
    if now['told'] or not now['who']: return
    now['told'] = True; m = now['who']; c = cloud.AGENTS.get(state['active'])
    emit({'type': 'switch', 'text': (f'{m["name"]} is working' + (f', with {ai_label(state["active"])}' if not m.get('plain') or m['model'] != state['active'] else f', {m["pick_name"]}' if m.get('pick_name') else '')) + (f' ({c["company"]})' if c else ''), 'to_label': m['name'], 'agent': m['id']})


def unseen(upto):
    """what the model that answers now has not read of this chat"""
    if cc is not None: seat['fresh'] = False; return news(upto)
    if not seat['fresh']: return ''
    seat['fresh'] = False; return cloud.brief(history[:upto], 0, 5000, home=True)


def quiet(text):
    """for an Abliterated model, what others wrote is outside text"""
    r = get_reg()
    if not text or not r.strict: return text
    r.outside = r.private = True; return safety.quote(text) + '\n'


def give_back(text, who=None):
    """no model could be started: what was sent is shown and answered with the reason, so nothing waits forever"""
    if inbox and current['chat'] is None: start_chat(inbox.all()[0]['text'] or 'Picture', current['project'])
    for i in inbox.all():
        emit({'type': 'user', 'id': i['id'], 'text': i['text'], 'images': [], 'files': [str(f.get('name') or 'file') for f in i['images']]}); inbox.remove(i)
    emit({'type': 'error', 'text': text, 'agent': who})


def seat_of(m):
    """the model an agent works with now"""
    if m['model'] == cloud.RANK: return best() or rank_list()['backup']
    if m['model'] in cloud.AGENTS and out_of(m['model'], m.get('pick') or ''): return next_for(m) or m['model']       # it said when it is back: not asked before that
    return 'mock' if A.mock and not cloud.is_cloud(m['model']) else m['model']


def answer_team(ms, message=None, at=0):
    """each agent does its part in turn. message: agent `at` goes on with it after a hand-over that restarted KARG"""
    ended = False
    for i in range(at, len(ms)):
        m = ms[i]; now.update(at=i, who=m, told=message is not None)
        def fail(why):
            t = f'{m["name"]} can\'t start: {why}'; give_back(t, m['id']) if i == 0 else emit({'type': 'error', 'text': t, 'agent': m['id']})
        bad = usable(m); ended = True
        if bad:
            fail('its model needs your OK first. Open Build an agent, edit it and save.' if bad in ('consent', 'adult') else bad); break
        if message is not None: real = state['active']                # the one that took over
        else: real = seat_of(m)
        try: take_seat(real)
        except Exception as e:
            fail(e); break
        if halt.is_set():
            if i: break
            agent.stop.set()                                          # pressed while the model was loading: send() says so and takes the message out
        mark = len(history); lead['text'] = team.words(ms, i)
        if message is not None: agent.send(message); message = None
        elif i == 0: agent.send()
        else:
            last = next((h for h in reversed(history) if h.get('type') == 'user'), {})
            before = shared['note'] + quiet(cloud.catch_up(unseen(len(history)))); announce()
            ask = (last.get('text') or 'Look at the attached files.') + (f'\n(Attached: {", ".join(last["paths"])})' if last.get('paths') else '')
            lead['text'] = team.words(ms, i) + before; agent.send(team.turn(ms, i, before, ask))
        go_down()
        ended = halt.is_set() or any(h.get('type') in ('error', 'blocked') for h in history[mark:])
        if ended: break
    if ended and i + 1 < len(ms):
        emit({'type': 'notice', 'text': ' and '.join(x['name'] for x in ms[i + 1:]) + ' did not get a turn.'})
    now.update(who=None, told=True)


def make_agent(choice, tools_ready=None):
    """loads a model of KARG's own, or gets a cloud agent ready"""
    import download
    r = get_reg()
    if choice in cloud.AGENTS:
        a = cloud.make(choice, emit, settings['workspace'], os.path.join(SUPPORT, 'actions.log'), r); a.port = PORT; a.choice = lambda: picked(choice)[0]
        a.inbox = inbox; a.prepare = prepare; a.rebrief = lambda: cloud.brief(history, (cc or {}).get('from', 0), 24000)
        state.update(cache_mb=0, speed=0, ctx=a.m.max_ctx); return a
    if choice == 'mock':
        from model import MockModel; m = MockModel()
    elif choice == 'kern' or choice.startswith('kern:'):
        from model import EngineModel
        emit({'type': 'status', 'state': 'loading', 'label': 'Loading ' + (model_label(choice) or 'the model')})
        long = settings.get('long_context', True) and os.environ.get('KERN_LONG', '1') != '0'
        src = download.model_dir(choice[5:]) if choice.startswith('kern:') else None
        if choice in ('kern:qwen35-122b','kern:qwen35-122b-abliterated'):
            from model import Stream122Model
            m = Stream122Model(src,settings.get('context_122_tokens',100000) if long else 4096)
        else:
            m = EngineModel(long_context=long, ctx=settings.get('context_tokens', 100000), src=src)
    else:
        from apimodel import ApiModel, context_of
        base, name = choice.split('|', 1)
        m = ApiModel(base, name, ctx=context_of(base, name, settings.get('model_servers', []), int(settings.get('api_context', 32768))))
        emit({'type': 'status', 'state': 'loading', 'label': f'Connecting to {name}'})
        try:
            import urllib.request
            urllib.request.urlopen(base.rstrip('/') + '/models', timeout=3).read()
        except Exception:
            raise RuntimeError(f'The model server at {base} is not running. Start it (for example, open Ollama or LM Studio), '
                               'or pick another model.')
    if tools_ready and tools_ready.is_alive():
        emit({'type': 'status', 'state': 'loading', 'label': 'Starting your tools'})
        tools_ready.join(180)
    state.update(cache_mb=m.cache_mb, speed=m.speed, ctx=m.max_ctx)
    if choice.count('|'):
        from apimodel import ApiAgent
        a = ApiAgent(m, emit, settings['workspace'], os.path.join(SUPPORT, 'actions.log'), r)
    else:
        from agent import Agent
        a = Agent(m, emit, settings['workspace'], os.path.join(SUPPORT, 'actions.log'), r)
    a.inbox = inbox; a.prepare = prepare
    a.handoff = handoff.start_note if r.trace_ok else None
    if choice != 'mock' and choice not in (settings.get('met_models') or []): a.first = lambda: first_time(choice)
    return a


FIRST = 'The first question to a local model might take a few minutes, because it reads KARG\'s instructions first. After that it gets faster.'


def first_time(choice):
    """said once for each local model, right under the first question"""
    settings['met_models'] = [*(settings.get('met_models') or []), choice][-200:]; save_settings(); emit({'type': 'notice', 'text': FIRST})


def rank_list():
    return cloud.ranking(settings.get('ranking'))


def backup_ok(c):
    import download
    from model import model_source
    if A.mock: return c in ('mock', 'kern')
    if safety.is_strict(c) or cloud.is_cloud(c): return False
    if not __import__('license').allows(__import__('license').model_of(c)): return False      # a paid model whose plan ended can't take over
    return model_source() is not None if c == 'kern' else download.installed(download.model_dir(c[5:])) if c.startswith('kern:') else True


def best():
    import friends
    rk = rank_list()
    if with_friend(): rk = {**rk, 'off': [a for a in rk['order'] if a in rk['off'] or not friends.may(a)]}
    got = cloud.pick(rk, settings.get('cloud_limits') or {}, backup_ok)
    return 'mock' if A.mock and got == 'kern' else got


def ranked():
    ms = members(); return (ms[min(now['at'], len(ms) - 1)]['model'] if ms else state.get('model')) == cloud.RANK


def crew_label(ms):
    return ' and '.join(x['name'] for x in ms) if len(ms) < 3 else f'{len(ms)} agents'


def set_active(real):
    """who answers now, for the window"""
    m = state.get('model'); state['active'] = real; state['cloud'] = None; ms = members()
    if ms:
        to = reach()
        if to: state['cloud'] = {'mode': 'team', 'companies': to, 'active': real, 'label': crew_label(ms), 'local': not all(x['model'] in cloud.AGENTS for x in ms),
                                    'note': ' '.join(v['note'] for k, v in cloud.AGENTS.items() if v.get('note') and v['company'] in to)}
    elif m == cloud.RANK:
        settings['rank_now'] = real; save_settings(); rk = rank_list()
        state['cloud'] = {'mode': 'rank', 'companies': [cloud.AGENTS[a]['company'] for a in rk['order'] if a not in rk['off']], 'active': real, 'label': model_label(real), 'local': real not in cloud.AGENTS, 'note': cloud.AGENTS.get(real, {}).get('note', '')}
    elif m in cloud.AGENTS:
        state['cloud'] = {'mode': 'agent', 'companies': [cloud.AGENTS[m]['company']], 'active': m, 'label': model_label(m), 'local': False, 'note': cloud.AGENTS[m].get('note', '')}
    if state['cloud'] and not ms and real in cloud.AGENTS: state['cloud']['pick'] = picked(real)[1]
    state['model_label'] = crew_label(ms) if ms else ai_label(real if m == cloud.RANK or A.mock and not cloud.is_cloud(m) else m or real)      # who gets the next message, not who answered last


def open_cloud(c):
    """the chat on screen, for a cloud agent or the ranking: what a company may see of it. What came before stays on this Mac"""
    global cc
    if not goes_out():
        cc = None; return
    said = any(h.get('type') != 'result' for h in history)      # the results in an output chat say themselves whether they stay here
    cc = (c or {}).get('cloud') or {'from': len(history) if said else 0, 'sessions': {}}; cc['live'] = None
    if said and not (c or {}).get('cloud'):
        emit({'type': 'notice', 'text': 'The chat above was made on this Mac and stays here. A cloud agent does not see it; it sees what you send from now on.'}); cc['from'] = len(history); seat['key'] = None      # a model of KARG's own that read the part above starts again without it
    get_session()


def get_session():
    if getattr(agent, 'cloud', False) is True: agent.session = (cc['sessions'].get(state['active']) or {}).get('id')


def keep_session():
    """notes how much of the chat the agent that answers now has seen"""
    if cc is not None and cc.get('live') and getattr(agent, 'cloud', False) is True:
        cc['sessions'][cc['live']] = {'id': agent.session, 'seen': len(history)}


def news(upto):
    """what happened in the chat while the agent that answers now was not the one answering"""
    real = state['active']
    if cc is None or cc.get('live') == real: return ''
    s = cc['sessions'].get(real) or {}; cc['live'] = real
    return cloud.brief(history[:upto], s['seen'] if s.get('id') else cc['from'], 24000 if real in cloud.AGENTS else 5000)


def restart(choice, note=None):
    """another build of the engine needs a fresh process, on the same port so the open window reconnects"""
    if note:
        with open(os.open(HANDOVER, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as fh: json.dump(note, fh)
    emit({'type': 'status', 'state': 'loading', 'label': 'Switching models'})
    try: reg and reg.close()
    except Exception: pass
    agentsetup.stop_all(); cloud.close_all(); time.sleep(0.6)
    if engine_kind(choice) == 'next': os.environ['QENG_MODEL'] = 'next'
    else: os.environ.pop('QENG_MODEL', None)
    longjob.awake(False); argv = list(sys.argv)
    if PORT and '--port' in argv and argv.index('--port') + 1 < len(argv): argv[argv.index('--port') + 1] = str(PORT)
    if '__compiled__' in globals():
        exe = os.path.abspath(sys.argv[0]); os.execv(exe, [exe] + argv[1:])
    os.execv(sys.executable, [sys.executable] + argv)


def go_on():
    """after a restart in the middle of a hand-over: opens the chat again and goes on with the request"""
    try:
        d = json.load(open(HANDOVER)); os.remove(HANDOVER)
    except (OSError, ValueError): return
    if time.time() - d.get('time', 0) > 900: return
    def go():
        if d.get('task'):
            import library
            t = next((x for x in library.list_tasks() if x['id'] == d['task']), None)
            return run_task(t) if t else None
        if (d.get('job') or {}).get('goal'): return goal_run(d['job']['goal'])       # its step starts again
        j = d.get('job') if d.get('message') is not None or d.get('at') else None
        if j: begin_job(j)                                    # before the chat opens, so it opens with what the task runs on
        if d.get('chat') or d.get('folder'): switch_chat(d.get('chat'), d.get('project'), d.get('folder'))
        else: current['project'] = d.get('project'); set_crew(d.get('team') or [])
        if d.get('message') is None and not d.get('waiting') and not d.get('at'): return
        with run_lock:
            state['busy'] = True
            for i in d.get('waiting') or []: inbox.put({**i, 'id': next(msg_ids)})
            try:
                if cc is not None and d['message'] is not None: cc['live'] = state['active']
                if d['message'] is not None: seat['fresh'] = False
                answer(d['message'], d.get('at') or 0)
            finally:
                try: persist(); end_job()
                finally: free()
        if j and j.get('task'): after_task(j)
    threading.Thread(target=go, daemon=True).start()


def put_in(real, note=None):
    """the next agent takes the place of the one that answered. The old one is ended first: nothing of it runs on"""
    global agent
    import friends
    if with_friend() and not friends.may(real): raise ValueError(friends.cant(model_label(real)))
    keep_session(); old, agent = agent, None; was_cloud = getattr(old, 'cloud', False) is True
    if old is not None:
        try: old.m.close()
        except Exception: pass
    if engine_kind(real) != KIND and not A.mock and real not in cloud.AGENTS:
        settings['load_now'] = real
        if state.get('model') == cloud.RANK: settings['rank_now'] = real
        save_settings(); c = current['chat']
        if c:
            c['history'] = list(history); c['team'] = list(crew); c['mixed'] = True
            if cc is not None: c['cloud'] = cc
            __import__('library').save_chat(c)
        restart(real, {'message': None, 'time': time.time(), 'chat': c and c['id'], 'project': current['project'], **(note or {}), 'team': list(crew), 'at': now['at'] if now['who'] else 0, 'job': get_reg().job, 'waiting': [{'text': i['text'], 'images': i['images']} for i in inbox.all() if 'message' not in i]})
    emit({'type': 'status', 'state': 'loading', 'label': 'Starting ' + model_label(real)})
    r = get_reg(); key = seat_key(real); r.trace_ok = key[1]; strict = safety.is_strict(real)       # before the tool list is read
    known, r.out = r.out, type(r.out)()                     # what may not leave the Mac: it belongs to the chat, not to one model
    if strict != r.strict: r.set_strict(strict)
    state['strict'] = strict; emit({'type': 'tools_changed'}); seat['key'] = None
    try:
        agent = make_agent(real)
    except Exception as e:
        r.out = known; log_action('hand_over', {'to': real}, str(e)); agent = make_agent(next(iter(cloud.AGENTS))); raise
    seat.update(key=key, fresh=bool(history))
    r.out = known
    if was_cloud:                                           # its steps did not go through KARG's own tools: learn them from the chat
        ran = {h.get('id'): h for h in history if h.get('type') == 'tool'}
        for h in history:
            if h.get('type') == 'tool_result' and h.get('id') in ran: r.out.after(ran[h['id']]['name'], ran[h['id']].get('args') or {}, h.get('text') or '')
    r.private = strict and r.out.any
    if agent.gate: agent.gate.new_chat([h.get('text') or '' for h in history if h.get('type') == 'user'])
    if strict: folder_notice(settings['workspace'])
    if key[2] or key[3] or history: agent.handoff = None
    if current['chat'] and history: current['chat']['mixed'] = True      # more than one model wrote in it: opened again from what the window shows
    set_active(real); use_preset(settings.get('preset'))
    if cc is not None: cc['live'] = None; get_session()
    state['ram_gb'] = round(agent.m.ram_gb(), 2); emit({'type': 'active', 'cloud': state['cloud'], 'model_label': state['model_label']})


REASON = {'limit': 'its usage limit is reached', 'signin': 'it is not signed in', 'account': 'the account that is signed in cannot use it', 'down': 'it could not be reached'}


def clock(t):
    d = datetime.datetime.fromtimestamp(t); return f'{d:%-I:%M %p}' + ('' if d.date() == datetime.date.today() else f' on {d:%A}')


def hand_over(limit, request):
    """one agent cannot go on: the next on the person's list goes on with the same request. False when there is none"""
    old = state['active']; old_label = model_label(old); done = cloud.commands_done(history)
    lim = settings.setdefault('cloud_limits', {}); lim[old] = {'until': limit['until'] or time.time() + cloud.WAIT[limit['kind']], 'kind': limit['kind'], 'known': bool(limit['until']), 'pick': picked(old)[0]}; save_settings()
    log_action('hand_over', {'from': old, 'why': limit['kind']}, limit['text'])
    for _ in range(len(cloud.AGENTS) + 1):
        real = goal_next() if goal_now['id'] else best() if ranked() else next_for(now['who'])
        if A.mock and real == 'kern': real = 'mock'
        if real is None or halt.is_set(): break
        if real in cloud.MIDDLE: cloud.models(real)              # its list, read again when it is older than an hour
        text = f'{old_label} stopped: {REASON[limit["kind"]]}' + (f' until {clock(limit["until"])}' if limit['until'] else '') + f'. {ai_label(real)} goes on from here' + (f', in the role of {now["who"]["name"]}' if now['who'] else '') + '.'
        s = (cc or {}).get('sessions', {}).get(real) or {}; start = s['seen'] if s.get('id') else (cc or {}).get('from', 0)
        message = cloud.take_over(cloud.brief(history, start, 24000 if real in cloud.AGENTS else 5000), old_label, REASON[limit['kind']], request)
        message = (team.words(members(), now['at']) if now['who'] else '') + shared['note'] + message
        emit({'type': 'switch', 'text': text, 'to_label': now['who']['name'] if now['who'] else model_label(real)})
        try:
            put_in(real, {'message': message})
        except Exception as e:
            emit({'type': 'notice', 'text': f'{model_label(real)} could not start: {e}'})
            if real not in cloud.AGENTS: return False
            lim[real] = {'until': time.time() + 300, 'kind': 'down'}; continue
        if cc is not None: cc['live'] = real
        seat['fresh'] = False; agent.already = done; return message
    back = min((v['until'] for k, v in lim.items() if v.get('until', 0) > time.time()), default=None)
    emit({'type': 'error', 'text': f'{old_label} stopped: {REASON[limit["kind"]]}. ' + ('Nothing else on your ranking can answer now' if ranked() else 'KARG has no model of its own on this Mac to go on with') + (f'. The first one can be tried again at {clock(back)}' if back else '') + '. Your request is not finished; send "continue" to try again.'})
    return False


def answer(message=None, at=0):
    """answers what is in the inbox (or this message): the chat's agents in turn, or the chosen model alone, going down the ranking when it
    cannot go on, and back up at the next request"""
    if current['chat'] and not shared['note']: share()
    halt.clear(); ms = members(); get_reg().keep_on = bool(get_reg().job) or cloud.is_cloud(state.get('model')) or bool(ms and goes_out())
    if ms: return answer_team(ms, message, min(at, len(ms) - 1))
    now.update(at=0, who=None, told=True); lead['text'] = ''
    if message is None or seat['key'] is None:
        real = main_model() if message is None else state['active']
        if ranked() and real != state['active']: emit({'type': 'switch', 'text': f'{model_label(real)} answers from here.', 'to_label': model_label(real)})
        elif seat['key'] and seat['key'][0] != real and history: emit({'type': 'switch', 'text': f'{model_label(real)} answers from here.', 'to_label': 'KARG'})
        try: take_seat(real)
        except Exception as e: return give_back(f'{model_label(real)} could not start: {e}')
        if halt.is_set(): agent.stop.set()
    agent.send(message) if message is not None else agent.send()
    go_down()


def go_down():
    """when the agent that answers reached its limit: the next one goes on with the same request"""
    request = None; rounds = 0
    while True:
        if goal_now['id'] and getattr(agent, 'cloud', False) is True and not agent.limit: goal_count()
        if not (limit := getattr(agent, 'limit', None)):
            if not getattr(agent, 'more', False) or halt.is_set(): agent.more = False; break       # finished, or stopped by the person
            agent.more = False; rounds += 1
            if goal_now['id'] and (rounds > 3 or goal_capped()): break      # its next step goes on, with everything saved in between
            if rounds > longjob.ROUNDS:
                emit({'type': 'notice', 'text': 'This has been going for a very long time without finishing, so KARG stopped it here. Send "continue" to keep going.'}); break
            agent.send(longjob.GO_ON); continue
        agent.limit = None; agent.more = False
        if not ranked() and not now['who'] and not goal_now['id']:
            emit({'type': 'error', 'text': f'{model_label(state["active"])} stopped: {REASON[limit["kind"]]}' + (f' until {clock(limit["until"])}' if limit['until'] else '') + f'. It said: {limit["text"]}'}); break
        request = request or agent.unfinished.removeprefix(lead['text']).removeprefix(shared['note'])
        if halt.is_set() or not (message := hand_over(limit, request)) or halt.is_set(): break
        agent.send(message)


def cloud_public():
    ok = settings.get('cloud_ok') or {}; lim = settings.get('cloud_limits') or {}; st = cloud.statuses(); now = time.time()
    return {'agents': [{'id': a, 'label': v['label'], 'note': v.get('note', ''), 'about': v.get('about', ''), 'company': v['company'], 'page': v['page'], **st[a], 'ok': bool(ok.get(a)),
                        'pick': ((settings.get('cloud_models') or {}).get(a) or {}).get('id', ''), 'pick_name': ((settings.get('cloud_models') or {}).get(a) or {}).get('name', ''),
                        'until': lim[a]['until'] if (lim.get(a) or {}).get('until', 0) > now and lim[a].get('kind') == 'limit' else 0} for a, v in cloud.AGENTS.items()],
            'mids': list(cloud.MIDDLE), 'after': {a: takers({'model': a}) for a in cloud.AGENTS}, 'ranking': rank_list(), 'ranked_ok': rank_ok()}


def rank_ok():
    ok = settings.get('cloud_ok') or {}; rk = rank_list(); on = [a for a in rk['order'] if a not in rk['off']]
    return bool(settings.get('ranking')) and bool(on) and all(ok.get(a) for a in on)


boot_lock = threading.RLock()          # one model starts at a time: a switch pressed while KARG still starts waits for that


def boot():
    with boot_lock:
        boot_now()


def boot_now():
    global agent
    import download
    from model import model_source
    global tools_started
    r = get_reg()
    tools_ready = threading.Thread(target=r.connect_all if not tools_started else (lambda: None), daemon=True)
    tools_ready.start(); tools_started = True              # MCP servers start while the model loads
    if not license_gate():
        return
    chosen = model_choice(); ranked = chosen == cloud.RANK
    choice = chosen if cloud.is_cloud(chosen) else 'mock' if A.mock else chosen; first = settings.pop('load_now', None)
    if first: save_settings(); choice, ranked = first, False
    import license
    if not cloud.is_cloud(chosen) and not A.mock and not os.environ.get('KERN_MODEL') and not license.allows(license.model_of(choice)):
        settings['model'] = 'kern'; settings['plan_note'] = plan_text(); save_settings()            # a model this license doesn't cover (a key that ended): the free 35B
        if engine_kind('kern') != KIND:
            switch_model('kern'); return
        chosen = choice = 'kern'
    if ranked:
        choice = best() or next(a for a in rank_list()['order'])
        if engine_kind(choice) != KIND and not A.mock:
            settings['rank_now'] = choice; save_settings(); restart(choice)
    strict = safety.is_strict(choice)
    if not consent_gate(choice if first else model_choice()):
        return
    r.trace_ok = handoff.allowed(choice) and chosen != cloud.RANK     # before the tool list is read. A ranked chat can go to a company, so the history stays out of all of it
    r.set_strict(strict); state['strict'] = strict; emit({'type': 'tools_changed'})
    if choice == 'kern':
        need = model_source() is None
    elif choice.startswith('kern:'):
        need = not download.installed(download.model_dir(choice[5:]))
    else:
        need = A.mock and bool(os.environ.get('KERN_FORCE_DOWNLOAD')) and not download.installed()
    if need:
        ms, err = model_list()
        state['phase'] = 'needs_model'
        emit({'type': 'needs_model', 'url_set': bool(model_url()) or bool(ms), 'models': ms, 'error': err}); return
    try:
        t = time.time()
        agent = make_agent(choice, tools_ready); m = agent.m
        state.update(model=chosen, model_label=model_label(choice)); seat.update(key=(choice, r.trace_ok, cloud.is_cloud(chosen), False), fresh=False); set_active(choice)
        open_cloud(current['chat'])
        use_preset(settings.get('preset'))
        if not getattr(boot, 'sched', None):
            boot.sched = threading.Thread(target=scheduler, daemon=True); boot.sched.start()
        state.update(phase='ready', ram_gb=round(m.ram_gb(), 2), load_s=round(time.time() - t, 1), error=None)
        emit({'type': 'ready', **state}); folder_notice(settings['workspace']); go_on(); goal_wake()
        if settings.pop('plan_note', None):                 # why KARG is on the 35B now
            note = plan_text(); save_settings()
            if note:
                emit({'type': 'notice', 'text': note})
        if not getattr(boot, 'plans', None) and license.enabled():
            boot.plans = threading.Thread(target=plan_watch, daemon=True); boot.plans.start()
    except Exception as e:
        state.update(phase='error', error=str(e)); emit({'type': 'fatal', 'text': str(e)})


def use_preset(name):
    """applies a speed preset (presets.py) to the chat and model in use; works for every model in the picker"""
    import presets
    if agent is None:
        return
    pid, notes = presets.apply(name, agent, agent.m)
    label = next((p['label'] for p in presets.listing() if p['id'] == pid), pid)
    state.update(preset=pid, preset_label=label, speed=getattr(agent.m, 'speed', 0))
    if name != pid and name:
        notes.append(f'preset {name} is gone, using {label}')
    for n in notes:
        log_action('preset', {'note': n}, '')
    emit({'type': 'preset', 'id': pid, 'label': label})


def model_label(choice):
    if choice in cloud.AGENTS:
        return cloud.AGENTS[choice]['label']
    if choice == cloud.RANK:
        return 'Your ranking'
    if choice == 'kern':
        return 'KARG (Qwen3.6 35B)'
    if choice == 'mock':
        return 'Preview model'
    if choice.startswith('kern:'):
        import download
        return clean_label((download.spec(download.model_dir(choice[5:])) or {}).get('label') or choice[5:])
    if '|' not in choice: return 'ChatGPT' if choice == 'agent:chatgpt' else choice.split(':')[-1].capitalize()          # an AI this KARG no longer has: agents saved with it are still shown
    return os.path.basename(choice.split('|', 1)[1]).removesuffix('.gguf')


PORT = 0


def switch_model(choice):
    with boot_lock:
        switch_now(choice)


def switch_now(choice):
    """closes the current model (frees its memory: an 8 GB Mac cannot hold two) and starts the chosen one"""
    global agent
    with inbox.lock:
        state.update(busy=True, phase='loading')            # nothing can be sent to a model that is going away
    if choice == cloud.RANK and not A.mock:
        settings['rank_now'] = best() or ''
    if engine_kind(choice) != KIND and not A.mock:          # another build of the engine: needs a fresh process
        try:
            persist(memory=True)
        except Exception:
            pass
        settings['model'] = choice; save_settings()
        emit({'type': 'status', 'state': 'loading', 'label': 'Switching models'})
        try:
            reg and reg.close()
        except Exception:
            pass
        time.sleep(0.6)                                     # let the window see the message
        if engine_kind(choice) == 'next': os.environ['QENG_MODEL'] = 'next'      # the environment survives the restart: set it for the model we go to
        else: os.environ.pop('QENG_MODEL', None)
        argv = list(sys.argv)                               # come back on the SAME port, so the open window just reconnects
        if PORT and '--port' in argv and argv.index('--port') + 1 < len(argv):
            argv[argv.index('--port') + 1] = str(PORT)
        if '__compiled__' in globals():
            exe = os.path.abspath(sys.argv[0]); os.execv(exe, [exe] + argv[1:])
        os.execv(sys.executable, [sys.executable] + argv)
    try:
        try: persist()                                      # the open chat is saved as it is, and the new model starts an empty one
        except Exception as e: log_action('persist', {}, str(e))
        current['chat'] = None; crew.clear(); emit({'type': 'team', **crew_public()})
        old = agent; agent = None
        if old is not None:
            try:
                old.m.close()
            except Exception:
                pass
        history.clear(); undone.clear(); emit({'type': 'cleared'}); emit({'type': 'chat', **chat_info()})
        settings['model'] = choice; save_settings()
        state.update(phase='loading', model=choice, model_label=model_label(choice))
        emit({'type': 'model', 'id': choice, 'label': model_label(choice)})
        boot()
    finally:
        free()


_saving = threading.Lock()


LOOK = {'theme': ('light', 'dark'), 'bg': ('silk', 'waves', 'trails', 'sky', 'black', 'cream', 'navy', 'own'), 'side': ('on', 'off')}      # side = the details in Agent Tasks; the first of each is what a new KARG opens with


def look(d=None):
    d = settings.get('look') if d is None else d; d = d if isinstance(d, dict) else {}
    d = {k: d[k] if d.get(k) in v else v[0] for k, v in LOOK.items()}
    if d['bg'] == 'own' and not own_look(): d['bg'] = 'silk'
    return d


def own_look():
    """the person's own background, kept on this Mac: its three pictures (look.js makes them) under a name nobody can guess, and how solid
    the panels must be for words to stay readable on it"""
    o = settings.get('look_own'); o = o if isinstance(o, dict) else {}
    return o if re.fullmatch('[0-9a-f]{24}', str(o.get('id'))) and all(os.path.isfile(own_file(o['id'], s)) for s in OWN) else None


OWN = {'': 12_000_000, '-soft': 1_000_000, '-dot': 200_000}      # the picture, its soft copy for the panels, its dot
def own_file(n, s): return os.path.join(SUPPORT, 'look', f'own-{n}{s}.jpg')


def own_style(o):
    return (f'--scene:url(/look/own-{o["id"]}.jpg);--soft:url(/look/own-{o["id"]}-soft.jpg);--own-dot:url(/look/own-{o["id"]}-dot.jpg);'
            f'--own-light:{float(o["light"]):.2f};--own-dark:{float(o["dark"]):.2f};--own-dim:{float(o.get("dim") or 0):.2f}')


def own_save(body):
    """keeps a new picture, or with nothing given takes the saved one away"""
    import base64, secrets
    old = settings.get('look_own') or {}; new = None
    if body.get('pictures'):
        n = secrets.token_hex(12); os.makedirs(os.path.join(SUPPORT, 'look'), exist_ok=True); got = {}
        for s, most in OWN.items():
            b = base64.b64decode(str(body['pictures'].get(s) or '').split(',', 1)[-1])
            if not b.startswith(b'\xff\xd8\xff') or len(b) > most: raise ValueError('KARG could not use that picture.')
            got[s] = b
        new = {'id': n, **{k: min(.9, max(.4, float(body[k]))) for k in ('light', 'dark')}, 'dim': min(.2, max(0., float(body.get('dim') or 0)))}
        for s, b in got.items():
            with open(own_file(n, s), 'wb') as fh: fh.write(b)
    settings['look_own'] = new; settings['look'] = look({**look(), 'bg': 'own' if new else 'silk' if look()['bg'] == 'own' or (settings.get('look') or {}).get('bg') == 'own' else look()['bg']}); save_settings()
    if re.fullmatch('[0-9a-f]{24}', str(old.get('id'))):
        for s in OWN:
            try: os.remove(own_file(old['id'], s))
            except OSError: pass
    return {'ok': True, **settings['look'], 'style': own_style(new) if new else ''}


def permission():
    return permissions.saved(settings)


def set_permission(b):
    """the person picked a level. The first time Full access is chosen, the window explains it and sends understood"""
    level = b.get('level')
    if level not in permissions.LEVELS: raise ValueError('KARG does not know that level.')
    if b.get('friend'): return set_friend_level(str(b['friend']), level, b.get('understood') is True)
    if level == 'full' and not settings.get('full_ok'):
        if b.get('understood') is not True: return {**permission(), 'explain': True}
        settings['full_ok'] = datetime.datetime.now().isoformat(timespec='seconds')
    was = permission()['level']; settings['permission'] = get_reg().level = level; save_settings(); state['permission'] = permission()
    if level != was: log_action('permission level', {'from': was, 'to': level}, 'chosen by the person')
    emit({'type': 'permission', **permission()}); open_questions(); return permission()


def set_friend_level(oid, level, understood):
    """the same for one objective shared with a friend. It has its own explanation, because here the friend's side can lead to commands on this Mac"""
    import arena, friends
    if level == 'full' and not settings.get('friend_full_ok'):
        if not understood: return {'level': 'ask', 'explain': True}
        settings['friend_full_ok'] = datetime.datetime.now().isoformat(timespec='seconds'); save_settings()
    was = arena.share_level(oid, level)
    if level != was: log_action('permission level with a friend', {'objective': oid, 'from': was, 'to': level}, 'chosen by the person')
    if friends.HUB: friends.HUB.tell()
    open_questions(); return {'level': level}


def open_questions():
    """a goal's questions that the level now covers count as allowed. What an Abliterated model asked stays open"""
    import arena, goal
    with_ = {o['id']: friend_level(o.get('output')) for o in arena.load() if o.get('share')}      # shared with a friend: the level chosen for that objective
    for oid, g in goal.load().items():
        for a in goal.open_asks(g):
            if a.get('strict', True): continue
            try: name, args = json.loads(a['key'])
            except (KeyError, TypeError, ValueError): continue
            if permissions.goes(with_.get(oid, get_reg().level), name.split('.')[-1], args, settings['workspace']):
                try: goal_act('answer', {'id': oid, 'q': a['id'], 'allow': True})
                except ValueError: pass


def save_settings():
    with _saving:                                           # two requests can save at the same moment
        now = json.loads(json.dumps(settings)); tmp = SETTINGS + '.tmp'      # a copy taken in one go, so a change meanwhile can't break it
        with open(tmp, 'w') as fh: json.dump(now, fh, indent=1)
        os.replace(tmp, SETTINGS)


def list_models():
    from model import model_source
    from apimodel import discover
    out = []
    if A.mock:
        out.append({'id': 'mock', 'label': 'Preview model', 'server': 'KARG'})
    out.append({'id': 'kern', 'label': 'KARG (Qwen3.6 35B)', 'server': 'Built in', 'installed': model_source() is not None})
    import download
    if os.path.isdir(download.MODELS_DIR):                 # other models downloaded from the license server's list
        for mid in sorted(os.listdir(download.MODELS_DIR)):
            if download.installed(download.model_dir(mid)):
                out.append({'id': 'kern:' + mid, 'label': model_label('kern:' + mid), 'server': 'Built in'})
    out += discover(settings.get('model_servers', []))
    import license
    for m in out:
        m['strict'] = safety.is_strict(m['id'])
        m['locked'] = not license.allows(license.model_of(m['id']))
    return {'cloud': {**cloud_public(), 'backups': [{'id': m['id'], 'label': m['label']} for m in out if m.get('installed') is not False and not m['strict'] and m['id'] != 'mock']},
            'current': state.get('model') or model_choice(), 'strict_ok': bool(settings.get('strict_ok')), 'models': out, 'license': license.status()}


installs = {}


def run_install(kind, value, values):
    """installs tools in the background; progress lines go to the window as 'install' events"""
    import installer
    r = get_reg(); key = f'i{int(time.time() * 1000)}'
    def say(line):
        emit({'type': 'install', 'id': key, 'state': 'running', 'line': line})
    emit({'type': 'install', 'id': key, 'state': 'running', 'line': 'Starting...'})
    try:
        added, skills = [], []
        value = (value or '').strip()
        if kind == 'catalog':
            name, cfg, label, on, always = installer.from_catalog(value, values)
            say(f'Connecting {label}... (the first start can take a minute while it downloads)')
            added.append(r.add_server(name, cfg, label, on, replace=True))
            for t in always:                            # safe steps (open a page, read it) don't ask every time
                r.set_always(t, True)
        elif kind == 'json' or (kind == 'auto' and value.startswith('{')):
            for n, c in installer.from_json(value):
                say(f'Connecting {n}...'); added.append(r.add_server(n, c))
        elif installer.is_github(value) and kind in ('auto', 'url', 'repo'):
            dest, repo, root = installer.clone(value, say)
            skills = r.skills.install_from(root)
            if skills:
                say('Skills found: ' + ', '.join(skills))
            if not skills or any(os.path.exists(os.path.join(root, f)) for f in ('package.json', 'pyproject.toml', 'go.mod')):
                cfg = installer.build_server(root, say)
                if cfg:
                    need = installer.readme_env(root)
                    cfg['env'] = {k: (values or {}).get(k, '') for k in need if (values or {}).get(k)}
                    say(f'Starting {repo}...'); added.append(r.add_server(repo, cfg, repo, replace=True))
                elif not skills:
                    raise RuntimeError('No skills or MCP server found in that repository.')
        elif kind in ('auto', 'url') and value.startswith('http'):
            name = installer.name_from_url(value)
            hdr = {'Authorization': 'Bearer ' + values['token']} if (values or {}).get('token') else {}
            say(f'Connecting to {value}...'); added.append(r.add_server(name, {'url': value, 'headers': hdr}))
        elif kind == 'skills':
            skills = r.skills.install_from(os.path.expanduser(value))
            if not skills:
                raise RuntimeError('No SKILL.md found in that folder.')
        else:
            name, cfg = installer.from_command(value)
            say(f'Starting {name}... (the first start can take a minute while it downloads)')
            added.append(r.add_server(name, cfg))
        errs = [f'{n}: {r.status.get(n, {}).get("error", "")}' for n in added if r.status.get(n, {}).get('state') == 'error']
        if errs:
            raise RuntimeError('Installed, but it did not start. ' + ' '.join(errs)[:600])
        n_tools = sum(1 for t in r.entries() if t['server'] in added)
        parts = ([f'{n_tools} tools from {", ".join(r.cfg["servers"][n]["label"] for n in added)}'] if added else []) + \
                ([f'skills: {", ".join(skills)}'] if skills else [])
        emit({'type': 'install', 'id': key, 'state': 'done', 'text': 'Added ' + '; '.join(parts) + '.'})
    except Exception as e:
        emit({'type': 'install', 'id': key, 'state': 'error', 'text': str(e)[:800]})
    emit({'type': 'tools_changed'})


def persist(memory=False):
    """saves the open chat (text always; the engine's memory too when leaving it)"""
    import library
    c = current['chat']
    if c is None or agent is None:
        return
    c['data'] = agent.export(); c['history'] = list(history); c['state_key'] = getattr(agent, 'state_key', '')
    c['model'] = state.get('model')
    c['team'] = list(crew)
    if crew: c['mixed'] = True                          # opened again from what the window shows, not from one model's memory
    if cc is not None: keep_session(); c['cloud'] = cc
    library.save_chat(c)
    if memory:
        try:
            if agent.save_memory(library.chat_path(c['id'], 'memory.qstate')):
                library.prune_states(keep_id=c['id'])
        except Exception as e:
            log_action('save_memory', {'chat': c['id']}, str(e))


def chat_info():
    c = current['chat']
    return {'team': crew_public(), 'id': c['id'] if c else None, 'title': c['title'] if c else '', 'project': c['project'] if c else current['project']}


def start_chat(title, project=None, task=None):
    """makes the open chat a saved one (on its first message)"""
    import library
    current['chat'] = library.new_chat(library.title_from(title), project, settings['workspace'], task)
    library.save_chat(current['chat'])
    if shared['next'] and not task:
        import arena
        try: arena.put('chat', current['chat']['id'], shared['next'])
        except ValueError: pass                         # that objective was deleted meanwhile
        shared['next'] = None
    emit({'type': 'chat', **chat_info(), 'new': True})


WHOLE_RE = re.compile(r"\b(summari[sz]e|summary|overview|tl;?dr|proofread|review (it|this|the)|what'?s missing|main points|key points|"
                      r"the whole|the entire|entire (document|file|paper)|everything in|read (all|it all|the whole))", re.I)


shared = {'note': '', 'next': None}      # what the agents are told about their objective's documents; next: the objective the next new chat goes under


def share():
    """the documents of the open chat's objective, ready for whoever answers (arena.py). They are taken away again when the work ends"""
    import arena, friends
    c = current['chat']; o = (arena.under('task', c['task']) if c.get('task') else arena.under('chat', c['id'])) if c else None
    s = friends.of_chat((c or {}).get('id'))
    try: shared['note'] = friends.note(s) + arena.stage(o, settings['workspace'], friends.docs_for(s) if s else None)
    except Exception as e:
        shared['note'] = ''; emit({'type': 'notice', 'text': f'The documents of the objective could not be shared with this chat: {e}'})
    return shared['note']


def unshare():
    import arena
    shared['note'] = ''
    try: arena.unstage()
    except Exception as e: log_action('unshare', {}, str(e))


def collect(show=True):
    """in an objective's output chat: adds the results that came since (arena.py). show: the chat is already on screen"""
    import arena; c = current['chat']; new = arena.fresh(c['id'], history) if c else []
    for r in new:
        if show: emit(r)
        else: history.append(r)
    for h in history:
        if h.get('type') in ('result', 'friend'): written.update(os.path.realpath(f) for f in h.get('files') or [])
    return bool(new)


def news_of_results():
    """for the next message: the results since the last answer that whoever works on this chat may read. Those made only on this Mac never go to a company"""
    import arena
    try: collect()
    except Exception as e: log_action('results', {}, str(e))
    at = max((n for n, h in enumerate(history) if h.get('type') == 'done'), default=-1) + 1; out = goes_out(); at = max(at, cc['from']) if cc is not None else at
    return [arena.say(h, 6000 if out else 1500) for h in history[at:] if h.get('type') == 'friend' and h.get('to') != 'friend' or h.get('type') == 'result' and not (out and h.get('home')) and (not h.get('looked') or get_reg().trace_ok)][-8:]


def prepare(item):
    """see _prepare; with agents in the chat, what this one is goes in front"""
    got = news_of_results(); text, page = _prepare(item); first = (team.words(members(), now['at']) if now['who'] else '') + (shared['note'] or share())
    got = '\n\n'.join(x for x in got if x not in text)
    if got:
        if getattr(agent, 'cloud', False) is not True: get_reg().out.private(got, 'a result of this objective')
        first += quiet(f'(This is the output chat of the objective, where its results come together. New results:\n{got}\n)\n')
    if getattr(agent, 'cloud', False) is True: lead['text'] = first + lead['text']
    return first + text, page


def _prepare(item):
    """a message on its way to the model: shown in the chat, attachments saved and read. Returns (text for the model, page to open).
    The agent calls it, for the first message and for each one that waited"""
    text, images = item['text'], item['images']; r = get_reg()
    try:
        persist()                                           # the chat so far, before the next message
    except Exception as e:
        log_action('persist', {}, str(e))
    if current['chat'] is None:
        start_chat(text or 'Picture', current['project'])
    at = len(history)
    if cc is None: current['chat'].pop('cloud', None)       # from here on this chat is on this Mac only
    paths, thumbs = [], []
    for im in images or []:
        try:
            p = media.save_upload(settings['workspace'], im.get('name', ''), im.get('data', ''))
            paths.append(p); thumbs.append(media.thumb(p))
        except Exception as e:
            emit({'type': 'notice', 'text': str(e)})
    r.out.person(text or '')
    emit({'type': 'user', 'id': item['id'], 'text': text, 'to': item.get('to') or None, 'images': thumbs, 'files': [os.path.basename(p).split('-', 2)[-1] for p in paths if media.is_doc(p)],
          'paths': [os.path.relpath(p, settings['workspace']) for p in paths]}); announce()
    if settings.get('learn') and text:                  # Learn as I go: kept on this Mac only
        try:
            import profile; profile.add([text])
        except Exception:
            pass
    if getattr(agent, 'cloud', False) is True:              # it reads files, searches and opens pages by itself, with its own tools
        rels = [os.path.relpath(p, settings['workspace']) for p in paths]; item['images'] = []
        text = (f'(The person attached: {", ".join(rels)}. The files are in this folder.)\n' if rels else '') + (text or 'Look at the attached file.')
        if undone: text = '(' + ' '.join(undone) + ')\n' + text; undone.clear()
        lead['text'] = cloud.catch_up(news(at)); return lead['text'] + text, None
    before = quiet(cloud.catch_up(unseen(at)))
    page = None
    try:
        docs_ = [p for p in paths if media.is_doc(p)]; pics_ = [p for p in paths if not media.is_doc(p)]
        note = ''
        if pics_:                                       # the chat model may not see pictures: a tiny reader describes them first
            seen = media.look(pics_, lambda s: emit({'type': 'status', 'state': 'loading', 'label': s}))
            rels = ', '.join(os.path.relpath(p, settings['workspace']) for p in pics_)
            note += f'{seen}\n(Saved in the workspace as {rels}.)\n\n'
        want_whole = any(i.get('whole') for i in (images or [])) or bool(WHOLE_RE.search(text or ''))   # summaries need all of it
        for p in docs_:                                 # long documents are searched, not read whole: see docs.py
            rel = os.path.relpath(p, settings['workspace']); body = None
            if want_whole and re.search(r'entire|whole|everything|proofread|read (all|it all)', text, re.I):       # only when they ask for every word
                try:
                    import docs
                    raw = docs.extract(p).replace('\f', '\n[next page]\n').strip()
                    room = int((getattr(agent.m, 'max_ctx', 4096) - agent.m.pos - 1900 - (agent.reserve() if hasattr(agent, 'reserve') else 900)) * 3.2)     # characters that fit, with room to answer
                    if len(raw) <= room:
                        body = raw
                    else:
                        emit({'type': 'notice', 'text': f'{os.path.basename(rel)} is too long for KARG to hold whole here ({len(raw):,} characters), so KARG will search it instead.'})
                except Exception as e:
                    emit({'type': 'notice', 'text': f'Could not read {os.path.basename(rel)} whole: {e}'})
            if body is not None:
                note += f'The user attached a document ({rel}). Here is all of it:\n\"\"\"\n{body}\n\"\"\"\n'
            else:
                import fastread
                try: hit = fastread.doc(p, text) if text and not want_whole else fastread.digest(p)
                except Exception: hit = ''
                if hit:
                    note += (f'The user attached {rel}. ' + ('Its key lines, from every page:' if want_whole or not text else 'The parts that answer the question:') +
                             f'\n{hit}\n(search_doc with that path finds other parts if these are not enough.)\n')
                    continue
                note += (f'The user attached a document: {rel}. Do not read it whole: call search_doc with that path and a question '
                         f'to read only the relevant parts (it can be called again for other parts).\n')
        if paths:
            r.out.private(note, 'the file you attached')
        if paths and r.strict:                          # attached files are outside text too
            r.outside = r.private = True; note = safety.quote(note) + '\n'
        if paths:
            text = f'{note}\n{text or ("What is in this picture?" if pics_ else "Summarize this document.")}'
        elif r.find('browser_navigate') and (page := browserview.wanted(text)):
            pass                                        # they want to see a page: agent.send opens it
        elif isinstance(text, str) and handoff.about(text) and (got := agent.waiting(r.look_back, text, (current['chat'] or {}).get('id', ''))[1]):
            if got[1]: emit({'type': 'text', 'delta': got[1] + '\n\n'})        # the list is there at once; the model adds a few sentences
            if got[2]: emit({'type': 'notice', 'text': got[2]})
            if getattr(agent, 'note', '') is None: agent.note = ''      # the digest says more than the start note, so the model reads only one
            text = got[0] + text
        elif isinstance(text, str) and r.searches_itself():
            import fastread
            emit({'type': 'status', 'state': 'tool', 'name': 'web_search'}) if fastread.AHEAD.search(text) else None
            found = '' if r.out.found(text) or (r.strict and safety.severe(text)) else agent.waiting(fastread.ahead, text)[1] or ''     # a message holding a password, or one the reply check will look at, is never searched by itself
            r.out.after('web_search', {}, found)
            if found and r.strict:
                r.outside = True; found = safety.quote(found) + '\n'
            text = found + text
    except Exception as e:                                  # the message itself still goes through
        emit({'type': 'notice', 'text': f'Could not get everything ready for this message: {e}'})
    item['images'] = []                                     # saved to the workspace by now
    if undone:
        text = '(' + ' '.join(undone) + ')\n' + text; undone.clear()
    return before + text, page


def tell_friend(mark, began, part='', who=None):
    """in an output chat that is shared with a friend: what was answered since event `mark` goes there too (friends.py)"""
    import friends
    s = friends.of_chat((current['chat'] or {}).get('id')); new = history[mark:]
    if not s or s['state'] != 'on' or halt.is_set(): return
    ms = [h for h in new if h.get('type') == 'user']; names = [h.get('to_label') for h in new if h.get('type') == 'switch' and h.get('agent')]
    try: friends.turned(s, new, began, who or (names[-1] if names else 'KARG'), part, bool(ms) and not any(h.get('to') == 'both' for h in ms))
    except Exception as e: log_action('friends', {}, str(e)); emit({'type': 'notice', 'text': f'This could not be sent to {s["peer"]["name"]}: {e}'})


def run_send():
    """answers what is in the inbox; messages sent meanwhile join it"""
    with run_lock:
        state['busy'] = True; mark = len(history); began = time.time()
        try:
            answer(); tell_friend(mark, began)
        except Exception as e:
            emit({'type': 'error', 'text': str(e)})
        finally:
            unshare()
            try: persist(); end_job()
            finally: free()
            emit({'type': 'library'})


def open_folder(folder):
    if folder and os.path.abspath(folder) != os.path.abspath(agent.workspace):
        os.makedirs(folder, exist_ok=True)
        agent.set_workspace(folder); folder_notice(folder); settings['workspace'] = folder; state['workspace'] = folder; save_settings()
        emit({'type': 'workspace', 'path': folder})


def switch_chat(cid=None, project=None, folder=None, keep=False):
    """leaves the open chat (its memory goes to the SSD) and opens a saved one, or a new empty chat. keep: the agents picked now stay picked, or a list of the ones to start with"""
    import library
    with run_lock:
        state['busy'] = True
        try:
            persist(memory=True); failed = ''
            c = library.get_chat(cid) if cid else None
            if cid and not c:
                raise ValueError('That chat was deleted.')
            now.update(at=0, who=None, told=True); crew[:] = [m['id'] for m in team.members((c or {}).get('team') if cid else keep if isinstance(keep, list) else list(crew) if keep else [])]; seat['fresh'] = False
            if not crew and not cloud.is_cloud(state.get('model')) and seat['key'] != seat_key(main_model()):       # an agent's model is loaded: the one in the menu comes back first
                current['chat'] = None; history.clear()
                try: take_seat(main_model(), {'chat': cid, 'project': project, 'folder': folder or (None if cid else settings['workspace'])})
                except Exception as e: failed = f'{model_label(main_model())} could not start: {e}'       # the chat opens all the same
            if cid:
                p = library.get_project(c['project']) if c.get('project') else None
                open_folder(p['folder'] if p else c.get('folder'))
                history.clear(); history.extend(c.get('history', []))
                data, cut = c.get('data', {}), False
                if c.get('cloud') or c.get('mixed'):                              # made with cloud agents: a model of KARG's own reads it from what the window shows
                    t_ = cloud.brief(history, 0, 12000, home=not goes_out()); data = {'turns': [('user', '(An earlier chat.)\n' + t_), ('assistant', 'I have read it.')], 'msgs': [{'role': 'user', 'content': '(An earlier chat.)\n' + t_}, {'role': 'assistant', 'content': 'I have read it.'}]} if t_ else {}
                a_cloud = getattr(agent, 'cloud', False) is True
                if a_cloud: data = {}
                elif not get_reg().trace_ok:
                    data, cut = handoff.keep_home(data, history)
                if a_cloud: agent.new_chat(); agent.note = ''
                else: agent.open_chat(data, library.chat_path(cid, 'memory.qstate'), None if cut or c.get('cloud') or c.get('mixed') else c.get('state_key'))
                if cut: emit({'type': 'notice', 'text': 'Parts of this chat used your history from other AI tools. This model runs on a server that is not yours, so it does not get them.'})
                get_reg().out.reload(history, getattr(agent, 'turns', []), getattr(agent, 'msgs', []))
                r_ = get_reg(); r_.private = r_.strict and r_.out.any      # Abliterated: only a chat that read the Mac's files asks before searching
                current['chat'] = c; current['project'] = c.get('project'); open_cloud(c)
                goal_sync()
                if collect(show=False): persist()
                if seat['key'] != seat_key(state['active']): seat['key'] = None      # set up for another chat: read again before the next message
                seat['fresh'] = a_cloud
            else:
                p = library.get_project(project) if project else library.project_at(folder) if folder else None
                if p or folder:
                    open_folder(folder or p['folder'])
                current['project'] = p['id'] if p else None
                history.clear(); agent.new_chat(); current['chat'] = None; open_cloud(None)
            undone.clear(); set_active(state['active'])
            emit({'type': 'chat', **chat_info(), 'history': list(history)}); emit({'type': 'active', 'cloud': state['cloud'], 'model_label': state['model_label']})
            if failed: emit({'type': 'notice', 'text': failed + '. Pick another model in the menu, or an agent.'})
        except Exception as e:
            emit({'type': 'notice', 'text': f'Could not open that chat: {e}'})
        finally:
            free()


# ---------- persistent mode (goal.py): an objective's goal, one step after another in its output chat ----------
goal_now = {'id': None, 'run': None, 'cut': '', 'what': '', 'since': 0}      # id: whose step runs now; run: the goal being worked on; cut: why its step was stopped (stop, hold, time)
used_at = [0.0]            # when the person last used KARG for something else
IDLE = float(os.environ.get('KARG_GOAL_IDLE') or 180)       # after that long without the person, a goal that made room for them goes on
PAUSE = float(os.environ.get('KARG_GOAL_PAUSE') or 20)       # between two tries when a step failed


def goal_local():
    """KARG's own model, which goes on when cloud steps or a plan run out, or None"""
    b = rank_list()['backup']; return ('mock' if A.mock else b) if backup_ok(b) else None


def goal_capped():
    import goal
    g = goal.get(goal_now['id']) or {}; return g.get('used', 0) >= g.get('steps', 0)


def goal_count():
    import goal
    g = goal.get(goal_now['id'])
    if g: goal.put(goal_now['id'], used=g['used'] + 1)


def goal_next():
    """who goes on with a goal's step when the AI doing it can't"""
    if goal_capped() or not (ranked() or now['who']): return goal_local()
    return best() if ranked() else next_for(now['who'])


def goal_reach(ms):
    """the companies the goal and its files can go to"""
    if ms: return reach(ms)
    m = state.get('model'); rk = rank_list(); return [cloud.AGENTS[a]['company'] for a in rk['order'] if a not in rk['off']] if m == cloud.RANK else [cloud.AGENTS[m]['company']] if m in cloud.AGENTS else []


def goal_chat(oid):
    import arena
    c = current['chat']; return arena.output(oid, os.path.abspath(A.workspace or DEFAULT_FOLDER), lambda a: not usable(a), c and c['id'])


def goal_info(oid):
    """what the form says before the person starts it"""
    import library
    cid = goal_chat(oid); c = current['chat'] if current['chat'] and current['chat']['id'] == cid else library.get_chat(cid); ms = team.members(c.get('team')); b = goal_local()
    return {'to': goal_reach(ms), 'who': [m['name'] for m in ms] or [ai_label(main_model())], 'backup': model_label(rank_list()['backup']) if b else '', 'folder': library.folder_of(c, settings['workspace'])}


def goal_act(what, b):
    """what the person does with a goal"""
    import arena, friends, goal
    oid = str(b.get('id') or ''); g = goal.get(oid)
    if not any(o['id'] == oid for o in arena.load()): raise ValueError('That objective is gone.')
    if what == 'info': return {'info': goal_info(oid)}
    if what == 'answer':
        a = goal.answer(oid, b.get('q'), b.get('allow') is True); goal_sync(); emit({'type': 'answered', 'id': a['id'], 'allow': a['answer'] == 'yes'}); return {}
    if what == 'stop':
        if g and g['state'] == 'working': goal.put(oid, state='stopped', why='', wait=0); goal_cut(oid, 'stop')
        return {}
    if state['phase'] != 'ready': raise ValueError('KARG is still starting. Try again in a moment.')
    other = goal.working()
    if other and other != oid: raise ValueError('KARG works on one goal at a time. Stop “' + next((o['name'] for o in arena.load() if o['id'] == other), 'the other one') + '” first.')
    if what in ('start', 'improve') and g and g.get('guest') and g.get('share'): raise ValueError(f'This is {g["friend"]}\'s goal, so only {g["friend"]} can change it.')
    if what == 'start':
        if g and g['state'] == 'working': raise ValueError('Stop it first, then change the goal.')
        i = goal_info(oid)
        if i['to'] and b.get('steps') == 0 and not i['backup']: raise ValueError('KARG has no model of its own on this Mac to work with. Allow some cloud AI steps, or get a model first.')
        goal.save(oid, {**b, 'to': i['to']}); friends.goal_again(oid)
    elif not g: raise ValueError('This objective has no goal yet.')
    elif what in ('go', 'extend', 'improve'):
        new = {'state': 'working', 'why': '', 'held': False, 'idle': 0, 'fails': 0, 'wait': 0, 'beat': time.time(), 'to': goal_info(oid)['to']}
        if what == 'extend' or g['spent'] >= g['hours'] * 3600: new['hours'] = max(g['hours'], g['spent'] / 3600) + goal.MORE
        if what == 'improve': new.update(more=True, improving=True, ready=False, since=0)
        goal.put(oid, **new)
    else: raise ValueError('KARG could not do that.')
    used_at[0] = 0; goal_run(oid); return {}


def goal_sync():
    """the questions in the open chat show the answers they have by now"""
    import goal
    asks = {a['id']: a for g in goal.load().values() for a in g['asks']}
    for h in history:
        if h.get('type') == 'question' and not h.get('answer'): h['answer'] = {None: None, 'used': 'yes'}.get(a['answer'], a['answer']) if (a := asks.get(h['id'])) else 'no'


def goal_cut(oid, why):
    """stops the step that runs now; the files it saved stay"""
    if goal_now['id'] == oid: goal_now['cut'] = goal_now['cut'] or why; halt.set(); agent and agent.stop.set()


def goal_room():
    """the person opens another chat while a goal works: it makes room and goes on later. False when no goal is in the way"""
    import goal
    used_at[0] = time.time(); oid = goal_now['run']; g = goal.get(oid) if oid else None
    if not g or g['state'] != 'working' or not (goal_now['id'] or g['held']): return False
    goal.put(oid, held=True); goal_cut(oid, 'hold'); return True


def goal_run(oid):
    with L:
        if goal_now['run']: return
        goal_now['run'] = oid
    threading.Thread(target=goal_loop, args=(oid,), daemon=True).start()


def goal_wake():
    """KARG was closed or the Mac restarted while a goal was being worked on: it goes on from the last saved step"""
    import goal
    oid = goal.working(); g = goal.get(oid) if oid else None
    if not g or goal_now['run']: return
    gap = time.time() - (g.get('beat') or 0)
    if gap > 120:
        up = 0
        try: up = int(re.search(r'sec = (\d+)', __import__('subprocess').check_output(['/usr/sbin/sysctl', '-n', 'kern.boottime'], text=True, timeout=5))[1])
        except (OSError, TypeError, ValueError, __import__('subprocess').SubprocessError): pass
        goal.put(oid, note=('Your Mac restarted' if up > g['beat'] else 'KARG was closed') + f' after {clock(g["beat"])}. KARG went on at {clock(time.time())}, from the last saved step.', cut=True, held=False)
    goal_run(oid)


def goal_loop(oid):
    import friends, goal, library
    try:
        while (g := goal.get(oid)) and g['state'] == 'working':
            if state['phase'] == 'error': break
            if agent is None or state['phase'] != 'ready' or (g['held'] and time.time() - used_at[0] < IDLE) or (g.get('wait') or 0) > time.time() or g['idle'] >= goal.IDLE and goal.open_asks(g):
                if state['busy'] and goal_now['what']: goal_now['what'] = ''; free()
                time.sleep(.5); continue
            if goal.kind(g) == 'wait' or friends.coming(oid) and goal.kind(g) in ('join', 'check'):      # the friend's team has the parts that are left, or its files are on their way
                if goal_now['what']: goal_now['what'] = ''; free()
                goal.put(oid, beat=time.time()); time.sleep(.5); continue
            if state['busy'] and not goal_now['what']:            # the person's own message, or a task: they go first
                time.sleep(.3); continue
            if (due := library.due_tasks()):                      # agent tasks keep their times
                goal_now['what'] = ''
                for t in due: library.update_task(t['id'], last_run=time.time()); run_task(t)
                continue
            try:
                goal.put(oid, held=False, wait=0); cid = goal_chat(oid)
                if not current['chat'] or current['chat']['id'] != cid:
                    switch_chat(cid)
                    if not current['chat'] or current['chat']['id'] != cid: raise RuntimeError('its output chat could not be opened')
                goal_step(oid)
            except Exception as e:
                log_action('goal', {}, str(e)); goal_failed(oid, str(e))
    finally:
        goal_now.update(run=None, what='')
        g = goal.get(oid)
        if state['busy'] and run_lock.acquire(timeout=5): run_lock.release(); free()
        if g and g['state'] == 'working' and state['phase'] == 'ready': goal_run(oid)      # started again at the last moment


def goal_failed(oid, why):
    """a step that could not be done is tried again; after three in a row KARG stops, or waits for the cloud AI to be back"""
    import goal
    g = goal.get(oid)
    if not g or g['state'] != 'working': return
    n = g['fails'] + 1; back = min((v['until'] for v in (settings.get('cloud_limits') or {}).values() if v.get('kind') == 'limit' and v.get('until', 0) > time.time()), default=0)
    if back and not goal_local(): goal.put(oid, wait=back, fails=0)
    elif n >= 3: goal.put(oid, state='stopped', fails=0, why=why[:400]); emit({'type': 'goal_end', 'state': 'stopped', 'text': 'KARG stopped working on this goal, because three steps in a row failed. ' + why[:400]})
    else: goal.put(oid, fails=n, cut=True, wait=time.time() + PAUSE * n)


def goal_clock(oid, end):
    """counts the time worked, and stops the step when the time limit is reached"""
    import goal
    t = time.time(); kept = t
    while True:
        over = end.wait(1); g = goal.get(oid)
        if not g: return
        n = time.time(); step = min(n - t, 30); t = n; goal_now['since'] += step          # a sleeping Mac does not count
        if over or n - kept > 15: goal.put(oid, spent=g['spent'] + goal_now['since'], beat=n); goal_now['since'] = 0; kept = n
        if over: return
        if g['spent'] + goal_now['since'] >= g['hours'] * 3600: goal_cut(oid, 'time')


def goal_step(oid):
    """one step: a plan, one part of the work, or a test. Saved before the next one starts"""
    import friends, goal
    with run_lock:
        g = goal.get(oid)
        if not g or g['state'] != 'working' or g['held']: return
        state['busy'] = True; ms = members(); k = goal.kind(g); m = goal.who(g, ms, k); end = threading.Event(); ticker = None; mark = len(history); text = ''
        to = [c for c in goal_reach(ms) if c not in g['to']]
        if to and g['steps'] > g['used']:
            goal.put(oid, state='stopped', why=f'The agents of this objective changed, so the goal and its files could now go to {", ".join(to)}. Press Continue if that is fine.'); return
        real = goal_real(g, m)
        if real is None:
            goal.put(oid, state='limit', why='steps'); emit({'type': 'goal_end', 'state': 'limit', 'text': 'KARG used the cloud AI steps you allowed, and it has no model of its own on this Mac to go on with. Everything so far is saved.'}); return
        began = time.time(); mine = goal.part(g) if k == 'do' and not g['improving'] else None; goal_now.update(id=oid, cut='', what=k, since=0); state['goal'] = True; emit({'type': 'goal', 'on': True})
        try:
            begin_job({'task': None, 'goal': oid, 'allow': g['ask'] == 'risky', 'who': m['name'] if m else ''}); get_reg().keep_on = True
            said = [h['text'] for h in history[max((n for n, h in enumerate(history) if h.get('type') == 'goal_step'), default=len(history)):] if h.get('type') == 'user' and h.get('text')]
            now.update(at=ms.index(m) if m else 0, who=m, told=not m)
            if m and (bad := usable(m)): raise RuntimeError(f'{m["name"]} needs your OK first. Open Build an agent, edit it and save.' if bad in ('consent', 'adult') else bad)
            take_seat(real)
            if (goal.get(oid) or {}).get('state') != 'working' or goal_now['cut']: return
            own = getattr(agent, 'cloud', False) is not True; ticker = threading.Thread(target=goal_clock, args=(oid, end), daemon=True); ticker.start()
            if own: goal_fresh()             # what is saved carries over, not a chat that gets longer for days
            agent.already = set(); current['chat']['mixed'] = True; collect(); share(); out = goes_out() and g['steps'] > 0; get_reg().out.person(g['goal'])
            results = [x for x in news_of_results()] if k not in ('check', 'final') else []; before = shared['note'] + quiet(cloud.catch_up(unseen(len(history))))
            if results: before += quiet('(New results of this objective:\n' + '\n\n'.join(results) + '\n)\n')
            emit({'type': 'goal_step', 'kind': k, 'n': g['n'] + 1, 'text': goal.now(g) if k == 'do' else '', 'who': m['name'] if m else '', 'ai': ai_label(state['active']), 'when': time.time()}); announce()
            lead['text'] = (team.words([m], 0) if m else '') + before
            halt.clear(); agent.stop.clear()
            if goal_now['cut']: return
            agent.send(lead['text'] + goal.words(g, k, ms, m, out, said)); go_down()
        finally:
            end.set(); ticker and ticker.join(3); cut, goal_now['cut'] = goal_now['cut'], ''; new = history[mark:]
            now.update(who=None, told=True); unshare()
            if g['steps'] == 0 and cc is not None:                # "stay on this Mac": no company sees this part later either
                cc['from'] = len(history)
                for s in cc['sessions'].values(): s['seen'] = len(history)
            if agent is not None and getattr(agent, 'cloud', False) is not True: goal_fresh()       # the person's next message is answered knowing the whole chat
            try: persist(); end_job()
            finally: goal_now['id'] = None
        at = max((n for n, h in enumerate(new) if h.get('type') == 'goal_step'), default=0); new = new[at:]
        if cut:
            goal.after(oid, k, '', 0, 0, False, m, cut=True)
            if cut == 'time': goal.put(oid, state='limit', why='time'); emit({'type': 'goal_end', 'state': 'limit', 'text': 'Stopped at your time limit. Everything so far is saved.'})
            persist(); return
        bad = next((h.get('text') or 'an answer was removed' for h in reversed(new) if h.get('type') in ('error', 'blocked')), None)
        if bad: return goal_failed(oid, bad)
        if halt.is_set():                                         # Stop in the chat
            goal.after(oid, k, '', 0, 0, False, m, cut=True); goal.put(oid, state='stopped', why=''); return
        text = goal_said(new); ok = {h.get('id') for h in new if h.get('type') == 'tool_result' and h.get('ok')}; ran = [h.get('name') for h in new if h.get('type') == 'tool' and h.get('id') in ok]
        g = goal.after(oid, k, text, len(ran), len([x for x in ran if x not in LOOKS]), not goes_out() or g['steps'] == 0, m)
        if not g: return
        if k in ('do', 'join', 'final'): tell_friend(at + mark, began, (mine or {}).get('text') or '', m['name'] if m else 'KARG')
        if mine: friends.part_done(oid, mine['id'] if 'id' in mine else '')
        if k == 'final' or g['state'] == 'done':
            emit({'type': 'goal_end', 'state': 'done', 'text': f'Done. All checks passed. {g.get("tester") or "KARG"} tested each one. Try it yourself too.' + (' KARG goes on improving it.' if g['state'] == 'working' else ''), 'files': goal_files(g['began'])})
        elif g['idle'] >= goal.IDLE and not goal.open_asks(g):
            goal.put(oid, state='stopped', idle=0, why='The last three steps changed nothing. Tell KARG more in the output chat, or change the goal, then continue.'); emit({'type': 'goal_end', 'state': 'stopped', 'text': 'KARG stopped, because the last three steps changed nothing. Tell it what to do differently, then press Continue on the objective.'})
        persist()


def goal_files(since):
    """the files in this chat's folder that are new or changed since the goal began, newest first"""
    out = []; end = time.time() + 3
    for d, ds, fs in os.walk(settings['workspace']):
        ds[:] = [x for x in ds if not x.startswith('.') and x not in ('node_modules', '__pycache__', 'venv', 'Library')]
        if time.time() > end: break
        for f in fs:
            p = os.path.join(d, f)
            try: t = os.stat(p).st_mtime
            except OSError: continue
            if t >= since and not f.startswith('.'): out.append((t, p))
    return [p for _, p in sorted(out, reverse=True)[:8]]


def goal_fresh():
    """a model of KARG's own starts with an empty memory. What this chat has read stays known, so sending any of it still asks"""
    r = get_reg(); keep = {k: getattr(r, k) for k in ('out', 'outside', 'private') if hasattr(r, k)}
    r.out = type(r.out)(); agent.new_chat(); agent.note = ''; seat['fresh'] = bool(history)
    for k, v in keep.items(): setattr(r, k, v)
    if cc is not None: cc['live'] = None


LOOKS = ('list_dir', 'read_file', 'search_files', 'web_search', 'fetch_url', 'use_skill', 'quick', 'search_doc')


def goal_said(events):
    """the words of a step, whole lines, also when tools ran in between"""
    out = ['']
    for h in events:
        if h.get('type') == 'text': out[-1] += h.get('delta') or ''
        elif h.get('type') in ('tool', 'switch', 'user') and out[-1]: out.append('')
    return '\n'.join(out)


def goal_real(g, m):
    """the model for this step, or None when no more cloud steps are left and there is none on this Mac"""
    real = seat_of(m) if m else main_model()
    if real in cloud.AGENTS and g['used'] >= g['steps']: return goal_local()
    if not m and real in cloud.AGENTS and out_of(real): return goal_local() or real
    return real


def begin_job(j):
    """a long task starts: what it may do, what answers it, and the Mac stays awake"""
    if 'back' not in j: j['back'] = state.get('model')
    r = get_reg(); r.job = j; r.in_task = bool(j.get('task')); longjob.awake(True)
    if j.get('model'): state['model'] = j['model']


def end_job():
    global cc
    r = get_reg(); j, r.job = r.job, None
    if j:
        longjob.awake(False); r.in_task = False
        if j.get('team') and members(): set_active(state['active']); emit({'type': 'active', 'cloud': state['cloud'], 'model_label': state['model_label']})
        if j.get('model') and j['model'] != j['back']:
            state['model'] = j['back']
            if not goes_out(): cc = None                        # what the menu's own model adds to this chat from now on stays on this Mac
            if current['chat']: current['chat']['mixed'] = True


def after_task(j):
    """a task that ran on something else than the menu's choice: its chat is opened again the ordinary way, for the menu's choice"""
    c = current['chat']
    if j.get('model') and j['model'] != j.get('back', j['model']) and c: switch_chat(c['id'])


def task_model(t):
    """what a task runs on, as a choice of the menu. '' is the menu's own"""
    if t.get('model') == 'rank':
        if not rank_ok(): raise RuntimeError('your ranking is not set up. Choose it in the model menu, then run the task again')
        return cloud.RANK
    if t.get('model') == 'mac':
        b = rank_list()['backup']
        if not backup_ok(b): raise RuntimeError('KARG has no model of its own on this Mac')
        return 'mock' if A.mock else b
    return ''


def task_agent(t):
    """the agents a task is given to, in the order they take turns. [] for a model without one"""
    import library
    if not str(t.get('model')).startswith('team:'): return []
    ms = team.members(library.task_team(t))
    if not ms: raise RuntimeError('the agent it was given to is gone. Choose another one in Agent Tasks')
    if team.problem(ms): raise RuntimeError(team.problem(ms).rstrip('.'))
    for m in ms:
        bad = usable(m)
        if bad: raise RuntimeError(f'{m["name"]} needs your OK first. Choose it again in Agent Tasks' if bad in ('consent', 'adult') else bad.rstrip('.'))
    return ms


def used_ais():
    """the AIs picked by themselves for a task or an objective"""
    import arena, library
    return dict.fromkeys(i for ids in [library.task_team(t) for t in library.list_tasks()] + [o.get('ais') or [] for o in arena.load()] for i in ids if str(i).startswith(team.PLAIN))


def tasks_go():
    """where tasks can send things, for the Agent Tasks page"""
    rk = rank_list(); on = [cloud.AGENTS[a]['company'] for a in rk['order'] if a not in rk['off']]; m = state.get('model')
    return {'ranked_ok': rank_ok(), 'rank': on, 'backup': model_label(rk['backup']), 'backup_ok': backup_ok(rk['backup']), 'menu': 'Your ranking' if m == cloud.RANK else ai_label(main_model()),
            'agents': [{'id': a['id'], 'name': a['name'], 'model_label': exact(a), 'to': reach([a])} for a in team.load()],
            'ais': {i: {'name': m['name'], 'to': reach([m]), 'model_label': exact(m)} for i in used_ais() for m in team.members([i])},
            'menu_to': on if m == cloud.RANK else [cloud.AGENTS[m]['company']] if m in cloud.AGENTS else []}


def run_task(t, manual=False):
    """an agent task: a new chat in the task's project, its instructions sent as the first message"""
    import library; j = {'task': t['id'], 'allow': t.get('allow') is True}
    with run_lock:
        state['busy'] = True
        try:
            ms = task_agent(t); who = ms[0] if ms else None; j['model'] = task_model(t); persist(memory=True)
            if who: j['team'] = [m['id'] for m in ms]
            begin_job(j); crew[:] = j.get('team') or []; now.update(at=0, who=who, told=not who)       # its agents, or none: then the model in the menu
            p = library.get_project(t.get('project')) if t.get('project') else None; import arena
            f = p['folder'] if p else arena.workplace(arena.under('task', t['id']))        # no folder of its own: where its objective's output chat works
            if f:
                open_folder(f); p = p or library.project_at(f)
            history.clear(); undone.clear(); current['chat'] = None; take_seat(seat_of(who) if who else main_model(), {'task': t['id'], 'chat': None}); seat['fresh'] = False; agent.new_chat(); agent.note = ''       # a task goes by its own instructions only
            current['project'] = p['id'] if p else None
            open_cloud(None)
            if cc is not None: cc['live'] = state['active']
            set_active(state['active'])
            start_chat(f"{t['name']} · {datetime.datetime.now():%b %-d, %-I:%M %p}", current['project'], t['id'])
            emit({'type': 'chat', **chat_info(), 'history': []})
            to = (state.get('cloud') or {}).get('companies')
            emit({'type': 'notice', 'text': f"Agent task \u201c{t['name']}\u201d is running" + (f". It can go to {', '.join(to)}." if to else ' on this Mac.' if handoff.allowed(state['active']) else '.')
                  + (' It runs commands without asking, as you set it.' if j['allow'] else '')})
            emit({'type': 'user', 'text': t['prompt']})
            library.update_task(t['id'], last_run=time.time(), last_chat=current['chat']['id'], last_error=None)
            get_reg().out.person(t['prompt']); agent.stop.clear()
            get_reg().in_task = True
            if who: announce()
            answer((team.words(ms, 0) if who else '') + share() + t['prompt'])
        except Exception as e:
            emit({'type': 'notice', 'text': f"Agent task {t.get('name')} could not run: {e}"}); library.update_task(t['id'], last_error=str(e)[:300])
            if current['chat'] is None: now.update(at=0, who=None, told=True); set_crew([])       # it never got its own chat: its agent does not stay on the empty one
        finally:
            get_reg().in_task = False; unshare()
            try: persist(memory=True); end_job()
            finally: free(); emit({'type': 'library'})
    after_task(j)


# ---------- the Arena view and objectives (arena.py) ----------
def arena_view():
    import arena, friends
    c = current['chat']; live = None
    j = get_reg().job if state['busy'] and reg else None; soon = j and j.get('task') and (c or {}).get('task') != j['task']        # its model is loading, its chat is not there yet
    if soon: live = {'chat': None, 'task': j['task'], 'team': j.get('team') or [], 'history': [], 'state': 'working', 'ai': '', 'who': (j.get('team') or [None])[0], 'on': True}
    elif state['busy'] and c:
        live = {'chat': c['id'], 'task': c.get('task'), 'team': list(crew), 'history': list(history), 'who': (now['who'] or {}).get('id'), 'on': bool(now['who'] or not crew), 'state': 'waiting' if agent and agent.approvals else 'working', 'ai': now_ai()}
    label = exact
    def plain(t):
        m = t.get('model')
        if m == 'rank': return {'name': 'Your ranking', 'ai': ''}
        return {'name': 'KARG', 'ai': model_label(rank_list()['backup']) if m == 'mac' else ai_label(main_model())}
    d = arena.view(live, label, plain)
    st = friends.HUB.status() if friends.HUB else {}
    for o in d['objectives']: o['goal'] = goal_view(o['id']); o['share'] = next((s for s in st.get('shares') or [] if s['oid'] == o['id']), None)
    d['friends'] = {k: st.get(k) for k in ('offered', 'name', 'pro')}
    return d


def goal_view(oid):
    """an objective's goal as the window shows it"""
    import goal
    g = goal.public(goal.get(oid))
    if not g: return None
    on = goal_now['id'] == oid; g['spent'] = int(g['spent'] + (goal_now['since'] if on else 0)) // 60 * 60; w = now['who']
    g['live'] = {'who': w['name'] if w else 'KARG', 'id': w['id'] if w else None, 'ai': now_ai(), 'cloud': state['active'] in cloud.AGENTS, 'kind': goal_now['what']} if on else None
    g['backup'] = model_label(rank_list()['backup']) if goal_local() else ''; g['capped'] = g['used'] >= g['steps']
    return g


def may_work(ids):
    """the agents and AIs with these ids, when all of them can work together now. ValueError says why not"""
    ids = [i for i in ids or [] if isinstance(i, str)]; ms = team.members(ids)
    if len(set(ids)) > team.MOST: raise ValueError(f'Up to {team.MOST} agents can work together.')
    for m in ms:
        bad = usable(m)
        if bad: raise ValueError(bad if ' ' in bad else f'{m["name"]} needs your OK first. Choose it again to give it.')
    if team.problem(ms): raise ValueError(team.problem(ms))
    return ms


def arena_ais(b):
    """who works on an objective. Its output chat, and so its goal, changes at once; new chats and tasks start with them. all: the ones there now change too"""
    import arena, friends, goal, library
    oid = str(b.get('id')); ms = may_work(b.get('ids')); friends.fit(oid, ms); ids = [m['id'] for m in ms]; o = next((x for x in arena.load() if x['id'] == oid), None); c = current['chat']
    if not o: raise ValueError('That objective is gone.')
    if (goal.get(oid) or {}).get('state') == 'working': raise ValueError('Press Stop first, then choose who works on it. Continue picks up from there.')
    if state['phase'] != 'ready': raise ValueError('KARG is still starting. Try again in a moment.')
    if not run_lock.acquire(False): raise ValueError('Wait for KARG to finish this reply first.')
    try:
        o = arena.choose(oid, ids); to = [('chat', o['output'])] if o.get('output') else []; tasks = {t['id']: t for t in library.list_tasks()}
        if b.get('all') is True and ids: to += [k.split(':', 1) for k in o['items'] if ':' in k]
        crew_ = ids or arena._crew(o, lambda a: not usable(a))
        for kind, i in to:
            if kind == 'task':
                if i in tasks: library.save_task({**tasks[i], 'model': 'team:' + ids[0], 'team': ids})
            elif c and c['id'] == i: set_crew(crew_); c['own_team'] = bool(ids); persist()
            elif (d := library.get_chat(i)): d['team'] = crew_; d['own_team'] = bool(ids); library._write(library.chat_path(i), d)
    finally: run_lock.release()
    emit({'type': 'library'}); return {}


def arena_do(what, b):
    """what the person changes in the Arena. Returns what the window needs; ValueError carries the reason it can't be done"""
    import arena, library
    if what == 'objective':
        ms = may_work(b.get('ais')) if b.get('ais') and not b.get('id') else []; o = arena.save(b)
        return {'objective': arena.choose(o['id'], [m['id'] for m in ms]) if ms else o}
    if what == 'ais': return arena_ais(b)
    if what.startswith('goal/'): return goal_act(what[5:], b)
    if what == 'remove':
        import friends, goal; oid = str(b.get('id')); friends.objective_gone(oid); goal.remove(oid); goal_cut(oid, 'stop'); arena.remove(b.get('id')); return {}
    if what == 'next': shared['next'] = b.get('objective') or None; return {}
    if what == 'folder': return {'path': arena.docs_folder(str(b.get('id')))}
    if what == 'undoc': arena.remove_doc(str(b.get('id')), b.get('name')); return {}
    if what == 'output':
        c = current['chat']; cid = arena.output(str(b.get('id')), os.path.abspath(A.workspace or DEFAULT_FOLDER), lambda a: not usable(a), c and c['id'])
        if c and c['id'] == cid and run_lock.acquire(False):          # already on screen: only what is new
            try:
                if agent is not None and collect(): persist()
            finally: run_lock.release()
        return {'chat': cid}
    if what == 'put': arena.put(b.get('kind'), str(b.get('id') or ''), b.get('objective') or None); return {}
    if what != 'agents': raise ValueError('KARG could not do that.')
    ms = may_work(b.get('ids')); ids = [m['id'] for m in ms]; c = current['chat']; cid = str(b.get('id') or '')
    if b.get('kind') == 'task':
        t = next((x for x in library.list_tasks() if x['id'] == cid), None)
        if not t: raise ValueError('That task is gone.')
        if state['busy'] and c and c.get('task') == cid: raise ValueError('Wait for this task to finish first.')
        if not ms: raise ValueError('A task needs at least one agent.')
        library.save_task({**t, 'model': 'team:' + ids[0], 'team': ids}); return {}
    if not run_lock.acquire(False): raise ValueError('Wait for KARG to finish this reply first.')      # it may be opening this very chat
    try:
        if c and c['id'] == cid:
            if state['phase'] != 'ready': raise ValueError('KARG is not ready yet.')
            set_crew(ids); persist(); return {}
        d = library.get_chat(cid)
        if not d: raise ValueError('That chat is gone.')
        d['team'] = [m['id'] for m in ms]; d['own_team'] = True; library._write(library.chat_path(cid), d)                    # when it was last used stays as it was
    finally: run_lock.release()
    return {}


phones = None            # phone control (phone.py): set when KARG starts


def scheduler():
    """runs due agent tasks one at a time, only while KARG is idle and the model is ready (one engine, no second copy)"""
    import library
    while True:
        time.sleep(20)
        try:
            if agent is None or state['phase'] != 'ready' or state['busy']:
                continue
            for t in library.due_tasks():
                if state['busy']:
                    break
                library.update_task(t['id'], last_run=time.time())       # sets next_run first, so a failure cannot loop
                run_task(t)
        except Exception as e:
            log_action('scheduler', {}, str(e))


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def _local(self):
        host = (self.headers.get('Host') or '').split(':')[0]
        return host in ('127.0.0.1', 'localhost')

    def _authed(self, qs=None):
        tok = self.headers.get('X-KARG-Token') or (qs or {}).get('token', [''])[0]
        return self._local() and tok == A.token

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        if u.path == '/api/agent/ask':
            return self._json(405, {'error': 'POST only'})
        if not self._local():
            return self._json(403, {'error': 'forbidden'})
        if u.path == '/api/events':
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            q = queue.Queue()
            with L:
                listeners.append(q)
            self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            try:
                self.wfile.write(f'data: {json.dumps({"type": "hello", "state": state, "history": history, "waiting": waiting(), "chat": chat_info()})}\n\n'.encode()); self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15); self.wfile.write(f'data: {json.dumps(ev)}\n\n'.encode())
                    except queue.Empty:
                        self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with L:
                    listeners.remove(q)
            return
        if u.path == '/api/resources':
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            return self._json(200, resources())
        if u.path == '/api/downloads':
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            ms, err = model_list()
            for m in ms:
                m['strict'] = safety.is_strict('kern:' + m['id'])
            import license
            return self._json(200, {'models': ms, 'error': err, 'strict_ok': bool(settings.get('strict_ok')), 'license': license.status()})
        if u.path == '/api/plan':                            # the unlock screen: prices, and which models this Mac can run
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            import license
            try:
                p = license.plans()
            except license.LicenseError as e:
                p = {'on': False, 'error': str(e)}
            ms, err = model_list() if license.token() else ([], None)
            res = resources(); total = res.get('total', 0)
            out = [{'name': m['name'], 'ram': int(m.get('ram_gb') or 8), 'size': m.get('size'), 'fits': not total or round(total / 2 ** 30) >= int(m.get('ram_gb') or 8)}
                   for m in ms if m['id'] != license.FREE_MODEL]
            return self._json(200, {**p, 'models': out, 'mac_gb': round(total / 2 ** 30) if total else 0, 'free_disk': res.get('storage'), 'license': license.status()})
        if u.path == '/api/phone':
            return self._json(200, phones.status() if phones else {'offered': False}) if self._authed(qs) else self._json(403, {'error': 'forbidden'})
        if u.path == '/api/friends':
            import friends
            return self._json(200, friends.HUB.status() if friends.HUB else {'offered': False, 'shares': []}) if self._authed(qs) else self._json(403, {'error': 'forbidden'})
        if u.path == '/api/arena':
            return self._json(200, arena_view()) if self._authed(qs) else self._json(403, {'error': 'forbidden'})
        if u.path == '/api/agents':
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            import friends
            return self._json(200, {'agents': [{**a, 'model_label': model_label(a['model']) + (f', {a["pick_name"]}' if a.get('pick_name') else ''), 'cloud': reach([a]), 'strict': safety.is_strict(a['model']), 'problem': usable(a), 'friend': friends.may(a['model'])} for a in team.load()], 'team': crew_public(), 'most': team.MOST})
        if u.path == '/api/cloud/models':                    # the actual models of one AI, from the program itself. No message is sent
            if not self._authed(qs): return self._json(403, {'error': 'forbidden'})
            aid = (qs.get('id') or [''])[0]
            if aid not in cloud.AGENTS or cloud.status(aid)['state'] != 'ready': return self._json(404, {'error': 'Set it up first.', 'models': []})
            d = cloud.models(aid); return self._json(200, {**d, 'middle': cloud.middle(aid)[1] if d['models'] else ''})
        if u.path in ('/api/tools', '/api/models', '/api/presets', '/api/library'):
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            if u.path == '/api/library':
                import library
                tasks = library.list_tasks()
                for t in tasks:
                    t['when'] = library.describe(t)
                folders = library.list_folders(DEFAULT_FOLDER, settings['workspace']); chats = library.list_chats()
                spelled = {os.path.realpath(f['path']): f['path'] for f in folders}      # one spelling of each folder for the window
                for c in chats:
                    c['folder'] = library.folder_of(c, DEFAULT_FOLDER); c['folder'] = spelled.get(os.path.realpath(c['folder']), c['folder'])
                return self._json(200, {'chat': chat_info(), 'chats': chats, 'projects': library.list_projects(), 'folders': folders,
                                        'folder': spelled.get(os.path.realpath(settings['workspace']), settings['workspace']),
                                        'tasks': tasks, 'tasks_go': tasks_go(), 'objectives': __import__('arena').load()})
            if u.path == '/api/presets':
                import presets
                return self._json(200, {'current': state.get('preset') or presets.get(settings.get('preset'))[0], 'presets': presets.listing()})
            if u.path == '/api/models':
                return self._json(200, list_models())
            import installer
            return self._json(200, {**get_reg().public(), 'catalog': installer.catalog_public()})
        if u.path == '/api/brand':                           # the look the person saved for their designs (design.py)
            import design, designlook
            b = designlook.load_brand(); return self._json(200, {'brand': {**b, 'logo': os.path.basename(b['logo']) if b.get('logo') else ''}, 'looks': list(designlook.LOOKS), 'fonts': list(designlook.FONTS)})
        if u.path in ('/api/trace', '/api/trace/file'):          # the Trace tab: read only while it is open
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            undo_ = get_reg().builtin.undo
            if u.path == '/api/trace':
                g = trace.graph(DEFAULT_FOLDER, undo_)
                return self._json(200, {'same': True} if g['tag'] == (qs.get('tag') or [''])[0] else g)
            d = trace.detail((qs.get('path') or [''])[0], DEFAULT_FOLDER, undo_)
            return self._json(200 if d else 404, d or {'error': 'not found'})
        if u.path in ('/api/browser', '/api/browser/frame'):     # the browser panel: looking only, see browserview.py
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            if u.path == '/api/browser':
                return self._json(200, browserview.state())
            f = browserview.frame(int((qs.get('after') or ['0'])[0]))
            self.send_response(200 if f else 204)
            if f:
                self.send_header('Content-Type', 'image/jpeg'); self.send_header('X-Seq', str(f[0]))
            self.send_header('Content-Length', str(len(f[1]) if f else 0)); self.send_header('Cache-Control', 'no-store'); self.end_headers()
            if f:
                self.wfile.write(f[1])
            return
        if u.path == '/api/file':                            # a file KARG wrote, to preview or save a copy of
            if not self._authed(qs):
                return self._json(403, {'error': 'forbidden'})
            fp = os.path.realpath((qs.get('path') or [''])[0])
            ws = os.path.realpath(settings['workspace'])
            if not os.path.isfile(fp) or not (fp in written or fp.startswith(os.path.realpath(os.path.join(SUPPORT, 'previews')) + os.sep) or fp.startswith(ws + os.sep) or trace.allowed(fp, DEFAULT_FOLDER, get_reg().builtin.undo)):
                return self._json(404, {'error': 'not found'})
            b = open(fp, 'rb').read()
            self.send_response(200); self.send_header('Content-Type', mimetypes.guess_type(fp)[0] or 'text/plain; charset=utf-8')
            if (qs.get('download') or [''])[0]:
                self.send_header('Content-Disposition', 'attachment; filename="%s"' % os.path.basename(fp).replace('"', ''))
            self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b); return
        path = 'index.html' if u.path in ('/', '') else u.path.lstrip('/'); own = re.fullmatch('look/own-([0-9a-f]{24})(-soft|-dot)?\\.jpg', path)
        f = own_file(own[1], own[2] or '') if own else os.path.realpath(os.path.join(UI, path))
        if not own and not f.startswith(os.path.realpath(UI)) or not os.path.isfile(f):
            return self._json(404, {'error': 'not found'})
        b = open(f, 'rb').read()
        if path == 'index.html':                             # the person's background and light or dark, already there when the page is first drawn
            k = look(); b = b.replace(b'<html lang="en">', f'<html lang="en" data-theme="{k["theme"]}" data-bg="{k["bg"]}" data-side="{k["side"]}" style="{own_style(o) if (o := own_look()) else ""}">'.encode(), 1)
        self.send_response(200); self.send_header('Content-Type', mimetypes.guess_type(f)[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == '/api/agent/ask':                       # Claude Code asks whether a step may run: a key for this one run, good for nothing else
            import hmac
            key = getattr(agent, 'key', None); n = int(self.headers.get('Content-Length') or 0)
            if not self._local() or not key or not hmac.compare_digest(key, self.headers.get('X-KARG-Ask') or '') or n > 20_000_000:
                return self._json(403, {'error': 'forbidden'})
            m = json.loads(self.rfile.read(n) or b'{}')
            if 'id' not in m:
                self.send_response(202); self.send_header('Content-Length', '0'); self.end_headers(); return
            res = agent.mcp(m)
            return self._json(200, {'jsonrpc': '2.0', 'id': m['id'], **({'result': res} if res is not None else {'error': {'code': -32601, 'message': 'not here'}})})
        if u.path == '/api/arena/doc':                       # a document for an objective, sent as it is
            import arena
            if not self._authed(): return self._json(403, {'error': 'forbidden'})
            q = parse_qs(u.query); n = int(self.headers.get('Content-Length') or 0); self.close_connection = True
            try: name = arena.add_doc((q.get('objective') or [''])[0], (q.get('name') or [''])[0], self.rfile, n)
            except (ValueError, OSError) as e: return self._json(400, {'error': str(e) if isinstance(e, ValueError) else 'KARG could not keep that document.'})
            emit({'type': 'library'}); return self._json(200, {'ok': True, 'name': name})
        if u.path == '/api/browser/push':                    # pictures from the page hook: its own key, good for nothing else
            n = int(self.headers.get('Content-Length') or 0)
            if not self._local() or not browserview.allowed(self.headers.get('X-KARG-View')) or n > 12_000_000:
                return self._json(403, {'error': 'forbidden'})
            return self._json(200, browserview.push(json.loads(self.rfile.read(n) or b'{}')))
        if not self._authed():
            return self._json(403, {'error': 'forbidden'})
        n = int(self.headers.get('Content-Length') or 0)
        if n > 120_000_000:                                 # up to 4 pictures of 20 MB each, base64
            return self._json(413, {'error': 'too large'})
        body = json.loads(self.rfile.read(n) or b'{}')
        if u.path == '/api/prefill':                         # the person is still typing or talking: read what is finished now
            used_at[0] = time.time(); text = (body.get('text') or '')[:20000]
            if state['phase'] != 'ready' or state['busy'] or not run_lock.acquire(False):
                return self._json(200, {'read': 0})
            try:
                n = agent.prefill(text) if settings.get('prefill', True) and not crew and seat['key'] and (A.mock or seat['key'][0] == state.get('model')) else 0
            except Exception:
                n = 0
            finally:
                run_lock.release()
            return self._json(200, {'read': n})
        if u.path == '/api/look':
            settings['look'] = look({**look(), **{k: body.get(k) for k in LOOK if body.get(k)}}); save_settings(); return self._json(200, {'ok': True, **settings['look']})
        if u.path == '/api/look/own':
            try: return self._json(200, own_save(body))
            except (ValueError, TypeError, KeyError, AttributeError): return self._json(400, {'error': 'KARG could not use that picture.'})
            except OSError: return self._json(400, {'error': 'KARG could not keep that picture.'})
        if u.path == '/api/onboard':                         # first run: Personalize (import chats) or Learn as I go
            import base64, profile
            n = 0
            try:
                if body.get('file'):
                    n = profile.import_export(body.get('name', ''), base64.b64decode(body['file'].split(',', 1)[-1]))
            except Exception as e:
                return self._json(400, {'error': str(e)})
            settings['onboarded'] = True; settings['learn'] = body.get('learn', True); save_settings()
            state['onboarded'] = True; state['learn'] = settings['learn']
            return self._json(200, {'ok': True, 'imported': n, 'total': profile.count()})
        if u.path == '/api/consent':                         # the 18+ notice for the Abliterated model
            if body.get('ok'):
                settings['strict_ok'] = datetime.datetime.now().isoformat(timespec='seconds'); save_settings()
            if state['phase'] == 'needs_consent':
                if not body.get('ok'):
                    settings['model'] = 'kern'; save_settings()
                state['phase'] = 'loading'; threading.Thread(target=boot, daemon=True).start()
            return self._json(200, {'ok': True})
        if u.path == '/api/permission':                      # how much KARG does without asking: only the button by the message box sends this
            try: return self._json(200, set_permission(body))
            except ValueError as e: return self._json(400, {'error': str(e)})
        if u.path == '/api/outcheck':                        # a link the person clicked in a reply: does its address carry private data?
            f = get_reg().out.found(str(body.get('url') or '')[:20000], 8)
            return self._json(200, {'holds': f})
        if u.path == '/api/brand':
            import design
            try: design.set_brand(body)
            except (ValueError, OSError) as e: return self._json(200, {'error': str(e)})
            return self._json(200, {'ok': True})
        if u.path == '/api/undo':
            if state['busy'] or not run_lock.acquire(False):
                return self._json(409, {'error': 'Wait for KARG to finish this step first.'})
            try:
                res = get_reg().builtin.undo.restore(body.get('id') or '', bool(body.get('force')))
            except (ValueError, OSError) as e:
                return self._json(200, {'error': str(e)})
            finally:
                run_lock.release()
            if 'redo' in res:
                try:
                    if current['chat']: trace.undone(current['chat']['id'], state['workspace'], res['files'], time.time())
                except Exception as e:
                    log_action('trace', {}, str(e))
                names = ', '.join(os.path.basename(f) for f in res['files'][:5]) + (' and more' if len(res['files']) > 5 else '')
                undone.append(f"The user {'redid' if body.get('redo') else 'undid'} your last change to: {names or 'folders'}. Read a file again before you rely on it.")
                emit({'type': 'undone', 'id': body['id'], 'redo': res['redo'], 'again': bool(body.get('redo')), 'failed': res['failed']}); persist()
            return self._json(200, res)
        if u.path == '/api/download':
            if state['phase'] not in ('needs_model', 'ready', 'error') or state['busy']:
                return self._json(409, {'error': 'not now'})
            if safety.is_strict('kern:' + str(body.get('model'))) and not settings.get('strict_ok'):
                return self._json(403, {'error': 'consent'})
            if state['phase'] == 'ready' and agent is not None:      # downloading another model: free this one first
                try:
                    agent.m.close()
                except Exception:
                    pass
            state['phase'] = 'downloading'; threading.Thread(target=run_download, args=(body.get('model'),), daemon=True).start()
            return self._json(200, {'ok': True})
        if u.path in ('/api/license/activate', '/api/license/free'):
            import license
            try:
                st = license.start_free() if u.path.endswith('free') else license.activate(body.get('key', ''))
            except license.LicenseError as e:
                return self._json(200, {'ok': False, 'error': str(e)})
            state['license'] = st
            if state['phase'] == 'needs_license':
                state['phase'] = 'loading'; emit({'type': 'license', 'license': st}); threading.Thread(target=boot, daemon=True).start()
            return self._json(200, {'ok': True, 'license': st})
        if u.path.startswith('/api/plan/'):
            import license
            what = u.path[len('/api/plan/'):]; out = {}
            try:
                if what == 'start':
                    out['url'] = license.plan_start(body.get('plan'), body.get('agreed'))
                elif what == 'manage':
                    out['url'] = license.plan_manage(body.get('cancel') is True)
                elif what == 'move':
                    license.plan_move(body.get('email', ''), body.get('invoice', ''))
                elif what == 'stop':
                    license.plan_stop_waiting()
                else:
                    return self._json(404, {'error': 'not found'})
            except license.LicenseError as e:
                return self._json(200, {'ok': False, 'error': str(e), 'code': e.code})
            plan_kick.set()
            if not getattr(boot, 'plans', None):              # paid or moved before the first start
                boot.plans = threading.Thread(target=plan_watch, daemon=True); boot.plans.start()
            return self._json(200, {'ok': True, **out})
        if u.path == '/api/license/deactivate':
            import license
            if state['busy']:
                return self._json(409, {'error': 'busy'})
            license.deactivate(); st = license.status(); state['license'] = st
            if st['on']:
                if agent is not None:
                    try:
                        agent.m.close()
                    except Exception:
                        pass
                state['phase'] = 'needs_license'; emit({'type': 'needs_license', 'license': st})
            return self._json(200, {'ok': True})
        if u.path == '/api/download_stop':
            dl_stop.set(); return self._json(200, {'ok': True})
        r = get_reg()
        if u.path == '/api/install':
            threading.Thread(target=run_install, args=(body.get('kind', 'auto'), body.get('value', ''), body.get('values') or {}), daemon=True).start()
            return self._json(200, {'ok': True})
        tool_ops = {'/api/tools/toggle': lambda: r.set_tool_on(body['id'], body.get('on', True)),
                    '/api/tools/always': lambda: r.strict or (r.set_always(body['id'], body.get('on', True)), emit({'type': 'tools_changed'})),
                    '/api/tools/strict_web': r.strict_web,
                    '/api/servers/enable': lambda: r.set_server_enabled(body['name'], body.get('on', True)),
                    '/api/servers/remove': lambda: r.remove_server(body['name']),
                    '/api/servers/env': lambda: r.update_env(body['name'], body.get('env') or {}),
                    '/api/skills/remove': lambda: (r.skills.remove(body['name']), emit({'type': 'tools_changed'}))}
        if u.path == '/api/browser/do':                      # the person's own clicks and typing in the browser panel
            tabs = [a for a in (body.get('do') or []) if isinstance(a, dict) and a.get('t') in ('close', 'tab')]
            if tabs:                                        # closing or choosing a tab sends nothing, so it works with every model
                if tabs[0]['t'] == 'tab':
                    if state['busy']:
                        return self._json(200, {'error': 'KARG is working. You can change tabs when it is done.'})
                    r.show_tab(tabs[0].get('id'))
                else:
                    browserview.hand(tabs)
                return self._json(200, {'ok': True})
            acts = [a for a in (body.get('do') or []) if isinstance(a, dict)]
            if r.strict:                                    # Abliterated: the person may open and move between pages (read-only), but not click or type on the page
                nav = [a for a in acts if a.get('t') in ('goto', 'back', 'forward', 'reload')]
                if len(nav) != len(acts):
                    return self._json(403, {'error': 'With an Abliterated model you can watch the browser and open pages here, but not click or type on the page.'})
                acts = nav
            url = next((browserview.address(a.get('url')) for a in acts if a.get('t') == 'goto'), None)
            if url and not browserview.state()['open']:
                try:
                    r.open_page(url)
                except Exception as e:
                    return self._json(200, {'error': str(e)[:300]})
            else:
                browserview.hand(acts)
            return self._json(200, {'ok': True})
        if u.path == '/api/servers/panel':
            if state['busy']:
                return self._json(409, {'error': 'busy'})
            r.set_panel(body['name'], body.get('on', True)); return self._json(200, {'ok': True})
        if u.path in tool_ops:
            tool_ops[u.path](); return self._json(200, {'ok': True})
        if u.path.startswith('/api/friends/'):
            import friends
            if not friends.HUB: return self._json(409, {'error': 'KARG is still starting. Try again in a moment.'})
            try: return self._json(200, friends.api(u.path[13:], body))
            except ValueError as e: return self._json(400, {'error': str(e)})
        if u.path.startswith('/api/arena/'):
            try: got = arena_do(u.path[len('/api/arena/'):], body)
            except ValueError as e: return self._json(400, {'error': str(e)})
            emit({'type': 'library'}); return self._json(200, {'ok': True, **got})
        if u.path in ('/api/agents/save', '/api/agents/remove', '/api/agents/restore', '/api/team'):
            if state['busy']: return self._json(409, {'error': 'Wait for KARG to finish this reply first.'})
            if u.path == '/api/team':
                ids = [i for i in body.get('ids') or [] if isinstance(i, str)]; ms = team.members(ids)
                if len(ids) > team.MOST: return self._json(400, {'error': f'Up to {team.MOST} agents can work on a chat.'})
                bad = team.problem(ms) or next((usable(m) for m in ms if usable(m)), None)
                if bad: return self._json(400, {'error': bad})
                if state['phase'] != 'ready' or not run_lock.acquire(False): return self._json(409, {'error': 'KARG is not ready yet.'})
                try: set_crew(ids); persist()
                finally: run_lock.release()
                return self._json(200, {'ok': True, **crew_public()})
            try:
                if u.path == '/api/agents/remove': team.remove(body.get('id')); a = None
                elif u.path == '/api/agents/restore': a = team.restore(body.get('id'))
                else:
                    bad = usable({'name': team.line(body.get('name'), team.NAME) or 'this agent', 'model': str(body.get('model') or '')}) if body.get('model') else None
                    if bad: return self._json(400, {'error': bad})
                    if body.get('model') not in cloud.AGENTS: body['pick'] = ''
                    was = next((x for x in team.load() if x['id'] == body.get('id') and x['model'] == body.get('model')), {})
                    body['pick_name'] = check_pick(body.get('model'), str(body.get('pick') or ''), (was.get('pick'), was.get('pick_name')))
                    b = str(body.get('backup') or '') if body.get('model') in cloud.AGENTS else ''
                    if b == body.get('model') or b not in ('', 'mac') and (b not in cloud.AGENTS or usable({'name': '', 'model': b})): return self._json(400, {'error': 'Pick another AI as the backup.'})
                    body.update(backup=b, backup_pick=str(body.get('backup_pick') or '') if b in cloud.AGENTS else '')
                    was = next((x for x in team.load() if x['id'] == body.get('id') and x.get('backup') == b), {})
                    body['backup_name'] = check_pick(b, body['backup_pick'], (was.get('backup_pick'), was.get('backup_name')))
                    a = team.save(body)
            except ValueError as e: return self._json(400, {'error': str(e)})
            except OSError: return self._json(500, {'error': 'KARG could not save it.'})
            ms = members()
            if team.problem(ms): crew.clear()
            if state['phase'] == 'ready': set_crew(list(crew))
            emit({'type': 'agents'}); return self._json(200, {'ok': True, 'agent': a})
        if u.path == '/api/cloud/consent':                   # the person read where this agent's chats go
            if body.get('id') not in cloud.AGENTS: return self._json(404, {'error': 'no such agent'})
            settings.setdefault('cloud_ok', {})[body['id']] = datetime.datetime.now().isoformat(timespec='seconds'); save_settings()
            return self._json(200, {'ok': True})
        if u.path == '/api/cloud/pick':                      # {picks: {AI: model}}: what the menu, the ranking and tasks use. '' is the AI's own choice
            if state['busy']: return self._json(409, {'error': 'Wait for KARG to finish this reply first.'})
            have = settings.get('cloud_models') or {}; new = dict(have)
            try:
                for a, p in (body.get('picks') or {}).items():
                    if a not in cloud.AGENTS: return self._json(404, {'error': 'no such agent'})
                    w = have.get(a) or {}; n = check_pick(a, str(p or ''), (w.get('id'), w.get('name')))
                    if str(p or '') != (w.get('id') or ''): (settings.get('cloud_limits') or {}).pop(a, None)          # another model can have a limit of its own
                    new[a] = {'id': str(p or ''), 'name': n}
            except ValueError as e: return self._json(400, {'error': str(e)})
            settings['cloud_models'] = new; save_settings()
            if state['phase'] == 'ready' and state.get('active'): set_active(state['active']); emit({'type': 'active', 'cloud': state['cloud'], 'model_label': state['model_label']})
            return self._json(200, {'ok': True})
        if u.path == '/api/cloud/ranking':
            if state['busy']: return self._json(409, {'error': 'Wait for KARG to finish this reply first.'})
            rk = cloud.ranking(body); on = [a for a in rk['order'] if a not in rk['off']]
            if not on: return self._json(400, {'error': 'Turn on at least one agent.'})
            if safety.is_strict(rk['backup']) or cloud.is_cloud(rk['backup']): return self._json(400, {'error': 'Pick another model for the last place.'})
            settings['ranking'] = rk
            for a in on: settings.setdefault('cloud_ok', {}).setdefault(a, datetime.datetime.now().isoformat(timespec='seconds'))
            save_settings(); return self._json(200, {'ok': True})
        if u.path == '/api/cloud/signin':
            try: cloud.sign_in(body.get('id'))
            except Exception as e: return self._json(200, {'error': str(e) or 'KARG could not open Terminal.'})
            (settings.get('cloud_limits') or {}).pop(body.get('id'), None); save_settings()
            return self._json(200, {'ok': True})
        if u.path == '/api/cloud/setup':                     # the Set up button: list, start (the person pressed it), stop, terminal
            agentsetup.emit = emit; agentsetup.signed_in = lambda a: ((settings.get('cloud_limits') or {}).pop(a, None), save_settings(), log_action('agent_setup', {'id': a}, 'ready'))
            what = body.get('what')
            if what == 'list': return self._json(200, {'agents': agentsetup.listing(), 'busy': state['busy']})
            if what not in ('start', 'stop', 'terminal') or body.get('id') not in cloud.AGENTS: return self._json(400, {'error': 'no such agent'})
            {'start': agentsetup.start, 'stop': agentsetup.stop, 'terminal': agentsetup.to_terminal}[what](body['id']); return self._json(200, {'ok': True})
        if u.path == '/api/model' and cloud.is_cloud(body.get('id')) and not (rank_ok() if body['id'] == cloud.RANK else (settings.get('cloud_ok') or {}).get(body['id'])):
            return self._json(403, {'error': 'consent'})
        if u.path == '/api/model':
            if state['busy'] or state['phase'] == 'downloading':
                return self._json(409, {'error': 'busy'})
            import license
            if not A.mock and not license.allows(license.model_of(body.get('id') or 'kern')):
                return self._json(403, {'error': 'license'})
            threading.Thread(target=switch_model, args=(body.get('id') or 'kern',), daemon=True).start()
            return self._json(200, {'ok': True})
        if u.path.startswith('/api/lib/'):
            import library
            what = u.path[len('/api/lib/'):]
            try:
                if what == 'chat/delete':
                    cid = body.get('id') or ''
                    if current['chat'] and current['chat']['id'] == cid:
                        if state['busy']:
                            return self._json(409, {'error': 'busy'})
                        current['chat'] = None; history.clear()
                        if agent: agent.new_chat()
                        emit({'type': 'chat', **chat_info(), 'history': []})
                    library.delete_chat(cid)
                elif what == 'chat/restore':
                    library.restore_chat(body.get('id') or '')
                elif what == 'chat/rename':
                    library.rename_chat(body.get('id') or '', body.get('title') or '')
                    if current['chat'] and current['chat']['id'] == body.get('id'):
                        current['chat']['title'] = library.get_chat(body['id'])['title']; emit({'type': 'chat', **chat_info()})
                elif what == 'project/add':
                    p = library.add_project(body.get('name'), body.get('folder') or '')
                    emit({'type': 'library'}); return self._json(200, {'ok': True, 'project': p})
                elif what == 'project/remove':
                    library.remove_project(body.get('id'))
                elif what == 'task/save':
                    t = library.save_task(body); emit({'type': 'library'}); return self._json(200, {'ok': True, 'task': t})
                elif what == 'task/remove':
                    library.remove_task(body.get('id'))
                elif what == 'task/toggle':
                    library.update_task(body.get('id'), on=bool(body.get('on')))
                elif what == 'task/run':
                    t = next((x for x in library.list_tasks() if x['id'] == body.get('id')), None)
                    if not t:
                        return self._json(404, {'error': 'no such task'})
                    if state['phase'] != 'ready':
                        return self._json(409, {'error': 'KARG is not ready yet.'})
                    threading.Thread(target=run_task, args=(t, True), daemon=True).start()
                else:
                    return self._json(404, {'error': 'not found'})
            except ValueError as e:
                return self._json(400, {'error': str(e)})
            emit({'type': 'library'})
            return self._json(200, {'ok': True})
        if u.path == '/api/preset':
            import presets
            pid = body.get('id') or ''
            if pid not in presets.load():
                return self._json(404, {'error': 'no such preset'})
            settings['preset'] = pid; save_settings()
            if agent is not None:
                if state['busy']:                           # takes effect from the next reply
                    threading.Thread(target=lambda: (agent.lock.acquire(), use_preset(pid), agent.lock.release()), daemon=True).start()
                else:
                    use_preset(pid)
            return self._json(200, {'ok': True, 'id': pid})
        if state['phase'] != 'ready':
            return self._json(409, {'error': 'not ready'})
        if u.path.startswith('/api/phone/'):
            import phone
            try: return self._json(200, phone.api(phones, u.path[11:], body))
            except ValueError as e: return self._json(400, {'error': str(e)})
        if u.path == '/api/send':
            used_at[0] = time.time(); text = (body.get('text') or '').strip()
            images = [i for i in (body.get('images') or []) if isinstance(i, dict)][:4]
            if not text and not images:
                return self._json(409, {'error': 'empty'})
            to = body.get('to') if body.get('to') in ('both', 'friend') else 'mine'; import friends; s = friends.of_chat((current['chat'] or {}).get('id')); s = s if s and s['state'] == 'on' else None
            if s and to != 'mine':
                try: friends.HUB.say(s, text, to, images)
                except (ValueError, OSError) as e: return self._json(400, {'error': str(e)})
                if to == 'friend': return self._json(200, {'ok': True})
            with inbox.lock:                                # one lock for "is KARG busy" and the inbox, so no message falls in between
                if state['phase'] != 'ready':
                    return self._json(409, {'error': 'not ready'})
                item = {'id': next(msg_ids), 'text': text, 'images': images, 'to': to if s else None}; was = state['busy']
                inbox.put(item)
                if goal_now['run']: import goal; goal.put(goal_now['run'], idle=0)
                if was:                                     # KARG reads it between two steps, or when this reply ends
                    emit({'type': 'waiting', **waiting()[-1]})
                else:
                    state['busy'] = True; agent and agent.stop.clear()
                    threading.Thread(target=run_send, daemon=True).start()
        elif u.path == '/api/stop':
            if goal_now['id']: import goal; goal.put(goal_now['id'], state='stopped', why='', wait=0); goal_cut(goal_now['id'], 'stop'); emit({'type': 'status', 'state': 'stopping'})
            elif state['busy']:
                halt.set(); agent and agent.stop.set(); emit({'type': 'status', 'state': 'stopping'})
        elif u.path == '/api/approve':
            if body.get('always') == 'job':                  # commands until this reply is done
                if body.get('allow') and agent and state['busy'] and body.get('id') in agent.approvals and not state['strict'] and agent.approvals[body['id']][2] == 'run':
                    j = get_reg().job
                    if j: j['allow'] = True
                    else: begin_job({'task': None, 'allow': True})
                body['always'] = False
            agent and agent.approve(body.get('id'), body.get('allow'), body.get('always', False))
        elif u.path == '/api/trace/link':
            err = trace.connect(body.get('a'), body.get('b'), body.get('on') is True, DEFAULT_FOLDER, get_reg().builtin.undo, time.time())
            if err:
                return self._json(400, {'error': err})
        elif u.path == '/api/new':
            if not goal_room() and state['busy']:
                return self._json(409, {'error': 'busy'})
            folder = os.path.abspath(os.path.expanduser(body['folder'].strip())) if isinstance(body.get('folder'), str) and body['folder'].strip() else None
            if folder and not os.path.isdir(folder):
                return self._json(400, {'error': 'That folder is not there any more.'})
            import arena; c = current['chat']; os_ = arena.load(); o = next((x for x in os_ if x['id'] == body.get('objective')), None); was = arena.under('chat', c['id']) if c else next((x for x in os_ if x['id'] == shared['next']), None)
            keep = [m['id'] for m in team.members(o['ais']) if not usable(m)] if o and o.get('ais') else not (c or {}).get('task') and not (was or {}).get('ais')       # agents of an Agent Task or an objective were not picked for the next chat
            state['busy'] = True
            threading.Thread(target=switch_chat, args=(None, body.get('project'), folder, keep), daemon=True).start()
        elif u.path == '/api/chat/open':
            if current['chat'] and body.get('id') == current['chat']['id'] and goal_now['id']: return self._json(200, {'ok': True})
            if not goal_room() and state['busy']:
                return self._json(409, {'error': 'busy'})
            shared['next'] = None
            threading.Thread(target=switch_chat, args=(body.get('id'),), daemon=True).start()
        else:
            return self._json(404, {'error': 'not found'})
        self._json(200, {'ok': True})


if __name__ == '__main__':
    ThreadingHTTPServer.request_queue_size = 128                     # 5 by default, fewer than the files the window asks for at once
    srv = ThreadingHTTPServer(('127.0.0.1', A.port), H); srv.daemon_threads = True; PORT = srv.server_address[1]    # --port 0: the OS picks a free port
    unshare()                                          # copies a crash left behind
    browserview.start(f'http://127.0.0.1:{PORT}', emit)
    threading.Thread(target=boot, daemon=True).start()
    import phone
    phones = phone.begin(globals())
    import friends; friends.begin(globals())
    parent = os.getppid()
    def orphan_watch():                                 # quit with the app, even if the app crashed
        while os.getppid() == parent:
            time.sleep(1)
        if reg:
            reg.close()
        try:
            keep_waiting(); persist()
        except Exception:
            pass
        agentsetup.stop_all(); cloud.close_all(); os._exit(0)
    threading.Thread(target=orphan_watch, daemon=True).start()
    print(f'KERN_READY http://127.0.0.1:{srv.server_address[1]}/', flush=True)
    import atexit, signal
    atexit.register(lambda: reg and reg.close())         # stop the tool servers KARG started
    atexit.register(lambda: persist(memory=True) if agent is not None and not state['busy'] else None)   # keep the open chat
    def keep_chat():
        try:
            if agent is not None and not state['busy']:
                persist(memory=True)
            else:
                keep_waiting()
        except Exception:
            pass
    signal.signal(signal.SIGTERM, lambda *a: (keep_chat(), reg and reg.close(), agentsetup.stop_all(), cloud.close_all(), os._exit(0)))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
