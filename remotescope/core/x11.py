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


_rid_mask = None


def _resource_mask():
    """Máscara dos ids de recursos do X: os bits fora dela dizem de qual programa (conexão) é a janela."""
    global _rid_mask
    if _rid_mask is None:
        _rid_mask = 0x1FFFFF  # padrão do Xorg e do XWayland
        try:
            xcb = ctypes.CDLL(ctypes.util.find_library("xcb") or "libxcb.so.1")
            xcb.xcb_connect.restype = ctypes.c_void_p
            xcb.xcb_connect.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
            xcb.xcb_get_setup.restype = ctypes.c_void_p
            xcb.xcb_get_setup.argtypes = [ctypes.c_void_p]
            xcb.xcb_connection_has_error.argtypes = xcb.xcb_disconnect.argtypes = [ctypes.c_void_p]
            c = xcb.xcb_connect(None, None)
            if c and not xcb.xcb_connection_has_error(c):
                setup = xcb.xcb_get_setup(c)
                # xcb_setup_t: status, pad, 3×u16, release (u32), resource_id_base (u32), resource_id_mask (u32)
                m = ctypes.c_uint32.from_address(setup + 16).value
                if m:
                    _rid_mask = m
            if c:
                xcb.xcb_disconnect(c)
        except (OSError, AttributeError, ValueError):
            pass
    return _rid_mask


def same_client(a, b):
    """As duas janelas são do mesmo programa?"""
    m = _resource_mask()
    return (int(a) & ~m) == (int(b) & ~m)


def foreign_children(wid):
    """Filhas de wid criadas por outro programa. O Qt põe janelas auxiliares próprias dentro de uma janela nativa
    (ex.: "Qt NET_WM User Time Window" com Muffin/Mutter, do Linux Mint e do GNOME); elas não são a sessão."""
    return [k for k in children(wid) if not same_client(k, wid)]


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
    # RevertToParent: se a janela da sessão sumir ou for escondida, o teclado fica na aba (dentro do app) em vez
    # de ir para a raiz da tela, o que faz o gerenciador de janelas tirar o foco do app
    _lib.XSetInputFocus(_dpy, wid, 2, 0)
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


def remap(wid, parent=0, refocus=False):
    """Esconde e mostra a janela de novo. No FreeRDP isso pede ao servidor a tela inteira outra vez (a janela
    escondida suspende a imagem; ao reaparecer, o Windows manda tudo de novo): conserta a tela branca ou com
    pedaços velhos que às vezes fica depois de o Windows trocar de resolução.
    Se a janela escondida está com o teclado, o X manda o foco para a raiz da tela e o gerenciador de janelas
    (KWin, principalmente no Wayland) entende que o app perdeu o foco e não devolve mais: o teclado para de
    funcionar. Por isso o foco passa antes para `parent` (a aba, dentro da mesma janela) e volta logo depois."""
    if not _load() or not wid:
        return
    _lib.XUnmapWindow.argtypes = _lib.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    if refocus and parent:
        _lib.XSetInputFocus(_dpy, parent, 2, 0)  # RevertToParent, CurrentTime
    _lib.XUnmapWindow(_dpy, wid)
    _lib.XMapWindow(_dpy, wid)
    if refocus:
        _lib.XSetInputFocus(_dpy, wid, 2, 0)  # RevertToParent: se a sessão sumir, o foco fica na aba
    _lib.XFlush(_dpy)


# ------------------------------------------------------------------ eventos de teclado da janela embutida
# Uma segunda conexão com o X, só para *escutar* teclas e foco da janela do FreeRDP (vários programas podem
# escutar as teclas de uma mesma janela; o FreeRDP continua recebendo tudo normalmente).
KeyPress, KeyRelease, FocusIn, FocusOut = 2, 3, 9, 10
NotifyNormal, NotifyGrab, NotifyUngrab, NotifyWhileGrabbed = 0, 1, 2, 3
NotifyInferior, NotifyPointer = 2, 5
_KEY_MASK = (1 << 0) | (1 << 1) | (1 << 21)  # KeyPress, KeyRelease, FocusChange


class _XKeyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
                ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("x_root", ctypes.c_int), ("y_root", ctypes.c_int), ("state", ctypes.c_uint),
                ("keycode", ctypes.c_uint), ("same_screen", ctypes.c_int)]


class _XFocusEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("mode", ctypes.c_int),
                ("detail", ctypes.c_int)]


class _XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xkey", _XKeyEvent), ("xfocus", _XFocusEvent),
                ("pad", ctypes.c_long * 24)]


class KeyWatch:
    """Escuta teclas e foco de janelas (sem roubar nada). fileno() serve para um QSocketNotifier; events()
    devolve [(tipo, janela, keysym, modo, detalhe, sintético)]."""

    def __init__(self):
        self.dpy = None
        if not _load():
            return
        disp = os.environ.get("DISPLAY")
        self.dpy = _lib.XOpenDisplay(disp.encode() if disp else None) or None
        if self.dpy is None:
            return
        _lib.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        _lib.XPending.argtypes = [ctypes.c_void_p]
        _lib.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
        _lib.XConnectionNumber.argtypes = [ctypes.c_void_p]
        _lib.XLookupKeysym.argtypes = [ctypes.POINTER(_XKeyEvent), ctypes.c_int]
        _lib.XLookupKeysym.restype = ctypes.c_ulong

    def ok(self):
        return self.dpy is not None

    def fileno(self):
        return _lib.XConnectionNumber(self.dpy)

    def watch(self, wid, on=True):
        if self.dpy:
            _lib.XSelectInput(self.dpy, wid, _KEY_MASK if on else 0)
            _lib.XFlush(self.dpy)

    def events(self):
        out = []
        if not self.dpy:
            return out
        ev = _XEvent()
        while _lib.XPending(self.dpy):
            _lib.XNextEvent(self.dpy, ctypes.byref(ev))
            t = ev.type
            if t in (KeyPress, KeyRelease):
                k = ev.xkey
                out.append((t, k.window, _lib.XLookupKeysym(ctypes.byref(k), 0), 0, 0, bool(k.send_event)))
            elif t in (FocusIn, FocusOut):
                f = ev.xfocus
                out.append((t, f.window, 0, f.mode, f.detail, bool(f.send_event)))
        return out

    def close(self):
        if self.dpy and _lib:
            _lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            _lib.XCloseDisplay(self.dpy)
            self.dpy = None


def send_key(wid, keysym, press=True, release=True):
    """Entrega um toque de tecla direto na janela (XSendEvent), sem depender do foco do teclado."""
    if not _load():
        return False
    _lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                ctypes.POINTER(_XEvent)]
    _lib.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    _lib.XKeysymToKeycode.restype = ctypes.c_ubyte
    _lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    _lib.XDefaultRootWindow.restype = ctypes.c_ulong
    kc = _lib.XKeysymToKeycode(_dpy, keysym)
    if not kc:
        return False
    for t, mask, on in ((KeyPress, 1 << 0, press), (KeyRelease, 1 << 1, release)):
        if not on:
            continue
        ev = _XEvent()
        k = ev.xkey
        k.type, k.send_event, k.display, k.window = t, 1, _dpy, wid
        k.root, k.subwindow, k.time = _lib.XDefaultRootWindow(_dpy), 0, 0
        k.x = k.y = k.x_root = k.y_root = 1
        k.state, k.keycode, k.same_screen = 0, kc, 1
        _lib.XSendEvent(_dpy, wid, 1, mask, ctypes.byref(ev))
    _lib.XFlush(_dpy)
    return True
