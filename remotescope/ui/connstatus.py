"""Indicador da conexão na barra da sessão (canto direito): barras de sinal e o ping colorido."""
import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from . import theme
from .connanim import SignalBars
from ..core import monitor


def bars_for(ms):
    """Barras acesas pelo tempo de resposta."""
    if ms is None:
        return 0
    if ms <= 40:
        return 4
    if ms <= 100:
        return 3
    if ms <= 200:
        return 2
    return 1


def color_for(ms, unstable=False):
    """Cor pelo tempo de resposta: verde até 100 ms, amarelo até 200 ms, vermelho acima (ou sem resposta).
    Com perdas (instável), nunca fica verde."""
    if ms is None or ms > 200:
        return theme.ERROR
    if ms > 100 or unstable:
        return theme.WARN
    return theme.GREEN


def fmt_duration(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class ConnIndicator(QFrame):
    """Mostra o estado da sessão aberta: conectando (barras acendendo em sequência), conectado com o ping
    (as barras acesas e a cor acompanham o tempo de resposta: verde até 100 ms, amarelo até 200 ms, vermelho
    acima) ou desconectado."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ConnIndicator")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 11, 3)
        lay.setSpacing(6)
        self.bars = SignalBars()
        lay.addWidget(self.bars)
        self.text = QLabel()
        self.text.setTextFormat(Qt.RichText)
        lay.addWidget(self.text)
        self.setFixedHeight(32)
        # largura fixa (a do texto mais comprido): a barra não pula quando o texto muda
        from PySide6.QtGui import QFont, QFontMetrics
        f = QFont(self.font())
        f.setBold(True)
        fm = QFontMetrics(f)
        self.text.setFixedWidth(max(fm.horizontalAdvance(t) for t in
                                    ("Reconectando…", "Desconectado", "sem resposta", "9999 ms")) + 4)
        self.session = None
        self._color = None
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._tip)
        self.hide()

    def _style(self, color):
        if color == self._color:
            return
        self._color = color
        self.setStyleSheet(f"QFrame#ConnIndicator {{ border: 1px solid {theme.alpha(color, 0.35)}; border-radius: 6px;"
                           f" background: {theme.alpha(color, 0.08)}; }}"
                           f" QFrame#ConnIndicator QLabel {{ background: transparent; border: none; }}")

    def update_from(self, session, st):
        """session: a sessão da aba atual; st: o resultado do monitor (ou None)."""
        self.session = session
        state = session.state
        if state in ("connecting", "reconnecting"):
            color = theme.ACCENT if state == "connecting" else theme.WARN
            self.bars.set_state(4, color, sweeping=True)
            label = "Conectando…" if state == "connecting" else "Reconectando…"
            self.text.setText(f"<span style='color:{color}; font-weight:600'>{label}</span>")
        elif state in ("connected", "external"):
            if st is None or st.state == monitor.CHECKING or not st.hist:
                color = theme.GREEN
                self.bars.set_state(4, color)
                self.text.setText(f"<span style='color:{color}; font-weight:600'>Conectado</span>")
            else:
                ms = st.last if st.state != monitor.OFFLINE else None
                unstable = st.state == monitor.UNSTABLE
                color = color_for(ms, unstable)
                lvl = bars_for(ms)
                if unstable:
                    lvl = min(lvl, 2) or 1
                self.bars.set_state(lvl, color)
                txt = monitor.fmt_ms(ms) if ms is not None else "sem resposta"
                self.text.setText(f"<span style='color:{color}; font-weight:600'>{html.escape(txt)}</span>")
        else:
            color = theme.ERROR if state == "error" else theme.MUTED
            self.bars.set_state(0, color)
            label = "Erro" if state == "error" else "Desconectado"
            self.text.setText(f"<span style='color:{color}; font-weight:600'>{label}</span>")
        self._style(color)
        self._st = st
        self._tip()
        if not self.clock.isActive():
            self.clock.start()

    def _tip(self):
        s = self.session
        if s is None or not self.isVisible():
            return
        c = s.conn
        lines = [f"{c.title()} — {c.protocol} {c.address()}"]
        if s.state == "connected" and s.connected_at:
            lines.append(f"Conectado há {fmt_duration(time.time() - s.connected_at)}")
        elif s.state in ("connecting", "reconnecting"):
            lines.append("Conectando…" if s.state == "connecting" else "Reconectando…")
        st = getattr(self, "_st", None)
        if st is not None and st.hist:
            oks = [h for h in st.hist if h is not None]
            avg = f" · média {monitor.fmt_ms(sum(oks) / len(oks))}" if oks else ""
            lines.append(f"Rede: {monitor.LABEL[st.state]}" +
                         (f", {monitor.fmt_ms(st.last)}" if st.last is not None and st.state != monitor.OFFLINE else "")
                         + avg)
            lines.append(f"{len(st.hist)} testes recentes, {st.loss()} sem resposta"
                         + (" (pelo túnel SSH)" if st.via_tunnel else ""))
        elif s.state == "connected":
            lines.append("Tempo de resposta: medindo…")
        self.setToolTip("\n".join(lines))

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.clock.stop()
