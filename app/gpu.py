"""Which graphics card does this PC have, and how much memory of its own? Asks Windows (DXGI), sends nothing anywhere."""
import ctypes
import sys

SMALL_GB = 7.0          # below this "lite" is picked: a 6 GB card reports 5.9 to 6.0, an 8 GB card 7.8 to 8.0


class _Desc(ctypes.Structure):          # DXGI_ADAPTER_DESC1
    _fields_ = [("name", ctypes.c_wchar * 128), ("vendor", ctypes.c_uint32), ("device", ctypes.c_uint32), ("subsys", ctypes.c_uint32),
                ("revision", ctypes.c_uint32), ("own", ctypes.c_size_t), ("system", ctypes.c_size_t), ("shared", ctypes.c_size_t),
                ("luid", ctypes.c_uint32 * 2), ("flags", ctypes.c_uint32)]


def _call(obj, slot, types, *args):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[slot])(obj, *args)


def _release(obj):
    _call(obj, 2, [])


def cards():
    """[(name, bytes of its own memory)] of the real cards in this PC; [] when Windows gives no answer."""
    if sys.platform != "win32":
        return []
    out = []
    try:
        iid = (ctypes.c_ubyte * 16)(*bytes.fromhex("78ae0a776ff2ba4da829253c83d1b387"))      # IDXGIFactory1
        fac = ctypes.c_void_p()
        make = ctypes.WinDLL("dxgi").CreateDXGIFactory1
        make.argtypes, make.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_long
        if make(iid, ctypes.byref(fac)) < 0:
            return []
        try:
            for i in range(16):
                ad = ctypes.c_void_p()
                if _call(fac, 12, [ctypes.c_uint32, ctypes.c_void_p], i, ctypes.byref(ad)) < 0:      # EnumAdapters1
                    break
                try:
                    d = _Desc()
                    if _call(ad, 10, [ctypes.c_void_p], ctypes.byref(d)) >= 0 and not d.flags & 3:    # GetDesc1; 1 remote, 2 software
                        out.append((d.name.strip(), d.own))
                finally:
                    _release(ad)
        finally:
            _release(fac)
    except (OSError, AttributeError, ValueError):
        return []
    return out


def pick(found):
    """The card with the most memory (games use that one) and whether it is small. None: unknown, the tool keeps its usual setting."""
    if not found:
        return None
    name, own = max(found, key=lambda c: c[1])
    gb = own / 2 ** 30
    return {"name": name, "gb": round(gb) if gb >= 1 else round(gb, 1), "small": gb < SMALL_GB}
