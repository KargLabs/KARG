"""KARG without a license or model: the person's own AI account answers, KARG's own models stay closed, and the first screen's choice survives a
restart. Run it on a finished app: KARG_BACKEND=<app>/Contents/Resources/kern-backend/kern-backend python3 backend/test_nomodel.py   No real program, account, model or license is used."""
import json, os, re, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); s = open(os.path.join(HERE, 'test_models.py')).read()
exec(s[:s.index('for n, s in ((')].split('"""', 2)[2].replace("'8972'", "'8974'"), {**globals(), '__file__': os.path.abspath(__file__)}, g := globals())
for n, x in (('claude', CLAUDE), ('agy', AGY)): open(f'{B}/{n}', 'w').write(x); os.chmod(f'{B}/{n}', 0o755)
def run(): return subprocess.Popen(([os.environ['KARG_BACKEND']] if os.environ.get('KARG_BACKEND') else [sys.executable, os.path.join(HERE, 'server.py')]) + [ '--port', PORT, '--token', 't', '--workspace', W], env={**os.environ, 'HOME': T, 'KERN_SUPPORT': T + '/sup', 'KARG_AGENT_BINS': B})
exec(s[s.index('ev = []\n'):s.index('try:\n    time.sleep(2)')], g)
def phase(): return next((e['state']['phase'] for e in reversed(ev) if e['type'] == 'hello'), None)
def go():
    global p
    ev.clear(); p = run(); time.sleep(2.5); threading.Thread(target=listen, daemon=True).start()
p = None
try:
    go(); until(lambda: phase() == 'needs_license'); print('ok  a new Mac starts on the first screen')
    assert post('/api/model', {'id': 'kern'}).get('code') == 403 and post('/api/model', {'id': 'kern:qwen3-next-80b-abliterated'}).get('code') == 403; print('ok  KARG\'s own models need the free start or a key')
    assert post('/api/model', {'id': 'agent:claude'}).get('code') == 403; post('/api/cloud/consent', {'id': 'agent:claude'}); assert post('/api/model', {'id': 'agent:claude'}).get('ok')
    until(lambda: any(e['type'] == 'ready' for e in ev)); send('hello'); assert any('Claude part.' in str(e.get('delta')) for e in ev); print('ok  the person\'s own account answers')
    assert post('/api/model', {'id': 'kern'}).get('code') == 403; print('ok  and still opens none of KARG\'s models')
    import urllib.request; d = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/downloads?token=t').read())      # Download more models: the window must know there is no pass yet
    assert d['models'] == [] and d['license']['on'] and not d['license']['ok']; print('ok  the model list says that this Mac has no pass yet, so the window offers the free start')
    p.terminate(); p.wait(); go(); until(lambda: phase() == 'ready' or any(e['type'] == 'ready' for e in ev)); print('ok  the choice survives a restart')
finally:
    p and p.terminate()
