"""download.free_first: the free 35B comes from its public page, everything else (and a page that can't be read) from the license server"""
import os, sys, json, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import download as D
d = tempfile.mkdtemp(); p = os.path.join(d, 'manifest.json')
json.dump({'files': [{'path': 'a/b.bin', 'size': 1, 'sha256': 'x', 'url': 'a/b.bin'}]}, open(p, 'w'))
asked = []
def licensed(m): asked.append(m); return {'from': 'license server'}
D.PUBLIC_35B = 'file://' + p
m = D.free_first(D.DEFAULT_MODEL, licensed)
assert m['files'][0]['url'] == 'file://' + d + '/a/b.bin' and not asked; print('ok  the 35B comes from its public page')
assert D.free_first('some-other-model', licensed) == {'from': 'license server'} and asked == ['some-other-model']; print('ok  another model still comes from the license server')
D.PUBLIC_35B = 'file://' + d + '/gone.json'
assert D.free_first(D.DEFAULT_MODEL, licensed) == {'from': 'license server'}; print('ok  a public page that is down falls back to the license server')
D.PUBLIC_35B = ''
assert D.free_first(D.DEFAULT_MODEL, licensed) == {'from': 'license server'}; print('ok  the public page can be turned off')
