"""Avisos e janela de atualização: mostra a versão nova, baixa o AppImage, troca o arquivo e reinicia o app."""
import threading
import time

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QTextBrowser, QToolButton, QVBoxLayout,
                               QWidget)

from . import icons, theme
from .kit import Dialog, InlineMessage, btn
from ..app import VERSION
from ..core import update


def fmt_mb(b):
    return f"{b / 1048576:.1f} MB".replace(".", ",")


def fmt_date(iso):
    """"2026-12-08" -> "08/12/2026" ("" se não der)."""
    parts = (iso or "").split("-")
    return "/".join(reversed(parts)) if len(parts) == 3 else ""


def fmt_eta(sec):
    sec = int(sec + 0.5)
    if sec < 60:
        return f"{max(sec, 1)} s"
    return f"{sec // 60} min {sec % 60:02d} s"


def badge(kind, size=36):
    """Círculo colorido com um símbolo branco: "update" (seta para baixo, cor de destaque) ou "ok" (verde)."""
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.GREEN if kind == "ok" else theme.ACCENT))
    p.drawEllipse(QRectF(0, 0, size, size))
    pen = QPen(QColor("#ffffff"), size / 14)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    u = size / 16
    if kind == "ok":
        p.drawPolyline([QPointF(4.6 * u, 8.4 * u), QPointF(7 * u, 10.8 * u),
                        QPointF(11.6 * u, 5.6 * u)])
    else:
        p.drawLine(QPointF(8 * u, 4.2 * u), QPointF(8 * u, 10.4 * u))
        p.drawPolyline([QPointF(5.4 * u, 7.9 * u), QPointF(8 * u, 10.5 * u),
                        QPointF(10.6 * u, 7.9 * u)])
        p.drawLine(QPointF(5 * u, 12.3 * u), QPointF(11 * u, 12.3 * u))
    p.end()
    return pm


def _small_headings(doc):
    """Títulos das notas no tamanho do texto, só em negrito: é uma lista de mudanças, não uma página."""
    from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor
    b = doc.begin()
    while b.isValid():
        if b.blockFormat().headingLevel():
            c = QTextCursor(b)
            c.movePosition(QTextCursor.StartOfBlock)
            c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
            f = QTextCharFormat()
            f.setFontPointSize(doc.defaultFont().pointSizeF())
            f.setFontWeight(QFont.DemiBold)
            f.setProperty(QTextCharFormat.FontSizeAdjustment, 0)
            c.mergeCharFormat(f)
            bf = b.blockFormat()
            bf.setTopMargin(8 if b != doc.begin() else 0)
            bf.setBottomMargin(2)
            c.setBlockFormat(bf)
        b = b.next()


def summary(info):
    """"Você usa a 2.7.0 · 92,0 MB · publicada em 08/12/2026"."""
    bits = [f"Você usa a {VERSION}"]
    if info.get("size"):
        bits.append(fmt_mb(info["size"]))
    if fmt_date(info.get("published")):
        bits.append(f"publicada em {fmt_date(info['published'])}")
    return " · ".join(bits)


class _Sig(QObject):
    progress = Signal(int, int)
    finished = Signal(str, str)  # arquivo baixado, erro ("cancelado" se o usuário interrompeu)


class UpdateBanner(QWidget):
    """Aviso de versão nova abaixo da barra de ferramentas: o que mudou e o botão de atualizar."""
    details = Signal()
    update_now = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("UpdateBanner")
        self.setAttribute(Qt.WA_StyledBackground, True)
        l = QHBoxLayout(self)
        l.setContentsMargins(12, 8, 8, 8)
        l.setSpacing(12)
        self.icon = QLabel()
        l.addWidget(self.icon)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title = QLabel()
        self.title.setObjectName("UpdTitle")
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        col.addWidget(self.title)
        col.addWidget(self.sub)
        l.addLayout(col, 1)
        self.b_notes = btn("Novidades", None, self.details.emit)
        self.b_go = btn("Atualizar agora", "primary", self.update_now.emit)
        self.b_go.setIcon(icons.icon("import", "#ffffff"))
        l.addWidget(self.b_notes)
        l.addWidget(self.b_go)
        x = QToolButton()
        x.setAutoRaise(True)
        x.setIcon(icons.icon("close"))
        x.setToolTip("Lembrar depois (o aviso volta na próxima vez que o app abrir)")
        x.clicked.connect(self.hide)
        l.addWidget(x)
        self.hide()

    def set_info(self, info, can_install=True):
        self.icon.setPixmap(badge("update", 34))
        self.title.setText(f"RemoteScope {info['version']} disponível")
        hl = update.highlights(info.get("notes"), 1)
        sub = summary(info) + (f" · Novidade: {hl[0]}" if hl else "")
        self._full = sub
        self._elide()
        self.sub.setToolTip("\n".join("• " + h for h in update.highlights(info.get("notes"), 8)))
        self.b_go.setText("Atualizar agora" if can_install else "Baixar…")

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._elide()

    def _elide(self):
        # corta o resumo com "…" em vez de alargar a janela
        w = self.width() - 420  # ícone, botões e margens
        self.sub.setText(self.sub.fontMetrics().elidedText(getattr(self, "_full", ""), Qt.ElideRight, max(120, w)))
        self.sub.setMinimumWidth(1)


