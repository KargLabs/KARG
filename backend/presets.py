"""Speed presets (Flash, Standard, Complex, and any added later). Format of presets.json:
each preset has 'generic' keys for any model (think, max_tokens) and 'engine' keys for KARG's own engine (speed). The picker
in the window lists whatever presets the file has. Files read, last wins: the copy built into KARG, then
~/Library/Application Support/KARG/presets.json (or KERN_PRESETS), so presets can be updated without a new build."""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
USER_FILE = os.path.join(os.path.expanduser('~/Library/Application Support/KARG'), 'presets.json')
DEFAULT = 'standard'

def load():
    data = {}
    for f in (os.path.join(HERE, 'presets.json'), os.environ.get('KERN_PRESETS') or USER_FILE):
        try:
            data.update(json.load(open(f)).get('presets', {}))
        except Exception:
            pass
    return data


def listing():
    return [{'id': k, 'label': p.get('label', k.title()), 'description': p.get('description', ''),
             'think': bool(p.get('generic', {}).get('think'))} for k, p in load().items()]


def get(name):
    ps = load()
    return name if name in ps else (DEFAULT if DEFAULT in ps else next(iter(ps), None)), ps


def apply(name, agent, model):
    """sets the preset on the running chat and model. Returns (id, notes) where notes lists what was skipped."""
    name, ps = get(name)
    p = ps.get(name) or {}
    g = p.get('generic', {}); notes = []
    agent.think = bool(g.get('think', False))
    agent.max_tokens = int(g.get('max_tokens', 0) or 0)
    if hasattr(model,'set_preset'):
        model.set_preset(name)
        return name, notes
    native = model.__class__.__name__ == 'EngineModel'
    v = p.get('engine', {}).get('speed')
    if native and v is not None:
        model.eng.speed(v); model.speed = float(v)
    return name, notes
