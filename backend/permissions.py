"""How much KARG may do without asking. One choice for the whole app, made with the button by the message box:

  ask    Ask me first   asks as KARG always did
  free   Hands-free     the browser, files, installed tools and the web go ahead; anything that runs commands still asks
  full   Full access    nothing asks, the terminal included

Only the person's own click changes it (POST /api/permission, which needs the window's token). A page, a file, a model, a phone and a
goal have no way to, and in Hands-free a step that would write to KARG's own settings asks. Abliterated models keep their own stricter rules
(safety.py) at every level. Undo and the action log do not depend on the level."""
import os, re

LEVELS = ('ask', 'free', 'full')
SUPPORT = os.environ.get('KERN_SUPPORT') or os.path.expanduser('~/Library/Application Support/KARG')
SHELL = {'terminal', 'shell', 'bash', 'zsh', 'sh', 'cmd', 'command', 'commands', 'powershell', 'applescript', 'osascript', 'subprocess'}
RUN = {'run', 'exec', 'execute', 'eval', 'evaluate', 'start', 'spawn', 'interact'}
CODE = {'code', 'script', 'scripts', 'python', 'javascript', 'js', 'node', 'process', 'program'}
SYSTEM = ('/usr', '/opt', '/etc', '/private/etc', '/bin', '/sbin', '/Library', '/System', '/Applications')
CLOUDS = ('Mobile Documents', 'CloudStorage')           # iCloud Drive and the like: ordinary documents, although they are in ~/Library
CHANGES = ('write_file', 'edit_file', 'delete_file')
READS = re.compile(r'^(get|list|search|read|fetch|find|query|view|show|download|count|describe|web_search|use_skill|quick)(?=$|[_.\- ])', re.I)


def saved(settings):
    """the level the settings hold, and whether Full access was explained. Anything odd means Ask me first"""
    level, known = settings.get('permission'), bool(settings.get('full_ok'))
    return {'level': level if level in LEVELS and (level != 'full' or known) else 'ask', 'known': known}


def _under(p, d):
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


def runs_later(path, folder):
    """a file that can make this Mac run something by itself, or that holds KARG's own settings: writing it is as strong as the terminal"""
    p = os.path.expanduser(str(path or '').strip()); r = os.path.realpath(p if os.path.isabs(p) else os.path.join(folder or '/', p)); home = os.path.realpath(os.path.expanduser('~'))
    low = r.lower()                                     # a Mac's disk does not tell capitals apart
    if _under(low, os.path.realpath(SUPPORT).lower()) or '.git' in low.split(os.sep):
        return True
    if _under(low, home.lower()):
        parts = r[len(home):].strip(os.sep).split(os.sep)
        return parts[0].startswith('.') or parts[0].lower() in ('library', 'applications') and not (len(parts) > 1 and parts[1] in CLOUDS)
    return any(_under(low, d.lower()) for d in SYSTEM) and not _under(low, os.path.realpath(folder or '/nowhere').lower())


def _strings(v):
    if isinstance(v, dict): return [s for x in v.values() for s in _strings(x)]
    if isinstance(v, (list, tuple)): return [s for x in v for s in _strings(x)]
    return [v] if isinstance(v, str) else []


def terminal(name, args, folder):
    """does this step run commands or code on the Mac, or set some up to run later?"""
    args = args if isinstance(args, dict) else {}
    if name == 'run': return True
    if name in CHANGES:
        return any(runs_later(p, folder) for p in _strings([args.get('path'), args.get('files')]))
    if name.split('__')[-1].startswith('browser_'):     # the browser is open to it, except the one tool that runs code outside the page
        return 'run_code' in name
    w = set(re.split(r'[^a-z0-9]+', re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', name).lower())) - {''}
    if w & SHELL or w & RUN and (w & CODE or w <= RUN) or any(isinstance(args.get(k), str) for k in ('command', 'cmd')):
        return True
    return not READS.match(name.split('__')[-1]) and any(runs_later(s, folder) for s in _strings(args) if len(s) < 1000 and s.lstrip().startswith(('/', '~')))


def goes(level, name, args, folder):
    """may this step go ahead because of the level?"""
    return level == 'full' or level == 'free' and not terminal(name, args, folder)
