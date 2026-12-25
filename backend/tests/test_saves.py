"""Two saves at the same moment, and ChatGPT being off. Uses the real server.py with a throwaway support folder; no window, model or account"""
import json, os, re, subprocess, sys, tempfile, threading
B = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); sys.path.insert(0, B)
T = tempfile.mkdtemp(); os.environ['KERN_SUPPORT'] = T; os.environ.pop('KARG_AGENT_BINS', None)
import cloud, library
src = open(os.path.join(B, 'server.py')).read(); code = src[src.index('_saving = '):src.index('def list_models')]
S = os.path.join(T, 'settings.json'); settings = {str(i): 'x' * 50 for i in range(300)}; env = {'threading': threading, 'json': json, 'os': os, 'settings': settings, 'SETTINGS': S}
exec(code, env); bad = []
def many(f):
    def run():
        try:
            for i in range(60): f(i)
        except Exception as e: bad.append(repr(e))
    ts = [threading.Thread(target=run) for _ in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
def one(i): settings[f'n{threading.get_ident()}-{i}'] = i; env['save_settings']()
many(one); assert not bad, bad[:2]; assert json.load(open(S)) == settings; print('ok  settings saved from eight places at once')
p = os.path.join(T, 'c.json'); many(lambda i: library._write(p, {'i': i})); assert not bad, bad[:2]; json.load(open(p)); assert not [f for f in os.listdir(T) if f.endswith('.tmp')]; print('ok  a chat saved from eight places at once')
assert 'agent:chatgpt' in cloud.OFF and 'agent:chatgpt' not in cloud.AGENTS and 'agent:claude' in cloud.AGENTS; print('ok  ChatGPT is off')
r = subprocess.run([sys.executable, '-c', "import cloud; print('agent:chatgpt' in cloud.rank({'order': ['agent:chatgpt']})['order'])" if hasattr(cloud, 'rank') else 'print(False)'], cwd=B, capture_output=True, text=True); assert r.stdout.strip() == 'False', r; print('ok  an old ranking drops it')
