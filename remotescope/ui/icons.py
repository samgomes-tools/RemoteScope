"""Ícones de linha desenhados pelo app (mesmo tamanho e alinhamento em qualquer distro, sem depender de fontes)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import theme

_cache = {}
# ícone equivalente do tema do sistema (Breeze); o desenho próprio fica de reserva
SYSTEM = {"plus": "list-add", "edit": "document-edit", "copy": "edit-copy", "delete": "edit-delete",
          "import": "document-import", "fullscreen": "view-fullscreen", "scale": "zoom-fit-best",
          "eye": "view-visible", "keyboard": "input-keyboard", "camera": "camera-photo",
          "keys": "preferences-desktop-keyboard", "folder": "folder-remote", "eject": "network-disconnect",
          "grid": "view-list-icons", "power": "system-shutdown", "play": "network-connect", "star": "emblem-favorite",
          "refresh": "view-refresh", "info": "help-about", "up": "go-up", "home": "go-home",
          "newfolder": "folder-new", "monitor": "video-display", "search": "edit-find", "pin": "window-pin", "minimize": "window-minimize",
          "menu": "application-menu", "settings": "configure", "diag": "tools-report-bug",
          "all": "network-workgroup", "recent": "document-open-recent", "group": "folder", "close": "tab-close", "list": "view-list-details", "back": "go-previous",
          "network": "network-wired"}


def _draw(name, p, s):
    """Desenha o ícone num quadrado de 16 unidades (escalado para s)."""
    k = s / 16.0
    P = lambda x, y: QPointF(x * k, y * k)  # noqa: E731
    R = lambda x, y, w, h: QRectF(x * k, y * k, w * k, h * k)  # noqa: E731

    def poly(*pts, close=False):
        path = QPainterPath(P(*pts[0]))
        for pt in pts[1:]:
            path.lineTo(P(*pt))
        if close:
            path.closeSubpath()
        p.drawPath(path)

    if name == "plus":
        poly((8, 2.5), (8, 13.5)); poly((2.5, 8), (13.5, 8))
    elif name == "edit":
        poly((3, 13), (3.5, 10.5), (11, 3), (13, 5), (5.5, 12.5), close=True); poly((9.5, 4.5), (11.5, 6.5))
    elif name == "copy":
        p.drawRoundedRect(R(5.5, 5.5, 8, 8), k, k); poly((3.5, 10.5), (2.5, 10.5), (2.5, 2.5), (10.5, 2.5), (10.5, 3.5))
    elif name == "delete":
        poly((3.5, 3.5), (12.5, 12.5)); poly((12.5, 3.5), (3.5, 12.5))
    elif name == "import":
        poly((8, 2), (8, 10)); poly((4.5, 6.5), (8, 10), (11.5, 6.5)); poly((2.5, 11), (2.5, 13.5), (13.5, 13.5), (13.5, 11))
    elif name == "fullscreen":
        for (a, b, c) in (((2.5, 6), (2.5, 2.5), (6, 2.5)), ((10, 2.5), (13.5, 2.5), (13.5, 6)),
                          ((13.5, 10), (13.5, 13.5), (10, 13.5)), ((6, 13.5), (2.5, 13.5), (2.5, 10))):
            poly(a, b, c)
    elif name == "scale":
        poly((3, 13), (13, 3)); poly((8.5, 3), (13, 3), (13, 7.5)); poly((3, 8.5), (3, 13), (7.5, 13))
    elif name == "eye":
        path = QPainterPath(P(1.5, 8))
        path.quadTo(P(8, 1.5), P(14.5, 8))
        path.quadTo(P(8, 14.5), P(1.5, 8))
        p.drawPath(path)
        p.drawEllipse(R(6, 6, 4, 4))
    elif name == "keyboard":
        p.drawRoundedRect(R(1.5, 4, 13, 8.5), k, k)
        for x in (4, 6.7, 9.3, 12):
            p.drawPoint(P(x, 6.8))
        poly((5, 10), (11, 10))
    elif name == "camera":
        p.drawRoundedRect(R(1.5, 4.5, 13, 9), k, k); p.drawEllipse(R(5.5, 6.5, 5, 5)); poly((5.5, 4.5), (6.5, 2.5), (9.5, 2.5), (10.5, 4.5))
    elif name == "keys":
        p.drawRoundedRect(R(1.5, 3.5, 5.5, 5.5), k, k); p.drawRoundedRect(R(9, 3.5, 5.5, 5.5), k, k)
        p.drawRoundedRect(R(5.25, 9.5, 5.5, 4), k, k)
    elif name == "folder":
        poly((1.5, 13), (1.5, 3), (6, 3), (7.5, 5), (14.5, 5), (14.5, 13), close=True)
    elif name == "eject":
        poly((3, 9), (8, 3), (13, 9), close=True); poly((3, 12.5), (13, 12.5))
    elif name == "back":
        poly((13.5, 8), (3, 8)); poly((7.5, 3.5), (3, 8), (7.5, 12.5))
    elif name == "list":
        for y in (3.5, 8, 12.5):
            poly((1.5, y), (3, y)); poly((5, y), (14.5, y))
    elif name == "grid":
        for x in (2, 9):
            for y in (2, 9):
                p.drawRect(R(x, y, 5, 5))
    elif name == "power":
        path = QPainterPath()
        path.arcMoveTo(R(2.5, 3, 11, 11), 120)
        path.arcTo(R(2.5, 3, 11, 11), 120, 300)
        p.drawPath(path); poly((8, 1.5), (8, 8))
    elif name == "play":
        p.setBrush(p.pen().color()); poly((4.5, 2.5), (13, 8), (4.5, 13.5), close=True); p.setBrush(Qt.NoBrush)
    elif name == "star":
        import math
        pts = []
        for i in range(10):
            r = 6.3 if i % 2 == 0 else 2.7
            a = -math.pi / 2 + i * math.pi / 5
            pts.append((8 + r * math.cos(a), 8.5 + r * math.sin(a)))
        poly(*pts, close=True)
    elif name == "refresh":
        path = QPainterPath()
        path.arcMoveTo(R(2.5, 2.5, 11, 11), 40)
        path.arcTo(R(2.5, 2.5, 11, 11), 40, 290)
        p.drawPath(path); poly((13.2, 2.8), (12.8, 6.6), (9.1, 5.9))
    elif name == "info":
        p.drawEllipse(R(2, 2, 12, 12)); poly((8, 7), (8, 11.5)); p.drawPoint(P(8, 4.8))
    elif name == "up":
        poly((8, 13), (8, 3)); poly((4, 7), (8, 3), (12, 7))
    elif name == "home":
        poly((2, 8), (8, 2.5), (14, 8)); poly((4, 7), (4, 13.5), (12, 13.5), (12, 7))
    elif name == "newfolder":
        poly((1.5, 13), (1.5, 3), (6, 3), (7.5, 5), (14.5, 5), (14.5, 13), close=True); poly((8, 7), (8, 11)); poly((6, 9), (10, 9))
    elif name == "monitor":
        p.drawRoundedRect(R(1.5, 2.5, 13, 9), k, k); poly((8, 11.5), (8, 13.5)); poly((5, 13.5), (11, 13.5))
    elif name == "pin":
        # alfinete: cabeça, corpo e ponta
        p.drawEllipse(R(5.5, 1.8, 5, 5))
        poly((6.4, 6.4), (5.2, 10), (10.8, 10), (9.6, 6.4))
        poly((8, 10), (8, 14.5))
    elif name == "user":
        p.drawEllipse(R(5, 2, 6, 6)); poly((2.5, 14), (3.5, 11), (6, 9.5), (10, 9.5), (12.5, 11), (13.5, 14))
    elif name == "lock":
        p.drawRoundedRect(R(3, 7, 10, 7.5), k, k); poly((5.2, 7), (5.2, 5), (6.2, 3), (9.8, 3), (10.8, 5), (10.8, 7))
    elif name == "ok":
        poly((3, 8.5), (6.5, 12), (13, 4.5))
    elif name == "minimize":
        poly((3.5, 11.5), (12.5, 11.5))
    elif name == "menu":
        poly((2.5, 4), (13.5, 4)); poly((2.5, 8), (13.5, 8)); poly((2.5, 12), (13.5, 12))
    elif name == "close":
        poly((4.5, 4.5), (11.5, 11.5)); poly((11.5, 4.5), (4.5, 11.5))
    elif name in ("settings", "diag"):
        p.drawEllipse(R(5, 5, 6, 6)); poly((8, 1.5), (8, 4)); poly((8, 12), (8, 14.5)); poly((1.5, 8), (4, 8)); poly((12, 8), (14.5, 8))
    elif name in ("all", "group"):
        p.drawRoundedRect(R(2.5, 4.5, 11, 8.5), k, k); poly((2.5, 4.5), (2.5, 3), (6.5, 3), (7.5, 4.5))
    elif name == "recent":
        p.drawEllipse(R(2.5, 2.5, 11, 11)); poly((8, 5), (8, 8), (10.5, 9.5))
    elif name == "network":
        p.drawRoundedRect(R(5.5, 1.5, 5, 4), 0.6 * k, 0.6 * k); poly((8, 5.5), (8, 8))
        poly((3, 10.5), (3, 8), (13, 8), (13, 10.5))
        p.drawRoundedRect(R(0.5, 10.5, 5, 4), 0.6 * k, 0.6 * k); p.drawRoundedRect(R(10.5, 10.5, 5, 4), 0.6 * k, 0.6 * k)
    elif name == "search":
        p.drawEllipse(R(2, 2, 8.5, 8.5)); poly((9.5, 9.5), (14, 14))


def icon(name, color=None, size=16, system=True):
    """Ícone do tema do sistema (Breeze); se o tema não tiver, desenha um de linha na cor do texto.
    Uma cor explícita (ex.: vermelho de Desconectar) força o desenho próprio nessa cor."""
    key = (name, color, size, system, theme.ICONS, theme.TITLE, theme.ICON_STYLE)
    if key in _cache:
        return _cache[key]
    sysname = SYSTEM.get(name) if system and color is None and theme.ICON_STYLE != "lines" else None
    if sysname and QIcon.hasThemeIcon(sysname):
        _cache[key] = QIcon.fromTheme(sysname)
        return _cache[key]
    color = color or theme.TITLE or "#232629"
    ic = QIcon()
    for c, mode in ((color, QIcon.Normal), (color, QIcon.Active), (theme.mix(theme.BG or "#202326", color, 0.4), QIcon.Disabled)):
        for scale in (1, 2):
            s = size * scale
            pm = QPixmap(s, s)
            pm.fill(Qt.transparent)
            pm.setDevicePixelRatio(scale)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(1 / scale, 1 / scale)
            pen = QPen(QColor(c), 1.55 * scale * size / 16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            _draw(name, p, s)
            p.end()
            ic.addPixmap(pm, mode)
    _cache[key] = ic
    return ic
