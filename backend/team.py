"""The person's own agents: a model, a name and one short line on what it does. In a chat the person picks which of them work on it;
they take turns in that order, each seeing what the ones before it did (server.py, answer_team). One model is in memory at a time.

An agent only adds words in front of the message. Permission prompts, Undo, the locked folder and the Abliterated checks stay those of
the model it uses. File: agents.json [{id, name, role, model, pick, pick_name}];
pick is the actual model of a cloud AI, '' for the one that AI uses by itself. backup, backup_pick, backup_name: who goes on when it runs out
of usage: '' the next in the person's ranking, 'mac' only KARG's own model, or one AI (and its model, '' for the middle one).

An AI without a name or role works in the same places: its id is 'ai:' and the model, such as ai:agent:claude, ai:kern or ai:rank. It is not kept in the file."""
import json, os, re, threading, uuid
import cloud, safety

SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
FILE = os.path.join(SUPPORT, 'agents.json')
NAME, ROLE, MOST = 30, 200, 6          # letters in a name, letters in a role, agents in one chat
_lock = threading.RLock()


def load():
    try:
        return [a for a in json.load(open(FILE)) if isinstance(a, dict) and all(isinstance(a.get(k), str) for k in ('id', 'name', 'role', 'model'))]
    except (OSError, ValueError, TypeError):
        return []


def _write(items):
    tmp = FILE + '.tmp'
    with open(tmp, 'w') as fh: json.dump(items, fh, indent=1)
    os.replace(tmp, FILE)


def line(text, most):
    return re.sub(r'\s+', ' ', safety.clean(str(text or ''))).strip()[:most].strip()


def save(d):
    """adds an agent, or changes the one with this id"""
    a = {'name': line(d.get('name'), NAME), 'role': line(d.get('role'), ROLE), 'model': str(d.get('model') or ''), 'pick': str(d.get('pick') or ''), 'pick_name': str(d.get('pick_name') or ''),
         **{k: str(d.get(k) or '') for k in ('backup', 'backup_pick', 'backup_name')}}
    if not a['name']: raise ValueError('Give your agent a name.')
    if not a['role']: raise ValueError('Say in a few words what your agent does.')
    if not a['model']: raise ValueError('Pick a model for your agent.')
    with _lock:
        items = load(); old = next((x for x in items if x['id'] == d.get('id')), None)
        if any(x is not old and x['name'].lower() == a['name'].lower() for x in items): raise ValueError(f'You already have an agent called {a["name"]}.')
        if old: old.update(a)
        else: old = {'id': uuid.uuid4().hex[:10], **a}; items.append(old)
        _write(items)
    return old


_gone = {}                              # agents deleted since KARG opened: id -> (its place, the agent), for Undo


def remove(aid):
    with _lock:
        items = load(); _gone.update({a['id']: (i, a) for i, a in enumerate(items) if a['id'] == aid}); _write([a for a in items if a['id'] != aid])


def restore(aid):
    with _lock:
        items = load()
        if aid not in _gone: raise ValueError('This agent can no longer be brought back.')
        i, a = _gone[aid]
        if any(x['name'].lower() == a['name'].lower() for x in items): raise ValueError(f'You already have an agent called {a["name"]}.')
        items.insert(i, a); _write(items); del _gone[aid]; return a


PLAIN = 'ai:'
about = lambda model: {'name': model}          # server.py: what the person calls this model, and the one of its models they chose in the menu


def plain(i):
    """an AI picked by itself, as an agent without a role. None when there is no such AI"""
    m = i[len(PLAIN):] if isinstance(i, str) and i.startswith(PLAIN) and len(i) < 300 else ''
    if not m or m.startswith('agent:') and m not in cloud.AGENTS: return None
    return {'id': i, 'role': '', 'model': m, 'pick': '', 'pick_name': '', 'backup': '', 'backup_pick': '', 'backup_name': '', 'plain': True, **about(m)}


def members(ids):
    """the agents of a chat, in the order the person picked them. A deleted one is left out"""
    by = {a['id']: a for a in load()}
    return [m for m in (by.get(i) or plain(i) for i in dict.fromkeys(ids or [])) if m][:MOST]


def shown(m):
    """an agent's name with its role, for the other agents"""
    return f'{m["name"]} ({m["role"].rstrip(".")})' if m['role'] else m['name']


def companies(ms, rank):
    """who a chat with these agents can be sent to"""
    out = []
    for m in ms:
        for a in ([x for x in rank['order'] if x not in rank['off']] if m['model'] == cloud.RANK else [m['model']]):
            if a in cloud.AGENTS: out.append(cloud.AGENTS[a]['company'])
    return list(dict.fromkeys(out))


def problem(ms):
    """why these agents can't work in one chat, or None"""
    strict = next((m for m in ms if safety.is_strict(m['model'])), None); out = next((m for m in ms if cloud.is_cloud(m['model'])), None)
    if strict and out:
        return f'{strict["name"]} uses an Abliterated model and {out["name"]} runs in the cloud. They can\'t share a chat, so pick one of them.'
    return None


def words(ms, i):
    """what goes in front of the message for agent i"""
    m = ms[i]
    if not m['role'] and len(ms) < 2: return ''
    t = f'You are {m["name"]}, an agent the person made in KARG. Your role: {m["role"]}' if m['role'] else f'You are {m["name"]}'
    t = t if t[-1] in '.!?' else t + '.'
    if len(ms) > 1:
        t += (f' You are number {i + 1} of {len(ms)} agents that work on this chat one after the other: ' + ', '.join(map(shown, ms)) +
              '. Do only your own part. Build on what the agents before you did without repeating it, and leave the later parts to the others.')
    return f'({t} Don\'t put your name in front of your reply.)\n'


def turn(ms, i, before, request):
    """the message for an agent that comes after another one"""
    return words(ms, i) + before + f'The agents before you are done with their parts. Do yours now, for the person\'s request:\n{request}'
