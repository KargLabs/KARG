"""Loads KARG's engine for the 35B model (libqeng.dylib, a ready-made file) and passes calls to it.
The engine itself is not open source: see LICENSE-ENGINE.txt in this folder."""
import ctypes, json, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
VOCAB, LAYERS, EXPERTS, FULL, SMALL = 248320, 40, 256, 1769472, 1376256
_p, _int, _str = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
_ints, _u64s, _i64s = (ctypes.POINTER(t) for t in (ctypes.c_int, ctypes.c_uint64, ctypes.c_int64))

_lib = ctypes.CDLL(os.path.join(HERE, 'libqeng.dylib')); _own = ctypes.CDLL(os.path.join(HERE, 'libkargset.dylib'))      # the engine, and its settings
for name, args, res in (('qe_create', [_str, _str, _str, _u64s, _int, _int, _str], _p), ('qe_reset', [_p], None), ('qe_destroy', [_p], None),
                        ('qe_pos', [_p], _int), ('qe_snap', [_p, _int], _int), ('qe_restore', [_p, _int], _int), ('qe_crash_guard', [], None),
                        ('qe_forward', [_p, _ints, _int, _p], _int), ('qe_set', [_p, _str, ctypes.c_double], None), ('qe_load_mwc', [_p, _str, _i64s, _int], _int)):
    f = getattr(_lib, name); f.argtypes = args; f.restype = res
_own.karg_before.argtypes = [_int]; _own.karg_start.argtypes = [_p, _p]; _own.karg_speed.argtypes = [_p, _p, ctypes.c_double]
for f in (_own.karg_before, _own.karg_start, _own.karg_speed): f.restype = None
_set = ctypes.cast(_lib.qe_set, _p)
_lib.qe_crash_guard()


class Engine:
    def __init__(self, cache_mb=1024, max_ctx=4096, packed='', longer=False):
        _own.karg_before(int(longer))
        self.max_ctx = max_ctx if longer else min(max_ctx, 4096)
        full = np.zeros(LAYERS * EXPERTS, np.uint64); small = np.full(LAYERS * EXPERTS, -1, np.int64)
        with open(packed + '.json') as fh: parts = json.load(fh)['experts']
        for key, part in parts.items():
            layer, expert = map(int, key.split(',')); i = layer * EXPERTS + expert
            if part['nbytes'] == SMALL: small[i] = part['offset']
            elif part['nbytes'] == FULL: full[i] = part['offset']
            else: raise ValueError('this model file is not for this engine')
        self._full = full
        path = lambda f: os.path.join(HERE, f).encode()
        self.h = _lib.qe_create(path('resident.bin'), path('resident.idx'), packed.encode(), full.ctypes.data_as(_u64s), cache_mb, max_ctx, path('kernels.metal'))
        if not self.h: raise RuntimeError('The engine did not start. Set up the free 35B in KARG first, then try again.')
        if (small >= 0).any() and _lib.qe_load_mwc(self.h, packed.encode(), small.ctypes.data_as(_i64s), 5) != 0:
            raise RuntimeError('cannot open ' + packed)
        _own.karg_start(_set, self.h)

    def speed(self, value): _own.karg_speed(_set, self.h, float(value))
    def reset(self): _lib.qe_reset(self.h)
    def snap(self, slot): return _lib.qe_snap(self.h, slot)

    def restore(self, slot):
        r = _lib.qe_restore(self.h, slot)
        if r < 0: raise RuntimeError('empty save point')
        return r

    @property
    def pos(self): return _lib.qe_pos(self.h)

    def forward(self, ids):
        a = np.ascontiguousarray(ids, dtype=np.int32)
        y = _lib.qe_forward(self.h, a.ctypes.data_as(_ints), len(a), None)
        if y < 0: raise RuntimeError(f'the engine stopped ({y})')
        return y

    def close(self):
        if self.h: _lib.qe_destroy(self.h); self.h = None


def footprint():
    """(memory in use now, highest so far) in bytes, from macOS"""
    buf = (ctypes.c_uint64 * 64)(); ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage(os.getpid(), 4, ctypes.byref(buf))
    return buf[9], buf[30]                    # rusage_info_v4: ri_phys_footprint, ri_lifetime_max_phys_footprint
