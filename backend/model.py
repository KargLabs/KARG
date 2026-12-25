"""The model behind KARG: KARG's native C/Metal engine, built into this process (no separate server).
KERN_MOCK=1 swaps in a tiny scripted stand-in, so the window can be worked on without loading the 35B model."""
import os, sys, time, subprocess

ENGINE_DIR = os.environ.get('KERN_ENGINE_DIR', 'engine')   # dev builds only


def _qeng():
    """the engine's Python front end: bundled (compiled into the app, libqeng.dylib beside it) or, in dev, the engine folder"""
    try:
        import qeng
    except ImportError:
        sys.path.insert(0, ENGINE_DIR)
        import qeng
    return qeng


def auto_cache_mb():
    """cache sized from the Mac's RAM: leaves room for macOS and the user's other apps"""
    try:
        gb = int(subprocess.check_output(['/usr/sbin/sysctl', '-n', 'hw.memsize'])) / 2 ** 30
    except Exception:
        gb = 8
    return 1024 if gb <= 8 else 3072 if gb <= 16 else 6144 if gb <= 24 else 10240


def model_source():
    """where the model files are: the downloaded copy, else (in development) the engine's own folder; None if neither"""
    import download
    if download.installed():
        return download.MODEL_DIR
    if not getattr(sys, 'frozen', False) and '__compiled__' not in globals() and \
            os.path.exists(os.path.join(ENGINE_DIR, 'resident.bin')) and os.path.exists(os.path.join(ENGINE_DIR, '..', 'models', 'packed4.bin')):
        return 'dev'
    return None


class EngineModel:
    def __init__(self, cache_mb=None, speed=None, long_context=True, ctx=100000, src=None):
        """long_context: up to `ctx` tokens. Off: 4,096."""
        import shutil
        from tokenizers import Tokenizer
        qeng = _qeng()
        if not hasattr(qeng, 'SHIPPED'): qeng.SHIPPED = qeng.HERE      # the app's own folder: HERE moves to the model's folder below, and a model can be loaded more than once
        src = src or model_source()
        import download
        sp = download.spec(src) if src and src != 'dev' else None      # kern.json: a model with settings of its own
        if src is None:
            raise RuntimeError('model not downloaded')
        if src != 'dev':                            # downloaded layout: resident.*, packed4.bin*, tokenizer/ in one folder
            k = os.path.join(src, 'kernels.metal')
            if os.path.realpath(qeng.SHIPPED) != os.path.realpath(src): shutil.copyfile(os.path.join(qeng.SHIPPED, 'kernels.metal'), k)    # GPU kernels ship with the app, compiled at run time
            qeng.HERE = src; tok_file = os.path.join(src, 'tokenizer', 'tokenizer.json')
            if sp:
                self.model_presets = sp.get('presets', {}); self.gen_prefix = sp.get('gen_prefix', '<|im_start|>assistant\n'); self.call_format = sp.get('call_format', '')
                self.label = sp.get('label')
                long_context = bool(sp.get('long_context', False)); ctx = int(sp.get('ctx', 4096))
            small = os.path.join(src, 'experts.bin')
            self._packed = small if os.path.exists(small) and os.path.exists(small + '.json') else os.path.join(src, 'packed4.bin')
        else:
            self._packed = os.path.join(qeng.ROOT, 'models', 'packed4.bin')
            tok_file = os.path.join(qeng.ROOT, 'models', 'qwen36', 'tokenizer.json')
        self.q = qeng
        self.tok = Tokenizer.from_file(tok_file)     # the small Rust tokenizer: same tokens as transformers, ~1% of the size
        self.cache_mb = (sp or {}).get('cache_mb') or cache_mb or auto_cache_mb()
        self.long = bool(long_context)
        if self.long:
            self.eng = qeng.Engine(cache_mb=self.cache_mb, max_ctx=int(ctx), packed=self._packed, longer=True)
        else:
            self.eng = qeng.Engine(cache_mb=self.cache_mb, max_ctx=4096, packed=self._packed)
        self.max_ctx = getattr(self.eng, 'max_ctx', 4096)
        self.speed = float(os.environ.get('KERN_SPEED', 0.57 if self.long else 0.5) if speed is None else speed)
        if self.speed > 0:
            self.eng.speed(self.speed)
        self.state_tag = f'speed={self.speed}|long={self.long}|ctx={self.max_ctx}|model={os.path.getsize(self._packed)}' + ('|abliterated' if os.path.basename(os.path.normpath(src)) == 'qwen3-next-80b-abliterated' else '')   # saved states depend on both
        self.stops = {i for i in (self.tok.token_to_id('<|im_end|>'), self.tok.token_to_id('<|endoftext|>')) if i is not None}

    def encode(self, text):
        return self.tok.encode(text, add_special_tokens=False).ids

    def count(self, text):
        return len(self.encode(text))

    def decode(self, ids):
        return self.tok.decode(ids, skip_special_tokens=False)

    def decode_stream(self):
        from tokenizers.decoders import DecodeStream
        return DecodeStream(skip_special_tokens=False)

    def forward(self, ids):
        return self.eng.forward(ids)

    @property
    def pos(self):
        return self.eng.pos

    def reset(self):
        self.eng.reset()

    def snap(self, slot):
        self.eng.snap(slot)

    def restore(self, slot):
        self.eng.restore(slot)

    def ram_gb(self):
        return self.q.footprint()[0] / 1e9

    def save_state(self, path):
        """writes the engine's memory at this point to a file (needs an engine with qe_save_state); True on success"""
        import ctypes
        f = getattr(self.q._lib, 'qe_save_state', None)
        if f is None:
            return False
        f.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        return f(self.eng.h, path.encode()) >= 0

    def load_state(self, path):
        import ctypes
        f = getattr(self.q._lib, 'qe_load_state', None)
        if f is None or not os.path.exists(path):
            return False
        f.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        return f(self.eng.h, path.encode()) >= 0

    def close(self):
        self.eng.close()


