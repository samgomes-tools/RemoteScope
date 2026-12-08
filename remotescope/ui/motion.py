"""Animações da interface no jeito do Plasma 6: troca de página com esmaecer e deslizar, destaque da seleção que
desliza entre os itens das listas laterais (como no Kirigami) e aviso flutuante que sobe e some (como a
notificação passiva do Kirigami).

Respeitam a velocidade de animação do Plasma (Configurações do Sistema → Animações, "AnimationDurationFactor"
do kdeglobals; no mínimo, desligadas) e a opção "Animações da interface" do RemoteScope. Nada aqui toca as
sessões embutidas (FreeRDP, xterm): só páginas e listas do próprio app."""
import configparser
import os

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QEvent, QObject, QParallelAnimationGroup, QPoint,
                            QPropertyAnimation, QRect, QRectF, Qt, QTimer, QVariantAnimation)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QStackedWidget, QWidget

from . import theme

_enabled = True
_factor = None


def set_enabled(on):
    global _enabled
    _enabled = bool(on)


def _kde_factor():
    """Velocidade das animações escolhida no Plasma (1 = normal, 0 = desligadas)."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    paths = [p for p in theme._kdeglobals_paths() if os.path.isfile(p)]
    try:
        cp.read(list(reversed(paths)), encoding="utf-8")
        return max(0.0, min(4.0, float(cp.get("KDE", "AnimationDurationFactor", fallback="1"))))
    except (configparser.Error, ValueError, UnicodeDecodeError):
        return 1.0


def duration(ms):
    """Duração ajustada à velocidade do Plasma; 0 quando as animações estão desligadas."""
    global _factor
    if not _enabled:
        return 0
    if _factor is None:
        _factor = _kde_factor()
    return int(ms * _factor)


def _overlay(host, pm, pos=QPoint(0, 0)):
    lb = QLabel(host)
    lb.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    lb.setPixmap(pm)
    lb.setGeometry(QRect(pos, pm.deviceIndependentSize().toSize()))
    lb.show()
    lb.raise_()
    return lb


def crossfade(host, ms=170, slide=0):
    """Tira uma foto do widget agora e a esmaece por cima do conteúdo novo (que é trocado logo depois desta
    chamada). slide: quantos pixels a foto anda para a esquerda enquanto some (troca de página)."""
    d = duration(ms)
    if not d or not host.isVisible() or host.width() < 2:
        return
    old = getattr(host, "_fade_overlay", None)
    if old is not None:  # trocou de novo no meio: a foto nova já inclui a anterior
        old.deleteLater()
    pm = host.grab()
    lb = _overlay(host, pm)
    host._fade_overlay = lb
    eff = QGraphicsOpacityEffect(lb)
    lb.setGraphicsEffect(eff)
    grp = QParallelAnimationGroup(lb)
    a = QPropertyAnimation(eff, b"opacity", grp)
    a.setDuration(d)
    a.setStartValue(1.0)
    a.setEndValue(0.0)
    a.setEasingCurve(QEasingCurve.OutCubic)
    grp.addAnimation(a)
    if slide:
        m = QPropertyAnimation(lb, b"pos", grp)
        m.setDuration(d)
        m.setStartValue(QPoint(0, 0))
        m.setEndValue(QPoint(-slide, 0))
        m.setEasingCurve(QEasingCurve.OutCubic)
        grp.addAnimation(m)

    def done():
        if getattr(host, "_fade_overlay", None) is lb:
            host._fade_overlay = None
        lb.deleteLater()
    grp.finished.connect(done)
    grp.start(QAbstractAnimation.DeleteWhenStopped)


class FadeStack(QStackedWidget):
    """QStackedWidget que troca de página com um esmaecer curto e um leve deslizar, como as Configurações do
    Sistema do Plasma 6."""

    def __init__(self, parent=None, ms=190, slide=24):
        super().__init__(parent)
        self._ms, self._slide = ms, slide

    def setCurrentIndex(self, i):
        if i != self.currentIndex():
            crossfade(self, self._ms, self._slide)
        super().setCurrentIndex(i)
        self._keep_on_top()

    def setCurrentWidget(self, w):
        if w is not self.currentWidget():
            crossfade(self, self._ms, self._slide)
        super().setCurrentWidget(w)
        self._keep_on_top()

    def _keep_on_top(self):
        # a página nova sobe para a frente ao ser mostrada; a foto da antiga tem de ficar por cima dela
        lb = getattr(self, "_fade_overlay", None)
        if lb is not None:
            lb.raise_()


class SlidingHighlight(QObject):
    """Destaque da seleção que desliza de um item para o outro numa QListWidget (como as listas do Kirigami).
    A lista pinta o item selecionado sem fundo (ver modern_qss: Glide) e este objeto pinta o fundo arredondado
    por baixo dos itens, animando a posição."""

    def __init__(self, view, radius=6, inset=(6, 1)):
        super().__init__(view)
        self.view = view
        self.radius = radius
        self.inset = inset
        self.rect = None        # QRectF atual (coordenadas da viewport)
        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._step)
        view.setProperty("glide", True)
        view.viewport().installEventFilter(self)
        view.itemSelectionChanged.connect(self._moved)
        view.verticalScrollBar().valueChanged.connect(lambda *_: self._snap())

    def _target(self):
        items = self.view.selectedItems()
        if not items:
            return None
        r = QRectF(self.view.visualItemRect(items[0]))
        dx, dy = self.inset
        return r.adjusted(dx, dy, -dx, -dy)

    def _step(self, v):
        self.rect = v
        self.view.viewport().update()

    def _snap(self):
        self.anim.stop()
        self.rect = self._target()
        self.view.viewport().update()

    def _moved(self):
        # deixa a lista terminar de se arrumar (itens escondidos, rolagem) antes de medir
        QTimer.singleShot(0, self._go)

    def _go(self):
        new = self._target()
        d = duration(220)
        if new is not None and self.rect is None and d and self.view.isVisible():
            # a lista não tinha seleção: o destaque aparece crescendo do meio do item
            self.rect = new.adjusted(new.width() * 0.1, new.height() * 0.35, -new.width() * 0.1, -new.height() * 0.35)
        if new is None or self.rect is None or not d or not self.view.isVisible():
            self.anim.stop()
            self.rect = new
            self.view.viewport().update()
            return
        self.anim.stop()
        self.anim.setDuration(d)
        self.anim.setStartValue(QRectF(self.rect))
        self.anim.setEndValue(new)
        self.anim.start()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Paint:
            if self.anim.state() != QAbstractAnimation.Running:
                self.rect = self._target()  # acompanha mudanças sem animação (lista refeita, redimensionada)
            if self.rect is not None:
                p = QPainter(obj)
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                col = QColor(theme.ACCENT)
                col.setAlphaF(0.24)
                p.setBrush(col)
                p.drawRoundedRect(self.rect, self.radius, self.radius)
                p.end()
        elif t == QEvent.Resize:
            self._snap()
        return False


class Toast(QWidget):
    """Aviso flutuante no rodapé da janela (a notificação passiva do Kirigami): sobe esmaecendo, fica alguns
    segundos e desce sumindo. Clicar fecha."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WA_StyledBackground, True)
        from PySide6.QtWidgets import QHBoxLayout
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 9, 16, 9)
        self.label = QLabel()
        self.label.setObjectName("ToastText")
        self.label.setWordWrap(True)
        lay.addWidget(self.label)
        self.eff = QGraphicsOpacityEffect(self)
        self.eff.setOpacity(0.0)
        self.setGraphicsEffect(self.eff)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.dismiss)
        self.group = None
        self.bottom_margin = 40
        self.hide()

    def _place(self, lift=0):
        p = self.parentWidget()
        w = min(max(self.label.sizeHint().width() + 34, 260), int(p.width() * 0.7))
        self.setFixedWidth(w)
        h = self.heightForWidth(w) if self.hasHeightForWidth() else self.sizeHint().height()
        self.resize(w, h)
        return QPoint((p.width() - w) // 2, p.height() - h - self.bottom_margin + lift)

    def show_text(self, text, ms=4000):
        self.label.setText(text)
        self.timer.start(ms)
        end = self._place()
        self.raise_()
        if self.group:
            self.group.stop()
        d = duration(220)
        self.show()
        if not d:
            self.move(end)
            self.eff.setOpacity(1.0)
            return
        start = end + QPoint(0, 14) if self.eff.opacity() < 0.5 else self.pos()
        self._run(start, end, self.eff.opacity(), 1.0, d)

    def dismiss(self):
        if not self.isVisible():
            return
        d = duration(200)
        if not d:
            self.hide()
            return
        self._run(self.pos(), self.pos() + QPoint(0, 14), self.eff.opacity(), 0.0, d, then=self.hide)

    def _run(self, p0, p1, o0, o1, d, then=None):
        if self.group:
            self.group.stop()
        g = QParallelAnimationGroup(self)
        a = QPropertyAnimation(self, b"pos", g)
        a.setDuration(d)
        a.setStartValue(p0)
        a.setEndValue(p1)
        a.setEasingCurve(QEasingCurve.OutCubic)
        b = QPropertyAnimation(self.eff, b"opacity", g)
        b.setDuration(d)
        b.setStartValue(o0)
        b.setEndValue(o1)
        g.addAnimation(a)
        g.addAnimation(b)
        if then:
            g.finished.connect(then)
        self.group = g
        g.start()

    def reposition(self):
        if self.isVisible() and (self.group is None or self.group.state() != QAbstractAnimation.Running):
            self.move(self._place())

    def mousePressEvent(self, ev):
        self.timer.stop()
        self.dismiss()
