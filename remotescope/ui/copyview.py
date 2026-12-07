"""Aviso de cópia do Windows na barra da sessão: ícone + barra de progresso + porcentagem, sempre do mesmo
tamanho. A dica mostra a situação; o clique abre a janela com os detalhes e o aviso de não fechar a origem."""
import copy
import html
import os
import shutil
import subprocess
import threading

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QSizePolicy, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from . import icons, theme
from .kit import Dialog
from .widgets import KeyVal
from ..core import clipcopy, paths


def fmt_size(b):
    b = float(b or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or u == "TB":
            return (f"{b:.0f} {u}" if u in ("B", "KB") else f"{b:.1f} {u}").replace(".", ",")
        b /= 1024
    return ""


def fmt_eta(sec):
    if sec is None:
        return "—"
    if sec < 60:
        return "menos de 1 min"
    if sec < 3600:
        return f"cerca de {round(sec / 60)} min"
    return f"cerca de {sec / 3600:.1f} h".replace(".", ",")


def open_folder(path):
    """Abre a pasta no gerenciador de arquivos (fora do ambiente do AppImage)."""
    opener = shutil.which("xdg-open", path=paths.clean_env().get("PATH"))
    if opener and path:
        try:
            subprocess.Popen([opener, path], env=paths.clean_env(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass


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


STATE_TIP = {"copy": "Copiando do Windows · {p}%", "done": "Cópia concluída",
             "error": "Cópia interrompida em {p}%"}


class CopyPill(QFrame):
    """Ícone + barra + porcentagem, do mesmo tamanho em todos os estados."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CopyPill")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(196, 32)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(8)
        self.ic = QLabel()
        lay.addWidget(self.ic)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(100, 10)
        lay.addWidget(self.bar, 0, Qt.AlignVCenter)
        self.pct = QLabel()
        self.pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pct.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lay.addWidget(self.pct)
        self.on_click = None
        self.state = None
        self.hide()

    def set_transfer(self, t):
        state, p = t.state, t.percent()
        if state != self.state:
            self.state = state
            color = {"copy": theme.ACCENT, "done": theme.GREEN, "error": theme.ERROR}[state]
            self.setStyleSheet(f"""
                QFrame#CopyPill {{ border: 1px solid {theme.alpha(color, 0.35)}; border-radius: 6px;
                                   background: {theme.alpha(color, 0.08)}; }}
                QFrame#CopyPill:hover {{ background: {theme.alpha(color, 0.16)}; }}
                QFrame#CopyPill QLabel {{ background: transparent; border: none; color: {color}; font-weight: 600; }}
                QFrame#CopyPill QProgressBar {{ max-height: 10px; min-height: 10px; border-radius: 5px; border: none;
                                                background: {theme.alpha(color, 0.18)}; }}
                QFrame#CopyPill QProgressBar::chunk {{ background: {color}; border-radius: 5px; }}""")
            self.ic.setPixmap(icons.icon("copy", color, 16).pixmap(16, 16))
        self.bar.setValue(p)
        self.pct.setText(f"{p}%")
        self.setToolTip(STATE_TIP[state].format(p=p) + "\nClique para ver os detalhes")

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.on_click:
            self.on_click()