class UpdatePill(QToolButton):
    """Selo na barra de status quando há versão nova."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("UpdPill")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setIcon(icons.icon("import", "#ffffff"))
        self.hide()

    def set_info(self, info):
        self.setText(f"Atualizar para {info['version']}")
        self.setToolTip(f"O RemoteScope {info['version']} está disponível (você usa a {VERSION}). Clique para ver "
                        "as novidades e atualizar.")
        self.show()


class UpdateDialog(Dialog):
    """Oferece a versão nova. No AppImage, atualiza sozinho; fora dele, leva à página do GitHub."""

    def __init__(self, parent, info, start=False):
        super().__init__(parent, "Atualização do RemoteScope", "", width=560)
        self.info = info
        self.target = update.appimage_path()
        self.problem = update.self_update_problem(info, self.target)
        self.downloaded = ""
        self._cancel = False
        self._t0 = 0.0
        self.sig = _Sig(self)
        self.sig.progress.connect(self._progress)
        self.sig.finished.connect(self._finished)

        # cabeçalho: selo, título, versão atual -> nova, tamanho e data
        head = QHBoxLayout()
        head.setSpacing(14)
        self.badge = QLabel()
        self.badge.setPixmap(badge("update", 48))
        self.badge.setAlignment(Qt.AlignTop)
        head.addWidget(self.badge)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.title = QLabel("Nova versão disponível")
        self.title.setObjectName("UpdBig")
        col.addWidget(self.title)
        vers = QHBoxLayout()
        vers.setSpacing(6)
        old = QLabel(VERSION)
        old.setObjectName("VerOld")
        arrow = QLabel("→")
        arrow.setObjectName("Muted")
        new = QLabel(info["version"])
        new.setObjectName("VerNew")
        for w in (old, arrow, new):
            vers.addWidget(w)
        meta = " · ".join(b for b in (fmt_mb(info["size"]) if info.get("size") else "",
                                      f"publicada em {fmt_date(info.get('published'))}"
                                      if fmt_date(info.get("published")) else "") if b)
        self.meta = QLabel(meta)
        self.meta.setObjectName("Muted")
        vers.addSpacing(6)
        vers.addWidget(self.meta)
        vers.addStretch(1)
        col.addLayout(vers)
        head.addLayout(col, 1)
        self.body.addLayout(head)

        # novidades num cartão
        self.notes_box = QWidget()
        nl = QVBoxLayout(self.notes_box)
        nl.setContentsMargins(0, 4, 0, 0)
        nl.setSpacing(6)
        cap = QLabel("O que há de novo")
        cap.setObjectName("SectionCap")
        nl.addWidget(cap)
        notes = QTextBrowser()
        notes.setObjectName("Notes")
        notes.setOpenExternalLinks(True)
        notes.document().setDefaultStyleSheet(
            "h1,h2,h3 { font-size: 10.5pt; font-weight: 600; margin-top: 8px; margin-bottom: 2px; }"
            f"a {{ color: {theme.LINK or theme.ACCENT}; }} li {{ margin-bottom: 3px; }}")
        notes.setMarkdown(info.get("notes", "")[:4000] or "Esta versão não trouxe notas.")
        _small_headings(notes.document())
        notes.setMinimumHeight(150)
        notes.setMaximumHeight(260)
        nl.addWidget(notes)
        self.body.addWidget(self.notes_box)

        self.msg = InlineMessage("", "info")
        self.msg.hide()
        self.body.addWidget(self.msg)
        if self.problem:
            self._show_msg(f"Não dá para atualizar automaticamente: {self.problem}. Baixe a versão nova pela "
                           "página do GitHub.", "info")

        # andamento do download
        self.prog = QFrame()
        self.prog.setObjectName("SideCard")
        pl = QVBoxLayout(self.prog)
        pl.setContentsMargins(12, 10, 12, 12)
        pl.setSpacing(8)
        row = QHBoxLayout()
        self.status = QLabel("Baixando…")
        self.status.setObjectName("UpdTitle")
        self.pct = QLabel("")
        self.pct.setObjectName("UpdPct")
        row.addWidget(self.status, 1)
        row.addWidget(self.pct)
        pl.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setObjectName("UpdBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        pl.addWidget(self.bar)
        self.detail = QLabel("")
        self.detail.setObjectName("Muted")
        pl.addWidget(self.detail)
        self.prog.hide()
        self.body.addWidget(self.prog)

        self.b_later = self.add_button("Agora não", "cancel", self.reject)
        self.b_page = self.add_button("Ver no GitHub", None, lambda: parent.open_url(info["url"]))
        self.b_go = self.add_button("Atualizar agora", "primary", self._start)
        self.b_go.setIcon(icons.icon("import", "#ffffff"))
        self.b_go.setVisible(not self.problem)
        self.b_go.setDefault(True)
        self.b_restart = self.add_button("Reiniciar agora", "primary", self._restart)
        self.b_restart.setIcon(icons.icon("refresh", "#ffffff"))
        self.b_restart.hide()
        if start and not self.problem:
            self._start()

    def _show_msg(self, text, kind):
        self.msg.set_kind(kind)
        self.msg.setText(text)
        self.msg.show()

    # ------------------------------------------------------------ baixar
    def _start(self):
        self._cancel = False
        self._t0 = time.monotonic()
        self.msg.hide()
        self.b_go.hide()
        self.b_page.hide()
        self.b_later.setText("Cancelar")
        self.b_later.clicked.disconnect()
        self.b_later.clicked.connect(self._stop)
        self.notes_box.hide()
        self.bar.setRange(0, 0)
        self.status.setText(f"Baixando o RemoteScope {self.info['version']}…")
        self.pct.setText("")
        self.detail.setText("Conectando ao GitHub…")
        self.prog.show()
        self.adjustSize()

        def run():
            path, err = "", ""
            try:
                path = update.download(self.info, self.target, lambda d, t: self.sig.progress.emit(d, t),
                                       lambda: self._cancel)
                update.install(path, self.target)
            except update.Cancelled:
                err = "cancelado"
            except OSError as e:
                err = str(e) or "falha ao baixar"
            except Exception as e:  # noqa: BLE001 — a atualização nunca pode derrubar o app
                err = repr(e)
            self.sig.finished.emit(path if not err else "", err)

        threading.Thread(target=run, name="update-download", daemon=True).start()

    def _stop(self):
        self._cancel = True
        self.status.setText("Cancelando…")

    def _progress(self, done, total, elapsed=None):
        if self._cancel:
            return
        el = elapsed if elapsed is not None else time.monotonic() - self._t0
        speed = done / el if el > 0.5 else 0
        rate = f" · {fmt_mb(speed)}/s" if speed else ""
        if total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            self.pct.setText(f"{int(done * 100 / total)}%")
            eta = f" · faltam cerca de {fmt_eta((total - done) / speed)}" if speed and done < total else ""
            self.detail.setText(f"{fmt_mb(done)} de {fmt_mb(total)}{rate}{eta}")
        else:
            self.detail.setText(f"{fmt_mb(done)}{rate}")
        if total and done >= total:
            self.status.setText("Instalando…")

    def _finished(self, path, err):
        self.prog.hide()
        self.b_later.clicked.disconnect()
        self.b_later.clicked.connect(self.reject)
        if err:
            self.notes_box.show()
            self.b_later.setText("Fechar")
            self.b_page.show()
            if err != "cancelado":
                self._show_msg(f"Não foi possível atualizar: {err}. O RemoteScope atual continua como estava.",
                               "error")
                self.b_go.setText("Tentar de novo")
            self.b_go.show()
            return
        self.downloaded = path
        self.badge.setPixmap(badge("ok", 48))
        self.title.setText(f"RemoteScope {self.info['version']} instalado")
        self.meta.setText("começa a valer ao reiniciar o app")
        n = self.parent().p_conn.active_count()
        self.notes_box.hide()
        self._show_msg("Reinicie agora para usar a versão nova, ou continue trabalhando: ela entra na próxima vez "
                       "que o RemoteScope abrir." + (f" As {n} sessões abertas serão desconectadas ao reiniciar."
                                                     if n > 1 else " A sessão aberta será desconectada ao reiniciar."
                                                     if n == 1 else ""), "ok")
        self.b_later.setText("Depois")
        self.b_restart.show()
        self.b_restart.setDefault(True)
        self.adjustSize()

    def _restart(self):
        self.accept()
        self.parent().restart_app(self.target)

    def reject(self):
        if self.prog.isVisible():  # baixando: o Esc cancela o download, não fecha
            self._stop()
            return
        super().reject()
