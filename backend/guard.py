"""Stops a model from going round in circles with its tools. One Guard lives for one message from the user.

  - the same call twice (or nearly the same search) is not run again: the model is told it already has the answer
    and must write it; if it calls anyway, KARG writes a short "Here's what I found" itself
  - a cap on tool runs per message, with a nudge before it and a stop at it
  - GitHub's search tools are only for GitHub questions; a question about the world goes to web_search

It is plain Python with no engine in it, so tests/test_guard.py runs it on its own. Both agents (agent.py, apimodel.py) use it
through Base.tool_step, so every model gets it."""
import json, re

WRAP_AT = 8             # tool runs in one message after which the result carries "answer now"
MAX_RUNS = 11           # tool runs in one message, then no more
NEAR = 0.75             # how much of the shorter search two searches must share to count as the same search
FINAL = ('STOP: you already have what you need (it is in the results above). Do not call any more tools. '
         'Write your answer to the person now, in plain words, from what you found.')
GITHUB_WORDS = re.compile(r'github|\brepo|repositor|\bcode\b|source|\bissues?\b|pull request|\bprs?\b|commit|branch|gist|'
                          r'\bnpm\b|\bpip\b|package|library|framework|open[- ]source|\bsdk\b|\bapi\b', re.I)
ACTS = re.compile(r'^(browser_|run_|shell|bash|terminal|command|execute|computer_|click|type_|press_)')          # change something or press something: a repeat can be real
WRITES = re.compile(r'(write|make_design|make_picture|edit|create|update|delete|remove|move|rename|add_|push|merge|commit|run_|shell|bash|execute|browser_)')
SEARCHY = re.compile(r'search|query|find|lookup|look_up')


def _norm(v):
    if isinstance(v, str):
        return ' '.join(v.lower().split())
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in sorted(v.items())}
    if isinstance(v, (list, tuple)):
        return [_norm(x) for x in v]
    return v


def key(name, args):
    return name + '|' + json.dumps(_norm(args or {}), sort_keys=True, default=str)


def words(args):
    out = []

    def walk(v):
        if isinstance(v, str):
            out.extend(w for w in re.findall(r'[a-z0-9]+', v.lower()) if len(w) > 1)
        elif isinstance(v, dict):
            for x in v.values(): walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v: walk(x)
    walk(args or {})
    return set(out)


def similar(a, b):
    """True when two searches ask nearly the same thing: one's words are almost all inside the other's"""
    if not a or not b:
        return False
    return len(a & b) / min(len(a), len(b)) >= NEAR and len(a & b) >= 2


MAKES = ('write_file', 'edit_file')        # each one is a step forward in building something, not another look


class Guard:
    room = 1                # a model with a large context may look things up more often in one message (set by its agent)

    def __init__(self):
        self.reset('')

    def reset(self, user_text=''):
        self.user = user_text or ''
        self.seen = {}          # key -> True, for the calls that have run since the last change
        self.searches = []      # (name, word set) of the searches that have run
        self.runs = 0
        self.fails = {}         # key -> how many times that call failed
        self.final = False      # the model has been told to stop and answer
        self.strikes = 0        # calls it made after that
        self.give_up = False
        self.outs = []          # (name, result) of the tool runs that worked, newest last
        self.log = []           # what happened, for tests and the action log

    # ---- before a call runs ----
    def steer(self, name, args, server=None):
        """a GitHub search for something that is not about GitHub becomes a web search"""
        if server == 'github' and name.startswith('search_') and not GITHUB_WORDS.search(self.user):
            q = args.get('query') or args.get('q') or ' '.join(str(v) for v in (args or {}).values() if isinstance(v, str))
            if q:
                self.log.append(('steer', name)); return 'web_search', {'query': q}
        return name, args

    def before(self, name, args):
        """None to run the call; otherwise the text to give the model in place of running it (and nothing is shown to the person)"""
        if self.final:
            self.strikes += 1
            if self.strikes >= 2:
                self.give_up = True
            self.log.append(('blocked-after-stop', name)); return FINAL
        acts = bool(ACTS.match(name))
        if not acts:
            k = key(name, args)
            if k in self.seen:
                self.final = True; self.log.append(('repeat', name))
                return 'You already ran this exact call and have its result above. ' + FINAL
            if self.fails.get(k, 0) >= 2:
                self.final = True; self.log.append(('repeat-fail', name))
                return 'That call failed twice, so do not try it again. Tell the person what you could not get, and answer with what you have. ' + FINAL
            if SEARCHY.search(name):
                w = words(args)
                if any(n == name and similar(w, o) for n, o in self.searches):
                    self.final = True; self.log.append(('near-repeat', name))
                    return 'You already searched almost the same thing and have the result above. ' + FINAL
        if self.runs >= MAX_RUNS * self.room and not acts and name not in MAKES:
            self.final = True; self.log.append(('cap', name))
            return 'That is enough tool calls for one question. ' + FINAL
        return None

    # ---- after it ran ----
    def after(self, name, args, result, ok=True):
        if not ACTS.match(name) and name not in MAKES:
            self.runs += 1
        if WRITES.search(name):
            self.seen.clear()            # something changed, so reading the same thing again can be real
        elif ok:
            if name == 'run': self.seen.clear()      # a command can change what was read before
            self.seen[key(name, args)] = True
            if SEARCHY.search(name):
                self.searches.append((name, words(args)))
        if ok:
            self.outs.append((name, result))
        else:
            k = key(name, args); self.fails[k] = self.fails.get(k, 0) + 1
        if self.runs >= WRAP_AT * self.room and not self.final and not ACTS.match(name) and name not in MAKES:
            self.final = True; self.log.append(('wrap', name))
            return result + '\n\n' + 'That is a lot of tool calls for one question. ' + FINAL
        return result

    # ---- when the model will not stop ----
    def fallback(self):
        """a plain summary of what the tools found, for when the model keeps calling tools instead of answering"""
        keep = [(n, r) for n, r in self.outs if not n.startswith('browser_') and not n.startswith('use_') and r.strip()]
        lines = []
        for n, r in reversed(keep):
            part = [ln.strip() for ln in r.splitlines() if ln.strip()][:6]
            part = [ln[:240] + ('...' if len(ln) > 240 else '') for ln in part]
            if part:
                lines = part; break
        text = "Here's what I found."
        if lines:
            text += '\n\n' + '\n'.join('- ' + ln.lstrip('-* ') for ln in lines)
        text += '\n\nI stopped there because I was going in circles. Ask me to look at it from another angle if this is not enough.'
        return text
