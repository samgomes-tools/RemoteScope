"""Acesso mínimo à libX11 (ctypes) para acompanhar a janela do FreeRDP/xterm embutida na aba."""
import ctypes
import ctypes.util
import os

_lib = None
_dpy = None


def _load():
    global _lib, _dpy
    if _lib is not None:
        return _dpy is not None
    name = ctypes.util.find_library("X11") or "libX11.so.6"
    try:
        _lib = ctypes.CDLL(name)
    except OSError:
        _lib = False
        return False
    _lib.XOpenDisplay.restype = ctypes.c_void_p
    _lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    _lib.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                                ctypes.POINTER(ctypes.c_uint)]
    _lib.XResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_uint]
    _lib.XMoveResizeWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_uint, ctypes.c_uint]
    _lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    _lib.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    _lib.XFlush.argtypes = [ctypes.c_void_p]
    _lib.XFree.argtypes = [ctypes.c_void_p]
    _lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    # erros X (janela que sumiu) não devem derrubar o app
    _handler_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    global _keep_handler
    _keep_handler = _handler_t(lambda d, e: 0)
    _lib.XSetErrorHandler.argtypes = [_handler_t]
    _lib.XSetErrorHandler(_keep_handler)
    disp = os.environ.get("DISPLAY")
    _dpy = _lib.XOpenDisplay(disp.encode() if disp else None) or None
    if _dpy is not None:
        import atexit
        atexit.register(close)
    return _dpy is not None


def close():
    """Fecha a conexão com o X antes do Python liberar o tratador de erros (evita falha ao sair)."""
    global _dpy
    if _lib and _dpy:
        _lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        _lib.XSync(_dpy, 0)
        _lib.XCloseDisplay(_dpy)
        _dpy = None


_keep_handler = None


def available():
    return _load()


def children(wid):
    if not _load():
        return []
    root, parent = ctypes.c_ulong(), ctypes.c_ulong()
    kids = ctypes.POINTER(ctypes.c_ulong)()
    n = ctypes.c_uint()
    if not _lib.XQueryTree(_dpy, wid, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids),
                           ctypes.byref(n)):
        return []
    out = [kids[i] for i in range(n.value)]
    if kids:
        _lib.XFree(kids)
    return out


def parent(wid):
    if not _load() or wid in (0, 1):
        return 0
    root, par = ctypes.c_ulong(), ctypes.c_ulong()
    kids = ctypes.POINTER(ctypes.c_ulong)()
    n = ctypes.c_uint()
    if not _lib.XQueryTree(_dpy, wid, ctypes.byref(root), ctypes.byref(par), ctypes.byref(kids), ctypes.byref(n)):
        return 0
    if kids:
        _lib.XFree(kids)
    return 0 if par.value == root.value else par.value


def inside(wid, top):
    """A janela wid está dentro de top (ela mesma ou alguma filha)?"""
    for _ in range(30):
        if not wid:
            return False
        if wid == top:
            return True
        wid = parent(wid)
    return False


def fit(wid, w, h, x=0, y=0):
    """Ajusta a janela embutida ao tamanho do contêiner."""
    if not _load():
        return
    _lib.XMoveResizeWindow(_dpy, wid, int(x), int(y), max(1, int(w)), max(1, int(h)))
    _lib.XFlush(_dpy)


def input_focus():
    """Janela que está com o foco do teclado agora (0 se não der para saber)."""
    if not _load():
        return 0
    w, rev = ctypes.c_ulong(0), ctypes.c_int(0)
    _lib.XGetInputFocus(_dpy, ctypes.byref(w), ctypes.byref(rev))
    return w.value


def descendants(wid, depth=3):
    """A janela e as filhas dela (o FreeRDP/xterm podem criar janelas internas)."""
    out = {wid}
    if depth > 0:
        for c in children(wid):
            out |= descendants(c, depth - 1)
    return out


def focus(wid):
    if not _load():
        return
    _lib.XSetInputFocus(_dpy, wid, 1, 0)  # RevertToPointerRoot, CurrentTime
    _lib.XFlush(_dpy)


_xtst = None


def send_combo(wid, keysyms):
    """Pressiona e solta uma combinação (ex.: Ctrl+Alt+End) na janela embutida, via XTest."""
    global _xtst
    if not _load():
        return False
    if _xtst is None:
        try:
            _xtst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
            _xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        except OSError:
            _xtst = False
    if not _xtst:
        return False
    _lib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    _lib.XKeysymToKeycode.restype = ctypes.c_ubyte
    focus(wid)
    codes = [_lib.XKeysymToKeycode(_dpy, k) for k in keysyms]
    for c in codes:
        _xtst.XTestFakeKeyEvent(_dpy, c, 1, 0)
    for c in reversed(codes):
        _xtst.XTestFakeKeyEvent(_dpy, c, 0, 0)
    _lib.XFlush(_dpy)
    return True


def geometry(wid):
    """(largura, altura) da janela, ou None."""
    if not _load():
        return None
    root = ctypes.c_ulong()
    x, y = ctypes.c_int(), ctypes.c_int()
    w, h, b, d = ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint()
    _lib.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                  ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
                                  ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    if not _lib.XGetGeometry(_dpy, wid, ctypes.byref(root), ctypes.byref(x), ctypes.byref(y), ctypes.byref(w),
                             ctypes.byref(h), ctypes.byref(b), ctypes.byref(d)):
        return None
    return w.value, h.value


def expose(wid):
    """Pede para a janela se redesenhar inteira (gera Expose)."""
    if not _load():
        return
    _lib.XClearArea.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                                ctypes.c_uint, ctypes.c_int]
    _lib.XClearArea(_dpy, wid, 0, 0, 0, 0, 1)
    _lib.XFlush(_dpy)