class CopyDialog(Dialog):
    """Detalhes da cópia, atualizados enquanto a janela está aberta."""

    def __init__(self, parent, t):
        super().__init__(parent, "Cópia do Windows", "", width=620)
        self.setModal(False)
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        self.sub.setWordWrap(True)
        self.body.addWidget(self.sub)
        head = QHBoxLayout()
        self.big = QLabel()
        head.addWidget(self.big)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        col.addWidget(self.bar)
        self.stats = QLabel()
        self.stats.setObjectName("Muted")
        col.addWidget(self.stats)
        head.addLayout(col, 1)
        self.body.addLayout(head)

        self.warn = QFrame()
        wl = QHBoxLayout(self.warn)
        wl.setContentsMargins(12, 10, 12, 10)
        wl.setSpacing(10)
        self.warn_ic = QLabel("⚠")
        wl.addWidget(self.warn_ic, 0, Qt.AlignTop)
        self.warn_text = QLabel()
        self.warn_text.setWordWrap(True)
        self.warn_text.setTextFormat(Qt.RichText)
        wl.addWidget(self.warn_text, 1)
        self.body.addWidget(self.warn)

        self.kv = KeyVal()
        self.body.addWidget(self.kv)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Arquivo", "Tamanho", "Situação"])
        self.tree.setRootIsDecorated(False)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setMinimumHeight(160)
        self.body.addWidget(self.tree)
        self.b_open = self.add_button("Abrir pasta de destino", None, lambda: open_folder(self.t.destination))
        self.b_open.setIcon(icons.icon("group", None, 16))
        self.add_button("Fechar", "primary", self.accept)
        self.t = None
        self.update_transfer(t)

    def update_transfer(self, t):
        if t is None:
            return
        self.t = t
        color = {"copy": theme.ACCENT, "done": theme.GREEN, "error": theme.ERROR}[t.state]
        p = t.percent()
        self.sub.setText(f"Arquivos copiados na sessão “{t.session}” e colados neste computador." if t.session else
                         "Arquivos copiados numa sessão RDP e colados neste computador.")
        self.big.setText(f"{p}%")
        self.big.setStyleSheet(f"font-size: 22pt; font-weight: 600; color: {color};")
        self.bar.setValue(p)
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; }}")
        stats = f"{fmt_size(t.done_bytes())} de {fmt_size(t.total)}"
        if t.state == "copy":
            sp = t.speed()
            stats += f"  ·  {fmt_size(sp)}/s  ·  {fmt_eta(t.eta())} restantes" if sp > 0 else "  ·  calculando…"
        else:
            stats += "  ·  concluída" if t.state == "done" else "  ·  interrompida"
        self.stats.setText(stats)

        wc = theme.ERROR if t.state == "error" else (theme.GREEN if t.state == "done" else theme.WARN)
        self.warn.setStyleSheet(f"QFrame {{ background: {theme.alpha(wc, 0.12)}; border: 1px solid "
                                f"{theme.alpha(wc, 0.4)}; border-radius: 6px; }} "
                                f"QLabel {{ border: none; background: transparent; }}")
        self.warn_ic.setText("✕" if t.state == "error" else ("✓" if t.state == "done" else "⚠"))
        self.warn_ic.setStyleSheet(f"color:{wc}; font-size: 16pt;")
        tip = ("<span style='color:%s'>Para arquivos grandes, prefira a pasta compartilhada (botão Arquivos): "
               "quem copia é o próprio Windows.</span>" % theme.MUTED)
        if t.state == "error":
            self.warn_text.setText(f"<b style='color:{wc}'>A cópia foi interrompida.</b><br>"
                                   f"{html.escape(t.reason)}<br>Copie de novo no Windows e cole outra vez, deixando "
                                   f"a janela de origem aberta até o fim.<br>{tip}")
        elif t.state == "done":
            self.warn_text.setText(f"<b style='color:{wc}'>Cópia concluída.</b><br>Já pode fechar a janela de "
                                   "origem no Windows.")
        else:
            self.warn_text.setText(
                f"<b style='color:{wc}'>Não feche a janela de origem no Windows até a cópia terminar.</b><br>"
                "Os arquivos são lidos do Windows aos poucos, enquanto são colados aqui. Se você fechar a janela "
                "ou o programa de onde copiou (Explorer, arquivo .zip, e-mail…), ou copiar outra coisa no Windows, "
                f"a cópia falha no meio.<br>{tip}")

        self.kv.set("Origem", "Área de transferência do Windows" + (f" · sessão “{t.session}”" if t.session else ""))
        self.kv.set("Destino", t.destination or "—")
        self.kv.set("Colando com", t.app or "—")
        if t.state == "copy" and t.current:
            size = t.files.get(t.current, 0)
            self.kv.set("Arquivo atual", f"{t.current} — {fmt_size(min(size, t.progress.get(t.current, 0)))} de "
                                         f"{fmt_size(size)}")
        else:
            self.kv.set("Arquivo atual", "—")
        done, total = t.counts()
        self.kv.set("Arquivos", f"{done} de {total} concluído{'s' if total != 1 else ''}")
        self.b_open.setEnabled(bool(t.destination and os.path.isdir(t.destination)))

        labels = {"done": "Concluído", "wait": "Aguardando", "error": "Não copiado"}
        colors = {"done": theme.GREEN, "copy": theme.ACCENT, "error": theme.ERROR, "wait": theme.MUTED}
        rels = sorted(t.files)
        if self.tree.topLevelItemCount() != len(rels):
            self.tree.clear()
            for rel in rels:
                it = QTreeWidgetItem([rel, fmt_size(t.files[rel]), ""])
                it.setIcon(0, icons.icon("copy", None, 16))
                it.setData(0, Qt.UserRole, rel)
                self.tree.addTopLevelItem(it)
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            rel = it.data(0, Qt.UserRole)
            st, pct = t.file_state(rel)
            text = f"Copiando · {pct}%" if st == "copy" else (
                f"Parou em {pct}%" if st == "error" and pct else labels[st])
            it.setText(2, text)
            it.setForeground(2, QColor(colors[st]))

