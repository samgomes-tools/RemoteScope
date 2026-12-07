"""Aviso de cópia do Windows na barra da sessão: um botão de informação que só aparece enquanto copia.
O clique abre a janela com o aviso de não fechar a origem. Não diz se a cópia terminou bem ou mal."""
import copy
import threading

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QSizePolicy, QTreeWidget,
                               QTreeWidgetItem)

from . import icons, theme
from .kit import Dialog
from .widgets import KeyVal
from ..core import clipcopy


def fmt_size(b):
    b = float(b or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or u == "TB":
            return (f"{b:.0f} {u}" if u in ("B", "KB") else f"{b:.1f} {u}").replace(".", ",")
        b /= 1024
    return ""


class CopyMonitor(QObject):
    """Roda o clipcopy.Watcher numa thread a cada 0,7 s enquanto houver sessão RDP; avisa com uma cópia do estado."""
    changed = Signal(object)  # Transfer (cópia) ou None

    def __init__(self, sessions_fn, parent=None):
        super().__init__(parent)
        self.sessions_fn = sessions_fn  # () -> {pid do FreeRDP: nome da sessão}
        self.watcher = clipcopy.Watcher()
        self._busy = False
        self.timer = QTimer(self)
        self.timer.setInterval(700)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        if self._busy:
            return
        sessions = self.sessions_fn()
        if not sessions and not (self.watcher.transfer and self.watcher.transfer.state == "copy"):
            return
        self._busy = True

        def run():
            try:
                t = self.watcher.poll(sessions)
                snap = copy.deepcopy(t) if t and self.watcher.visible() else None
            except Exception:  # noqa: BLE001 — o aviso nunca pode derrubar o app
                snap = None
            self._busy = False
            self.changed.emit(snap)

        threading.Thread(target=run, name="copy-watch", daemon=True).start()


class CopyPill(QFrame):
    """Botão de informação na barra da sessão, visível só enquanto há uma cópia do Windows em andamento."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CopyPill")
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 12, 4)
        lay.setSpacing(7)
        self.ic = QLabel()
        lay.addWidget(self.ic)
        self.text = QLabel("Copiando")
        lay.addWidget(self.text, 1)
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        color = theme.ACCENT
        self.setStyleSheet(f"""
            QFrame#CopyPill {{ border: 1px solid {theme.alpha(color, 0.35)}; border-radius: 6px;
                               background: {theme.alpha(color, 0.08)}; }}
            QFrame#CopyPill:hover {{ background: {theme.alpha(color, 0.16)}; }}
            QFrame#CopyPill QLabel {{ background: transparent; border: none; color: {color}; font-weight: 600; }}""")
        self.ic.setPixmap(icons.icon("info", color, 16).pixmap(16, 16))
        self.setToolTip("Copiando arquivos do Windows. Não feche a janela de origem no Windows.\n"
                        "Clique para ver o aviso")
        self.on_click = None
        self.hide()

    def set_transfer(self, t):
        pass  # sempre igual: só existe enquanto copia

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.on_click:
            self.on_click()


class CopyDialog(Dialog):
    """Aviso de não fechar a origem, com o que está sendo copiado. Fecha sozinho quando a cópia acaba."""

    def __init__(self, parent, t):
        super().__init__(parent, "Cópia do Windows", "", width=600)
        self.setModal(False)
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        self.sub.setWordWrap(True)
        self.body.addWidget(self.sub)

        wc = theme.WARN
        warn = QFrame()
        warn.setStyleSheet(f"QFrame {{ background: {theme.alpha(wc, 0.12)}; border: 1px solid "
                           f"{theme.alpha(wc, 0.4)}; border-radius: 6px; }} "
                           f"QLabel {{ border: none; background: transparent; }}")
        wl = QHBoxLayout(warn)
        wl.setContentsMargins(12, 10, 12, 10)
        wl.setSpacing(10)
        ic = QLabel("⚠")
        ic.setStyleSheet(f"color:{wc}; font-size: 16pt;")
        wl.addWidget(ic, 0, Qt.AlignTop)
        text = QLabel(
            f"<b style='color:{wc}'>Não feche a janela de origem no Windows enquanto copia.</b><br>"
            "Os arquivos são lidos do Windows aos poucos, enquanto são colados aqui. Se você fechar a janela "
            "ou o programa de onde copiou (Explorer, arquivo .zip, e-mail…), ou copiar outra coisa no Windows, "
            "a cópia pode falhar no meio.<br><span style='color:%s'>Para arquivos grandes, prefira a pasta "
            "compartilhada (botão Arquivos): quem copia é o próprio Windows.</span>" % theme.MUTED)
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        wl.addWidget(text, 1)
        self.body.addWidget(warn)

        self.kv = KeyVal()
        self.body.addWidget(self.kv)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Arquivo", "Tamanho"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QTreeWidget.NoSelection)
        self.tree.setFocusPolicy(Qt.NoFocus)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setMinimumHeight(140)
        self.body.addWidget(self.tree)
        self.add_button("Fechar", "primary", self.accept)
        self.t = None
        self.update_transfer(t)

    def update_transfer(self, t):
        if t is None:
            return
        self.t = t
        self.sub.setText(f"Arquivos copiados na sessão “{t.session}” e colados neste computador." if t.session else
                         "Arquivos copiados numa sessão RDP e colados neste computador.")
        self.kv.set("Origem", "Área de transferência do Windows" + (f" · sessão “{t.session}”" if t.session else ""))
        self.kv.set("Destino", t.destination or "—")
        self.kv.set("Colando com", t.app or "—")
        n = len(t.files)
        self.kv.set("Arquivos", f"{n} arquivo{'s' if n != 1 else ''} · {fmt_size(t.total)}")
        rels = sorted(t.files)
        if [self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())] != rels:
            self.tree.clear()
            for rel in rels:
                it = QTreeWidgetItem([rel, fmt_size(t.files[rel])])
                it.setIcon(0, icons.icon("copy", None, 16))
                self.tree.addTopLevelItem(it)
