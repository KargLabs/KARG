"""The tok/s shown for a model on another server, with a made-up server: it reads for a second before it writes, sends several tokens in one
piece, thinks, and calls a tool. No model or window. Run: python3 backend/tests/test_speed.py"""
import http.server, json, os, sys, tempfile, threading, time
os.environ['KERN_SUPPORT'] = tempfile.mkdtemp(); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import apimodel
MODE, SAW, RATE = 'usage', [], 100                     # tokens a second, five in a piece


class S(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length']))); SAW.append(b)
        if MODE == 'refuses' and 'stream_options' in b: self.send_response(400); self.end_headers(); self.wfile.write(b'unknown field stream_options'); return
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.end_headers(); self.wfile.flush()
        say = lambda o: (self.wfile.write(b'data: ' + json.dumps(o).encode() + b'\n\n'), self.wfile.flush()); d = lambda x: say({'choices': [{'delta': x}]})
        d({'role': 'assistant', 'content': ''}); time.sleep(1)                                                                   # reads the chat
        if MODE == 'whole': d({'content': 'All of it at once, after it was written somewhere out of sight. ' * 3})
        else:
            for i in range(20): d({'reasoning_content': 'hm hm '} if i < 5 else {'content': 'five tokens here '} if i < 12 else {'tool_calls': [{'index': 0, 'function': {'arguments': '{} '}}]}); time.sleep(5 / RATE)
        if MODE != 'refuses': say({'choices': [], 'usage': {'completion_tokens': 100, 'total_tokens': 900}, **({'timings': {'predicted_n': 100, 'predicted_ms': 500}} if MODE == 'timed' else {})})
        self.wfile.write(b'data: [DONE]\n\n')


srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), S); threading.Thread(target=srv.serve_forever, daemon=True).start()
def agent():
    a = apimodel.ApiAgent.__new__(apimodel.ApiAgent); a.m = apimodel.ApiModel(f'http://127.0.0.1:{srv.server_port}/v1', 'x'); a.native = a.counts = True; a.used = 0; a.pace = apimodel.Pace(); a.msgs = []; a.out = []
    a.emit = a.out.append; a.stop = threading.Event(); a.max_tokens = 0; a.think = False; a._system = lambda: ''; a.reg = type('R', (), {'openai_tools': lambda s: []})(); a.waiting = lambda f: (True, f()); a.writes_design = lambda t: False
    return a
speed = lambda a: [e for e in a.out if e['type'] == 'speed'][-1]
a = agent(); a._generate(); s = speed(a); assert s['tokens'] == 99 and 75 < s['tok_s'] < 115 and a.used == 900, s; print('ok  the time it reads does not count, and its own token count does')
a._generate(); s = speed(a); assert s['tokens'] == 198 and 75 < s['tok_s'] < 115, s; print('ok  several replies to one message are one speed')
MODE = 'timed'; a = agent(); a._generate(); assert speed(a)['tok_s'] == 200; print('ok  a server that times itself is believed')
MODE = 'whole'; a = agent(); a._generate(); assert speed(a)['tok_s'] is None; print('ok  no number when it cannot be measured')
MODE = 'refuses'; a = agent(); a._generate(); s = speed(a); assert not a.counts and 'stream_options' not in SAW[-1] and 10 < s['tok_s'] < 25, s; print('ok  a server that does not know the question still answers')
