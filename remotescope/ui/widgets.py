"""Widgets de apoio: logo, ícones de protocolo, linhas chave/valor e cartões."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme

from ..core.profiles import PROTO_COLOR


def _pen(color, w):
    return QPen(QColor(color), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _logo_janela(p, size):
    """Janela de app com a tela remota dentro e o ponteiro do mouse: o computador remoto numa aba."""
    p.setRenderHint(QPainter.Antialiasing)
    s = float(size)
    body = QPainterPath()
    body.addRoundedRect(QRectF(s * .06, s * .1, s * .88, s * .8), s * .1, s * .1)
    p.fillPath(body, QColor("#31363b"))
    p.save()
    p.setClipPath(body)
    p.fillRect(QRectF(s * .06, s * .1, s * .88, s * .17), QColor("#3daee9"))
    p.restore()
    p.setPen(Qt.NoPen)
    for i in range(3):
        p.setBrush(QColor(255, 255, 255, 230 - i * 60))
        p.drawEllipse(QPointF(s * (.17 + i * .08), s * .185), s * .028, s * .028)
    g = QLinearGradient(0, s * .34, 0, s * .82)
    g.setColorAt(0, QColor("#1abc9c"))
    g.setColorAt(1, QColor("#16a085"))
    p.setBrush(g)
    p.drawRoundedRect(QRectF(s * .14, s * .34, s * .72, s * .48), s * .04, s * .04)
    arrow = QPolygonF([QPointF(s * .44, s * .42), QPointF(s * .44, s * .72), QPointF(s * .51, s * .65),
                       QPointF(s * .56, s * .76), QPointF(s * .61, s * .74), QPointF(s * .56, s * .63),
                       QPointF(s * .66, s * .62)])
    p.setPen(_pen("#1b1e20", max(1.0, s * .022)))
    p.setBrush(QColor("#ffffff"))
    p.drawPolygon(arrow)


def paint_logo(p, size):
    """Logo do RemoteScope: janela com a tela remota e o ponteiro do mouse."""
    _logo_janela(p, size)


def logo_pixmap(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_logo(p, size)
    p.end()
    return pm


def app_icon():
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(logo_pixmap(sz))
    return ic


_PM_CACHE = {}
_IC_CACHE = {}


def proto_pixmap(proto, size=54, dim=False):
    """Versão em cache (o desenho é sempre o mesmo para protocolo/tamanho)."""
    k = (proto, size, dim)
    pm = _PM_CACHE.get(k)
    if pm is None:
        pm = _PM_CACHE[k] = _draw_proto_pixmap(proto, size, dim)
    return pm


def _draw_proto_pixmap(proto, size=54, dim=False):
    """Pictograma do protocolo, desenhado reto (sem degradê nem sigla):
    RDP = monitor com a área de trabalho remota, VNC = monitor com o ponteiro do mouse, SSH = terminal >_."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    k = size / 24.0
    R = lambda x, y, w, h: QRectF(x * k, y * k, w * k, h * k)  # noqa: E731
    P = lambda x, y: QPointF(x * k, y * k)  # noqa: E731
    col = QColor("#7b8794") if dim else QColor(PROTO_COLOR.get("SSH" if proto == "SFTP" else proto, theme.ACCENT))
    screen = QColor("#0e1620")
    white = QColor("#ffffff")
    p.setPen(Qt.NoPen)
    if proto == "SFTP":
        # pasta (arquivos pelo SSH): aba, corpo e a frente um pouco mais clara
        p.setBrush(col.darker(125))
        path = QPainterPath(P(2, 6.5))
        for x, y in ((2, 4.6), (3, 3.6), (9, 3.6), (11, 5.6), (21, 5.6), (22, 6.6), (22, 9), (2, 9)):
            path.lineTo(P(x, y))
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(col)
        p.drawRoundedRect(R(2, 7.6, 20, 13.4), 1.8 * k, 1.8 * k)
        pen = QPen(screen, max(1.0, 1.5 * k), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawPolyline(QPolygonF([P(9, 12), P(12, 15), P(15, 12)]))
        p.drawLine(P(12, 10), P(12, 15))
        p.drawLine(P(8.5, 18), P(15.5, 18))
    elif proto == "SSH":
        # janela de terminal: moldura colorida, barra de título e ">_" claro
        p.setBrush(col)
        p.drawRoundedRect(R(1.5, 3, 21, 18), 2.6 * k, 2.6 * k)
        p.setBrush(screen)
        p.drawRoundedRect(R(3, 7, 18, 12.5), 1.2 * k, 1.2 * k)
        p.setBrush(screen)
        for i, x in enumerate((4, 6.2, 8.4)):
            p.drawEllipse(R(x, 4.3, 1.5, 1.5))
        pen = QPen(col.lighter(125), max(1.0, 1.7 * k), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([P(6, 10.2), P(9, 13), P(6, 15.8)]))
        p.drawLine(P(10.8, 16), P(15.5, 16))
    else:
        # monitor com pé
        p.setBrush(col)
        p.drawRoundedRect(R(1.5, 3, 21, 14.5), 2.2 * k, 2.2 * k)
        p.drawRect(R(10.2, 17, 3.6, 2.6))
        p.drawRoundedRect(R(6.5, 19.2, 11, 2), 1 * k, 1 * k)
        p.setBrush(screen)
        p.drawRoundedRect(R(3.2, 4.7, 17.6, 11.1), 1 * k, 1 * k)
        if proto == "RDP":
            # área de trabalho remota: uma janela e a barra de tarefas
            p.setBrush(col.darker(160))
            p.drawRect(R(3.2, 13.6, 17.6, 2.2))
            p.setBrush(col)
            p.drawRoundedRect(R(5.4, 6.5, 9, 5.6), 0.6 * k, 0.6 * k)
            p.setBrush(col.lighter(140))
            p.drawRect(R(5.4, 6.5, 9, 1.4))
            p.setBrush(col.lighter(115))
            p.drawRoundedRect(R(4, 14.1, 2.2, 1.2), 0.3 * k, 0.3 * k)
        else:
            # ponteiro do mouse sobre a tela
            path = QPainterPath(P(9.5, 6))
            for x, y in ((9.5, 14.2), (11.6, 12.3), (13.1, 15.2), (14.6, 14.5), (13.1, 11.6), (15.9, 11.4)):
                path.lineTo(P(x, y))
            path.closeSubpath()
            p.setBrush(white)
            p.setPen(QPen(col.darker(150), max(0.8, 0.7 * k), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
    p.end()
    return pm


def proto_icon(proto, dim=False):
    ic = _IC_CACHE.get((proto, dim))
    if ic is None:
        ic = QIcon()
        for s in (16, 20, 24, 32):
            ic.addPixmap(proto_pixmap(proto, s, dim))
        _IC_CACHE[(proto, dim)] = ic
    return ic


def dot_icon(color, size=10):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QIcon(pm)


class KeyVal(QWidget):
    """Grade de pares chave (cinza) / valor."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        self.rows = {}

    def set(self, key, value, color=None):
        if key not in self.rows:
            k = QLabel(key)
            k.setObjectName("Key")
            v = QLabel()
            v.setObjectName("Val")
            v.setWordWrap(True)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            r = len(self.rows)
            self.grid.addWidget(k, r, 0, Qt.AlignTop)
            self.grid.addWidget(v, r, 1)
            self.rows[key] = (k, v)
        k, v = self.rows[key]
        v.setText(str(value) if value not in (None, "") else "—")
        v.setStyleSheet(f"color:{color};" if color else "")
        k.setVisible(True)
        v.setVisible(True)

    def hide_row(self, key):
        if key in self.rows:
            for w in self.rows[key]:
                w.setVisible(False)


def card(title=None):
    """Cartão com fundo de painel e título opcional em azul."""
    w = QWidget()
    w.setObjectName("Card")
    w.setAttribute(Qt.WA_StyledBackground, True)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("Section")
        lay.addWidget(t)
    return w, lay


def status_dot(state):
    colors = {"ok": theme.GREEN, "warn": theme.WARN, "error": theme.ERROR, "info": theme.ACCENT}
    ch = {"ok": "✓", "warn": "!", "error": "✕", "info": "ⓘ"}[state]
    bg = theme.alpha(colors[state], 0.16)  # funciona nos temas claro e escuro
    lb = QLabel(ch)
    lb.setFixedSize(40, 40)
    lb.setAlignment(Qt.AlignCenter)
    lb.setStyleSheet(f"background:{bg}; color:{colors[state]}; border-radius:20px; font-size:15pt; font-weight:800;")
    return lb


def hbox(*items, spacing=8, margins=(0, 0, 0, 0)):
    lay = QHBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        elif isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return lay