class MockModel:
    """character-level stand-in with the same interface; replies with a canned answer or a tool call"""
    stops = {-1}
    max_ctx = 4096; long = False

    def __init__(self):
        self._pos = 0; self._out = []; self._snaps = {}; self._last = ''
        self.cache_mb = 0; self.speed = 0

    def encode(self, text):
        return [ord(c) for c in text]

    def count(self, text):
        return len(text) // 4

    def decode(self, ids):
        return ''.join(chr(i) for i in ids)

    def _plan(self, text):
        if '<tool_response>' in text:
            return 'Done. Here is what I found:\n\n- The folder is listed above.\n- Nothing else was needed.'
        low = text.lower()
        if 'list' in low or 'files' in low or 'folder' in low:
            return 'Let me look at the workspace.\n<tool_call>\n<function=list_dir>\n<parameter=path>\n.\n</parameter>\n</function>\n</tool_call>'
        if 'run' in low or 'command' in low:
            return '<tool_call>\n<function=run>\n<parameter=command>\necho hello from KARG && date\n</parameter>\n</function>\n</tool_call>'
        return ('Hi, I\'m KARG. I run on this Mac, so nothing you type leaves it.\n\nI can **read and edit files**, run '
                '`terminal commands` with your OK, and search the web. What should we work on?')

    def forward(self, ids):
        time.sleep(0.002 * len(ids) if len(ids) > 1 else 0.03)
        self._pos += max(len(ids) // 4, 1)
        self._buf = getattr(self, '_buf', '') + self.decode([i for i in ids if i >= 0])
        if self._buf.endswith('</think>\n\n'):
            self._out = self.encode(self._plan(self._buf.rsplit('<|im_start|>user', 1)[-1])) + [-1]; self._buf = ''
        return self._out.pop(0) if self._out else -1

    @property
    def pos(self):
        return self._pos

    def reset(self):
        self._pos = 0

    def snap(self, slot):
        self._snaps[slot] = self._pos

    def restore(self, slot):
        self._pos = self._snaps.get(slot, 0); self._out = []

    def ram_gb(self):
        return 0.05

    def save_state(self, path):
        return False

    def load_state(self, path):
        return False

    def close(self):
        pass

class Stream122Model:
    def __init__(self, *a, **k):
        raise RuntimeError('This model is not part of the open source version of KARG.')
