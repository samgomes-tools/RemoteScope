"""Animações da conexão: a tela de "Conectando…" (este computador ── dados ──> computador remoto) e as barras de
sinal do indicador de status na barra da sessão."""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from . import icons, theme
from .widgets import proto_pixmap


def _col(c, a=1.0):
    q = QColor(c)
    q.setAlphaF(max(0.0, min(1.0, a)))
    return q


class _Animated(QWidget):
    """Base: um relógio de ~30 quadros por segundo que só anda enquanto o widget está visível."""
    FPS = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.t = 0.0
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / self.FPS))
        self._timer.timeout.connect(self._tick)

    def _tick(self):
        self.t = time.monotonic() - self._t0
        self.update()

    def animating(self):
        return True

    def _sync_timer(self):
        on = self.isVisible() and self.animating()
        if on and not self._timer.isActive():
            self._timer.start()
        elif not on and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._sync_timer()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._timer.stop()


class ConnectAnim(_Animated):
    """Este computador à esquerda, o remoto à direita; pacotes de dados correm pela linha e ondas pulsam no remoto.
    mode: "connecting" (azul), "reconnecting" (amarelo) ou "done" (verde, com o sinal de ok)."""

    def __init__(self, proto, parent=None):
        super().__init__(parent)
        self.proto = proto
        self.mode = "connecting"
        self.setFixedSize(560, 190)

    def set_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        cy = 78
        lx, rx = 90, w - 90
        acc = QColor({"done": theme.GREEN, "reconnecting": theme.WARN}.get(self.mode, theme.ACCENT))
        done = self.mode == "done"
        # ondas saindo do computador remoto
        for k in range(3):
            ph = (self.t * 0.55 + k / 3) % 1.0
            r = 38 + ph * 46
            p.setPen(QPen(_col(acc, (1 - ph) * (0.25 if done else 0.45)), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(rx, cy), r, r)
        # brilho atrás dos dois computadores
        for x in (lx, rx):
            g = QRadialGradient(QPointF(x, cy), 52)
            g.setColorAt(0, _col(acc, 0.22))
            g.setColorAt(1, _col(acc, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(QPointF(x, cy), 52, 52)
        a, b = lx + 46, rx - 46
        if done:
            p.setPen(QPen(_col(acc, 0.8), 3))
            p.drawLine(QPointF(a, cy), QPointF(b, cy))
        else:
            p.setPen(QPen(_col(theme.MUTED, 0.35), 2, Qt.DashLine))
            p.drawLine(QPointF(a, cy), QPointF(b, cy))
            # pacotes indo
            for k in range(4):
                ph = (self.t * 0.6 + k / 4) % 1.0
                x = a + (b - a) * ph
                fade = math.sin(ph * math.pi)
                p.setPen(Qt.NoPen)
                p.setBrush(_col(acc, 0.35 * fade))
                p.drawEllipse(QPointF(x, cy), 9, 9)
                p.setBrush(_col(acc, fade))
                p.drawEllipse(QPointF(x, cy), 4.5, 4.5)
            # resposta voltando, mais discreta
            for k in range(2):
                ph = (self.t * 0.45 + k / 2 + 0.25) % 1.0
                x = b - (b - a) * ph
                fade = math.sin(ph * math.pi)
                p.setBrush(_col(theme.TEXT, 0.5 * fade))
                p.drawEllipse(QPointF(x, cy + 9), 2.5, 2.5)
        # computadores
        p.drawPixmap(int(lx - 28), int(cy - 28), icons.icon("monitor", theme.TEXT, 56).pixmap(56, 56))
        p.drawPixmap(int(rx - 32), int(cy - 32), proto_pixmap(self.proto, 64))
        if done:  # selo verde de ok no meio da linha
            c = QPointF((a + b) / 2, cy)
            p.setPen(Qt.NoPen)
            p.setBrush(acc)
            p.drawEllipse(c, 15, 15)
            path = QPainterPath(QPointF(c.x() - 6.5, c.y() + 0.5))
            path.lineTo(c.x() - 2, c.y() + 5)
            path.lineTo(c.x() + 7, c.y() - 5)
            p.setPen(QPen(QColor("#ffffff"), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        # legendas
        f = QFont(self.font())
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(lx - 80, cy + 50, 160, 20), Qt.AlignCenter, "Este computador")
        p.drawText(QRectF(rx - 80, cy + 50, 160, 20), Qt.AlignCenter, "Computador remoto")
        p.end()


class SignalBars(_Animated):
    """Quatro barras de sinal. Conectado: acesas conforme o ping, com um brilho passando e um pulso a cada
    medição nova. Conectando: acendem uma a uma em sequência."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 22)
        self.level = 0           # 0 a 4 barras acesas
        self.color = theme.MUTED
        self.sweeping = False    # conectando / reconectando
        self._pulse_at = -10.0

    def set_state(self, level, color, sweeping=False):
        changed = (level, color, sweeping) != (self.level, self.color, self.sweeping)
        self.level, self.color, self.sweeping = level, color, sweeping
        if changed:
            self._sync_timer()
            self.update()

    def pulse(self):
        """Uma medição nova chegou: uma onda sai das barras."""
        self._pulse_at = time.monotonic() - self._t0
        self._sync_timer()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        col = QColor(self.color)
        # pulso: anel que cresce e some atrás das barras
        age = self.t - self._pulse_at
        if 0 <= age < 0.9:
            k = age / 0.9
            p.setPen(Qt.NoPen)
            p.setBrush(_col(col, 0.35 * (1 - k)))
            r = 4 + k * 12
            p.drawEllipse(QPointF(w / 2, h / 2), r, r)
        bw, gap = 4, 2
        x0 = (w - (4 * bw + 3 * gap)) / 2
        for i in range(4):
            bh = 5 + i * 4.5
            r = QRectF(x0 + i * (bw + gap), h - 2 - bh, bw, bh)
            if self.sweeping:
                ph = (self.t * 1.6 - i * 0.22) % 1.0
                a = 0.25 + 0.75 * max(0.0, math.sin(ph * math.pi))
                c = _col(col, a)
            elif i < self.level:
                # brilho passando pelas barras de vez em quando
                ph = (self.t * 0.5) % 1.6 - i * 0.12
                shine = max(0.0, math.sin(min(max(ph, 0), 1) * math.pi)) if 0 <= ph <= 1 else 0.0
                c = QColor(col).lighter(100 + int(45 * shine))
            else:
                c = _col(theme.MUTED, 0.28)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(r, 1.5, 1.5)
        p.end()
