"""Miniaturas das sessões (última imagem de cada conexão), em ~/.local/share/remotescope/thumbs."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

from ..core import paths

W, H = 480, 270
_cache = {}


_DIR = None


def _dir():
    global _DIR
    if _DIR is None or not os.path.isdir(_DIR):  # cria a pasta uma vez só, não a cada miniatura
        _DIR = os.path.join(paths.data_dir(), "thumbs")
        os.makedirs(_DIR, exist_ok=True)
    return _DIR


def path(cid):
    return os.path.join(_dir(), f"{cid}.jpg")


_pool = None


def save_async(cid, img, done=None):
    """Reduz e grava a miniatura numa thread (a redução suavizada e o JPEG travavam a interface por
    dezenas de milissegundos a cada captura). done(ok) é chamado na thread da interface."""
    global _pool
    import concurrent.futures
    if img is None or img.isNull():
        return
    if _pool is None:
        _pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="thumbs")
    fut = _pool.submit(save, cid, img)
    if done is not None:
        from PySide6.QtCore import QObject, Signal

        class _N(QObject):
            fired = Signal(bool)
        n = _N()
        n.fired.connect(lambda ok: (done(ok), n.deleteLater()))
        _NOTIFIERS.add(n)
        fut.add_done_callback(lambda f: (n.fired.emit(bool(f.result()) if not f.exception() else False),
                                         _NOTIFIERS.discard(n)))


_NOTIFIERS = set()


def save(cid, img):
    """Guarda uma versão pequena (JPEG ~20 KB) da imagem da sessão."""
    if img is None or img.isNull() or img.width() < 50:
        return False
    if is_blank(img):
        return False  # tela ainda preta (conectando, reconectando, janela escondida): mantém a miniatura anterior
    small = img.scaled(W, H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ok = small.save(path(cid), "JPG", 82)
    _cache.pop(cid, None)
    return ok


def is_blank(img):
    """Imagem quase toda preta (ou de uma cor só)?"""
    tiny = img.scaled(48, 27, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    seen, bright = set(), 0
    for y in range(tiny.height()):
        for x in range(tiny.width()):
            c = tiny.pixel(x, y) & 0xFFFFFF
            seen.add(c >> 4 & 0x0F0F0F)  # agrupa cores parecidas
            if ((c >> 16) & 255) + ((c >> 8) & 255) + (c & 255) > 60:
                bright += 1
    return bright < 15 or len(seen) < 3


def remove(cid):
    _cache.pop(cid, None)
    try:
        os.unlink(path(cid))
    except OSError:
        pass


def pixmap(cid, w, h):
    p = path(cid)
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return None
    key = (mt, w, h)
    hit = _cache.get(cid)
    if hit and hit[0] == key:
        return hit[1]
    pm = QPixmap(p)
    if pm.isNull():
        return None
    pm = pm.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    _cache[cid] = (key, pm)
    return pm


def tooltip(cid):
    p = path(cid)
    return f'<img src="{p}" width="320">' if os.path.exists(p) else ""
