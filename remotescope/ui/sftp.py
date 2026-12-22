"""Arquivos por SFTP no estilo do WinSCP (modo Commander): este computador à esquerda, o servidor à direita,
cada lado com a sua barra (voltar, avançar, acima, pessoal, atualizar), o caminho e um rodapé com a seleção;
embaixo a fila de transferências e a barra de teclas (F2 Renomear, F4 Editar, F5 Copiar, F6 Mover, F7 Nova pasta,
F8 Excluir, F9 Permissões). Arquivo do servidor aberto para editar volta sozinho ao ser salvo."""
import fnmatch
import hashlib
import os
import posixpath
import queue
import shutil
import stat
import tempfile
import threading
import time

from PySide6.QtCore import (QEvent, QFile, QFileSystemWatcher, QItemSelectionModel, QMimeData, QMimeDatabase, QObject,
                            Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QDrag, QGuiApplication, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QProgressBar, QSplitter,
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import icons, theme
from .kit import Dialog, ask, btn, message, set_prop

from ..core import sshlib
from . import sshflow
from .sessions import Session

PANE_MIME = "application/x-remotescope-files"   # arraste entre os dois lados: "lado\ncaminho\ncaminho…"


def _ticon(name, fallback=None):
    """Ícone do tema do sistema; se faltar, o desenhado pelo app."""
    if QIcon.hasThemeIcon(name):
        return QIcon.fromTheme(name)
    return icons.icon(fallback) if fallback else QIcon()


def human(n):
    if n is None or n < 0:
        return ""
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}".replace(".", ",")
        n /= 1024


def perms(mode):
    return stat.filemode(mode) if mode else ""


def _brush(c):
    return QBrush(QColor(c))


# ---------------------------------------------------------------- tipos e ícones de arquivo
_mime = QMimeDatabase()
_kind_cache = {}


def file_kind(name, is_dir, is_link=False):
    """(ícone, tipo em texto) pelo nome, como no gerenciador de arquivos (sem ler o conteúdo)."""
    if is_dir:
        key = ("dir", is_link)
    else:
        ext = name.rsplit(".", 1)[1].lower() if "." in name.lstrip(".") else ""
        key = ("file", ext)
    hit = _kind_cache.get(key)
    if hit:
        return hit
    if is_dir:
        ic = _ticon("folder", "group")
        text = "Atalho para pasta" if is_link else "Pasta"
    else:
        mt = _mime.mimeTypeForFile(name, QMimeDatabase.MatchExtension)
        ic = QIcon.fromTheme(mt.iconName())
        if ic.isNull():
            ic = QIcon.fromTheme(mt.genericIconName())
        if ic.isNull():
            ic = _ticon("unknown") if QIcon.hasThemeIcon("unknown") else _ticon("text-x-generic", "copy")
        if mt.isDefault():
            text = f"Arquivo {key[1].upper()}" if key[1] else "Arquivo"
        else:
            text = mt.comment() or mt.name()
            text = text[:1].upper() + text[1:]
    _kind_cache[key] = (ic, text)
    return ic, text


def local_list(path):
    """Entradas de uma pasta deste computador, no mesmo formato das do servidor (sshlib.Entry)."""
    out = []
    with os.scandir(path) as it:
        for d in it:
            try:
                st = d.stat(follow_symlinks=True)
            except OSError:
                try:
                    st = d.stat(follow_symlinks=False)
                except OSError:
                    continue
            isdir = stat.S_ISDIR(st.st_mode)
            out.append(sshlib.Entry(d.name, st.st_size, st.st_mtime, isdir, d.is_symlink(), st.st_mode))
    out.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return out


def _remove_local(p):
    """Para a lixeira quando dá (como no gerenciador de arquivos); senão apaga."""
    if QFile.moveToTrash(p):
        return
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p)
    else:
        os.remove(p)


# ---------------------------------------------------------------- conversa com o servidor (uma thread)
class _Sig(QObject):
    listed = Signal(str, object)          # caminho, entradas
    failed = Signal(str)                  # mensagem
    connected = Signal(str)               # pasta inicial
    progress = Signal(int, int, int)      # id da transferência, feito, total
    done = Signal(int, str)               # id, erro ("" = ok)
    changed = Signal()                    # pasta remota mudou (recarregar)
    local_changed = Signal()              # pasta local mudou (mover apagou a origem)


class Worker:
    """Uma thread só fala com o servidor (o SFTP do paramiko não é seguro entre threads)."""

    def __init__(self, session):
        self.s = session
        self.sig = _Sig()
        self.q = queue.Queue()
        self.sftp = None
        self.client = self.jump = None
        self.cancel = set()
        self.alive = True
        threading.Thread(target=self._loop, name="sftp", daemon=True).start()

    def put(self, op, *args):
        self.q.put((op, args))

    def stop(self):
        self.alive = False
        self.q.put(("quit", ()))

    def _loop(self):
        while self.alive:
            op, args = self.q.get()
            if op == "quit":
                break
            try:
                getattr(self, "op_" + op)(*args)
            except sshflow.Cancelled:
                self.sig.failed.emit("Conexão cancelada.")
            except Exception as e:  # noqa: BLE001
                tid = args[0] if op in ("get", "put") else None
                if tid is not None:
                    self.sig.done.emit(tid, "cancelado" if tid in self.cancel else (str(e) or e.__class__.__name__))
                else:
                    self.sig.failed.emit(str(e) or e.__class__.__name__)
        self._close()

    def _close(self):
        for c in (self.sftp, self.client, self.jump):
            try:
                if c:
                    c.close()
            except Exception:  # noqa: BLE001
                pass
        self.sftp = None

    # ----------------------------------------------------------- operações
    def op_connect(self):
        c = self.s.conn
        self.client, self.jump, _ = sshflow.connect_interactive(
            lambda: self.s.window(), c.id, c.title(), c.host, c.real_port(), c.username, key=c.ssh_key,
            hostkey=c.ssh_hostkey, jump=c.ssh_jump, secret_suffix=":ssh", cache=self.s.pw_cache)
        self.sftp = self.client.open_sftp()
        home = self.sftp.normalize(".")
        self.sig.connected.emit(home)

    def op_list(self, path):
        path = self.sftp.normalize(path)
        self.sig.listed.emit(path, sshlib.listdir(self.sftp, path))

    def op_mkdir(self, path):
        self.sftp.mkdir(path)
        self.sig.changed.emit()

    def op_rename(self, a, b):
        self.sftp.rename(a, b)
        self.sig.changed.emit()

    def op_chmod(self, paths, mode):
        for p in paths:
            self.sftp.chmod(p, mode)
        self.sig.changed.emit()

    def _rm(self, p):
        st = self.sftp.lstat(p)
        if stat.S_ISDIR(st.st_mode):
            sshlib.rmtree(self.sftp, p)
        else:
            self.sftp.remove(p)

    def op_remove(self, paths):
        for p in paths:
            self._rm(p)
        self.sig.changed.emit()

    def _cb(self, tid, base, total):
        last = [0.0]

        def cb(done, _tot):
            if tid in self.cancel:
                raise IOError("cancelado")
            now = time.monotonic()
            if now - last[0] > 0.1:  # no máximo 10 atualizações por segundo
                last[0] = now
                self.sig.progress.emit(tid, base + done, total)
        return cb

    def op_get(self, tid, remote, local_dir, move=False):
        name = posixpath.basename(remote.rstrip("/"))
        st = self.sftp.stat(remote)
        if stat.S_ISDIR(st.st_mode):
            files = list(sshlib.walk_remote(self.sftp, remote))
            total = sum(sz for _, _, sz in files if sz > 0)
            root = os.path.join(local_dir, name)
            os.makedirs(root, exist_ok=True)
            done = 0
            for rp, rel, sz in files:
                lp = os.path.join(root, *rel.split("/"))
                if sz < 0:
                    os.makedirs(lp, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(lp), exist_ok=True)
                self.sftp.get(rp, lp, callback=self._cb(tid, done, total))
                done += sz
            self.sig.progress.emit(tid, total, total)
        else:
            self.sftp.get(remote, os.path.join(local_dir, name), callback=self._cb(tid, 0, st.st_size))
            self.sig.progress.emit(tid, st.st_size, st.st_size)
        if move:
            self._rm(remote)
            self.sig.changed.emit()
        self.sig.done.emit(tid, "")

    def op_put(self, tid, local, remote_dir, move=False):
        name = os.path.basename(local.rstrip("/"))
        dest = posixpath.join(remote_dir, name)
        if os.path.isdir(local):
            files, empty = [], []
            for root, dirs, fs in os.walk(local):
                if not dirs and not fs and root != local:
                    empty.append(os.path.relpath(root, local))  # pasta vazia também vai (e não some no Mover)
                for f in fs:
                    p = os.path.join(root, f)
                    try:
                        files.append((p, os.path.relpath(p, local), os.path.getsize(p)))
                    except OSError:
                        pass
            total = sum(x[2] for x in files)
            sshlib.mkdirs(self.sftp, dest)
            done = 0
            made = {dest}
            for p, rel, sz in files:
                rp = posixpath.join(dest, *rel.split(os.sep))
                d = posixpath.dirname(rp)
                if d not in made:
                    sshlib.mkdirs(self.sftp, d)
                    made.add(d)
                self.sftp.put(p, rp, callback=self._cb(tid, done, total))
                done += sz
            for rel in empty:
                sshlib.mkdirs(self.sftp, posixpath.join(dest, *rel.split(os.sep)))
            self.sig.progress.emit(tid, total, total)
        else:
            size = os.path.getsize(local)
            self.sftp.put(local, dest, callback=self._cb(tid, 0, size))
            self.sig.progress.emit(tid, size, size)
        if move:
            _remove_local(local)
            self.sig.local_changed.emit()
        self.sig.done.emit(tid, "")
        self.sig.changed.emit()


# ---------------------------------------------------------------- um lado do gerenciador
class FileItem(QTreeWidgetItem):
    """Linha da lista. ".." e as pastas ficam sempre em cima, em qualquer ordenação."""
    COLS = ("Nome", "Tamanho", "Tipo", "Modificado", "Permissões")

    def __init__(self, entry, path, up=False):
        if up:
            super().__init__(["..", "", "Pasta acima", "", ""])
            self.setIcon(0, _ticon("go-parent-folder", "up"))
            self.rank, self.keys = 0, ("", -1, "", 0, "")
        else:
            ic, kind = file_kind(entry.name, entry.is_dir, entry.is_link)
            when = time.strftime("%d/%m/%Y %H:%M", time.localtime(entry.mtime)) if entry.mtime else ""
            super().__init__([entry.name, "" if entry.is_dir else human(entry.size), kind, when, perms(entry.mode)])
            self.setIcon(0, ic)
            self.rank = 1 if entry.is_dir else 2
            self.keys = (entry.name.lower(), -1 if entry.is_dir else entry.size, kind.lower(), entry.mtime,
                         perms(entry.mode))
            self.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            if entry.name.startswith("."):
                self.setForeground(0, _brush(theme.MUTED))
        self.entry = entry
        self.path = path
        self.up = up

    def __lt__(self, other):
        tw = self.treeWidget()
        desc = tw is not None and tw.header().sortIndicatorOrder() == Qt.DescendingOrder
        if self.rank != other.rank:
            return (self.rank < other.rank) != desc
        col = tw.sortColumn() if tw is not None else 0
        return self.keys[col] < other.keys[col]


class FileTree(QTreeWidget):
    """Lista de arquivos com arrastar e soltar entre os lados (e de/para o gerenciador de arquivos do sistema)."""
    dropped = Signal(str, list, str)   # lado de origem ("local", "remote" ou "ext"), caminhos, pasta de destino
    key = Signal(str)                  # tecla de comando (F2…F9, Backspace, Enter, Tab, Delete)
    focused = Signal()
    KEYS = {Qt.Key_F2: "F2", Qt.Key_F4: "F4", Qt.Key_F5: "F5", Qt.Key_F6: "F6", Qt.Key_F7: "F7",
            Qt.Key_F8: "F8", Qt.Key_F9: "F9", Qt.Key_Delete: "F8", Qt.Key_Backspace: "Backspace",
            Qt.Key_Return: "Enter", Qt.Key_Enter: "Enter", Qt.Key_Tab: "Tab"}

    def __init__(self, side):
        super().__init__()
        self.side = side
        self.cur_dir = ""
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setSortingEnabled(True)
        self.setHeaderLabels(list(FileItem.COLS))
        h = self.header()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setStretchLastSection(False)
        for col, w in ((1, 90), (2, 150), (3, 130), (4, 100)):
            h.setSectionResizeMode(col, QHeaderView.Interactive)
            self.setColumnWidth(col, w)
        self.sortByColumn(0, Qt.AscendingOrder)

    # teclas de comando: passam na frente dos atalhos da janela (F5 lá é "verificar tudo")
    def event(self, ev):
        # Tab troca de lado (o Qt usaria para passar o foco ao próximo campo)
        if ev.type() == QEvent.KeyPress and ev.key() == Qt.Key_Tab and not ev.modifiers():
            self.key.emit("Tab")
            return True
        if ev.type() == QEvent.ShortcutOverride and ev.key() in self.KEYS and not ev.modifiers() & ~Qt.KeypadModifier:
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        k = self.KEYS.get(ev.key())
        if k and not ev.modifiers() & ~Qt.KeypadModifier:
            self.key.emit(k)
            return
        super().keyPressEvent(ev)

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.focused.emit()

    def selected(self):
        return [i for i in self.selectedItems() if not i.up and not i.isHidden()]

    # arrastar
    def mimeData(self, items):
        md = QMimeData()
        paths = [i.path for i in items if not i.up]
        md.setData(PANE_MIME, "\n".join([self.side] + paths).encode())
        if self.side == "local":
            md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        return md

    def mimeTypes(self):
        return [PANE_MIME, "text/uri-list"]

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction

    def _source(self, md):
        if md.hasFormat(PANE_MIME):
            data = bytes(md.data(PANE_MIME)).decode().split("\n")
            return data[0], [p for p in data[1:] if p]
        if self.side == "remote" and md.hasUrls():
            return "ext", [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        return None, []

    def _target(self, pos):
        it = self.itemAt(pos)
        if it is not None and it.entry is not None and it.entry.is_dir and not it.up:
            return it.path
        return self.cur_dir

    def dragEnterEvent(self, e):
        side, paths = self._source(e.mimeData())
        if paths and side != self.side:
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        side, paths = self._source(e.mimeData())
        if paths and side != self.side:
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dropEvent(self, e):
        side, paths = self._source(e.mimeData())
        if paths and side != self.side:
            self.dropped.emit(side, paths, self._target(e.position().toPoint()))
            e.setDropAction(Qt.CopyAction)
            e.accept()
        else:
            e.ignore()

    def startDrag(self, actions):
        items = self.selected()
        if not items:
            return
        d = QDrag(self)
        d.setMimeData(self.mimeData(items))
        d.setPixmap(items[0].icon(0).pixmap(32, 32))
        d.exec(Qt.CopyAction)


class _FilterEdit(QLineEdit):
    """Campo do filtro: Esc fecha, ↓ e Enter vão para a lista."""
    escape = Signal()
    down = Signal()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.escape.emit()
            return
        if ev.key() in (Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter):
            self.down.emit()
            return
        super().keyPressEvent(ev)


class FilePane(QFrame):
    """Um lado: título, barra de navegação com o caminho, a lista e o rodapé com o que está selecionado."""
    go = Signal(str)          # pede para abrir uma pasta
    activated = Signal()      # recebeu o foco (vira o lado ativo)

    def __init__(self, side, title, ico, sep="/"):
        super().__init__()
        self.side = side
        self.sep = sep
        self.setObjectName("FilePane")
        self.path = ""
        self.home = ""
        self.entries = []
        self.show_hidden = False
        self._back, self._fwd = [], []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        # título
        head = QHBoxLayout()
        head.setSpacing(8)
        self.h_icon = QLabel()
        self.h_icon.setPixmap(_ticon(ico, "monitor").pixmap(22, 22))
        head.addWidget(self.h_icon)
        self.h_title = QLabel(title)
        self.h_title.setObjectName("PaneTitle")
        head.addWidget(self.h_title)
        head.addStretch(1)
        self.h_info = QLabel()
        self.h_info.setObjectName("Muted")
        head.addWidget(self.h_info)
        lay.addLayout(head)
        # navegação
        nav = QHBoxLayout()
        nav.setSpacing(2)

        def tb(ico, fb, tip, slot):
            b = QToolButton()
            b.setAutoRaise(True)
            b.setIcon(_ticon(ico, fb))
            b.setToolTip(tip)
            b.setFixedSize(30, 30)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(slot)
            nav.addWidget(b)
            return b
        self.b_back = tb("go-previous", "back", "Voltar (Alt+←)", self.back)
        self.b_fwd = tb("go-next", "play", "Avançar (Alt+→)", self.forward)
        self.b_up = tb("go-up", "up", "Pasta acima (Backspace)", self.up)
        self.b_home = tb("go-home", "home", "Pasta pessoal", lambda: self.navigate(self.home))
        self.path_edit = QLineEdit()
        self.path_edit.setFixedHeight(30)
        self.path_edit.returnPressed.connect(lambda: self.navigate(self.path_edit.text().strip()))
        nav.addSpacing(4)
        nav.addWidget(self.path_edit, 1)
        nav.addSpacing(4)
        self.b_refresh = tb("view-refresh", "refresh", "Atualizar (Ctrl+R)", self.refresh)
        self.b_hidden = tb("view-hidden", "eye", "Mostrar arquivos ocultos (Ctrl+H)", lambda: self.set_hidden(
            self.b_hidden.isChecked()))
        self.b_hidden.setCheckable(True)
        self.b_find = tb("edit-find", "search", "Filtrar por nome nesta pasta (Ctrl+F)",
                         lambda: self.show_filter(self.b_find.isChecked()))
        self.b_find.setCheckable(True)
        lay.addLayout(nav)
        # filtro por nome (Ctrl+F): esconde o que não combina, só na pasta aberta
        self.filter_edit = _FilterEdit()
        self.filter_edit.setFixedHeight(30)
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setPlaceholderText("Filtrar nesta pasta pelo nome (aceita * e ?)")
        self.filter_edit.addAction(_ticon("edit-find", "search"), QLineEdit.LeadingPosition)
        self.filter_edit.textChanged.connect(self.apply_filter)
        self.filter_edit.escape.connect(lambda: self.show_filter(False))
        self.filter_edit.down.connect(self._filter_to_list)
        self.filter_edit.hide()
        lay.addWidget(self.filter_edit)
        # lista
        self.tree = FileTree(side)
        self.tree.focused.connect(self.activated)
        self.tree.itemSelectionChanged.connect(self._update_foot)
        lay.addWidget(self.tree, 1)
        # rodapé
        self.foot = QLabel()
        self.foot.setObjectName("Muted")
        lay.addWidget(self.foot)
        self._update_nav()

    # ------------------------------------------------------------ navegação
    def parent_of(self, path):
        if self.side == "remote":
            return posixpath.dirname(path.rstrip("/")) or "/"
        return os.path.dirname(path.rstrip(os.sep)) or os.sep

    def is_root(self, path):
        return path in ("/", os.sep, "")

    def navigate(self, path, record=True):
        if not path:
            return
        if record and self.path and path != self.path:
            self._back.append(self.path)
            self._fwd.clear()
        self.go.emit(path)

    def back(self):
        if self._back:
            self._fwd.append(self.path)
            self.navigate(self._back.pop(), record=False)

    def forward(self):
        if self._fwd:
            self._back.append(self.path)
            self.navigate(self._fwd.pop(), record=False)

    def up(self):
        if not self.is_root(self.path):
            self.navigate(self.parent_of(self.path))

    def refresh(self):
        if self.path:
            self.go.emit(self.path)

    def set_hidden(self, on):
        self.show_hidden = on
        self.b_hidden.setChecked(on)
        self.fill(self.path, self.entries)

    # ------------------------------------------------------------ filtro
    def show_filter(self, on):
        self.b_find.setChecked(on)
        self.filter_edit.setVisible(on)
        if on:
            self.filter_edit.setFocus()
            self.filter_edit.selectAll()
        else:
            self.filter_edit.clear()
            self.tree.setFocus()

    def matches(self, name):
        t = self.filter_edit.text().strip().lower()
        if not t:
            return True
        n = name.lower()
        if any(ch in t for ch in "*?["):
            return fnmatch.fnmatchcase(n, t)
        return t in n

    def apply_filter(self, *_):
        t = self.tree
        first = None
        for i in range(t.topLevelItemCount()):
            it = t.topLevelItem(i)
            show = it.up or self.matches(it.entry.name)
            it.setHidden(not show)
            if not show:
                it.setSelected(False)
            elif first is None and not it.up:
                first = it
        cur = t.currentItem()
        if (cur is None or cur.isHidden() or cur.up) and first is not None:
            t.setCurrentItem(first, 0, QItemSelectionModel.NoUpdate)
        self._update_foot()

    def _filter_to_list(self):
        it = self.tree.currentItem()
        if it is not None and not it.isHidden():
            self.tree.setCurrentItem(it)
        self.tree.setFocus()

    def _update_nav(self):
        self.b_back.setEnabled(bool(self._back))
        self.b_fwd.setEnabled(bool(self._fwd))
        self.b_up.setEnabled(bool(self.path) and not self.is_root(self.path))

    # ------------------------------------------------------------ lista
    def join(self, name):
        return posixpath.join(self.path, name) if self.side == "remote" else os.path.join(self.path, name)

    def fill(self, path, entries):
        """Mostra a pasta. Mantém a seleção e a rolagem quando é a mesma pasta (atualizar)."""
        same = path == self.path
        if not same and self.filter_edit.text():
            self.filter_edit.blockSignals(True)
            self.filter_edit.clear()  # o filtro vale para a pasta em que foi digitado
            self.filter_edit.blockSignals(False)
        keep = {i.entry.name for i in self.tree.selected()} if same else set()
        cur = self.tree.currentItem()
        cur_name = cur.entry.name if same and cur is not None and not cur.up else None
        scroll = self.tree.verticalScrollBar().value() if same else 0
        self.path = path
        self.entries = entries
        self.tree.cur_dir = path
        self.path_edit.setText(path)
        t = self.tree
        t.setUpdatesEnabled(False)
        t.setSortingEnabled(False)
        t.clear()
        items = []
        if not self.is_root(path):
            items.append(FileItem(None, self.parent_of(path), up=True))
        for e in entries:
            if e.name.startswith(".") and not self.show_hidden:
                continue
            items.append(FileItem(e, self.join(e.name)))
        t.addTopLevelItems(items)
        t.setSortingEnabled(True)
        sel_cur = None
        for it in items:
            if not it.up and it.entry.name in keep:
                it.setSelected(True)
            if not it.up and it.entry.name == cur_name:
                sel_cur = it
        if sel_cur is not None:
            t.setCurrentItem(sel_cur, 0, QItemSelectionModel.NoUpdate)
        elif items:
            t.setCurrentItem(t.topLevelItem(0), 0, QItemSelectionModel.NoUpdate)
        if self.filter_edit.text():
            self.apply_filter()
        t.setUpdatesEnabled(True)
        t.verticalScrollBar().setValue(scroll)
        self._update_nav()
        self._update_foot()

    def names(self):
        return {e.name for e in self.entries}

    def _update_foot(self):
        files = [e for e in self.entries if self.show_hidden or not e.name.startswith(".")]
        sel = self.tree.selected()
        nd = sum(1 for e in files if e.is_dir)
        nf = len(files) - nd
        txt = f"{nf} arquivo{'s' if nf != 1 else ''}, {nd} pasta{'s' if nd != 1 else ''}"
        if sel:
            size = sum(i.entry.size for i in sel if not i.entry.is_dir)
            txt = f"{len(sel)} selecionado{'s' if len(sel) > 1 else ''}" + (f" ({human(size)})" if size else "") \
                + f"  ·  de {len(files)}"
        hidden = len(self.entries) - len(files)
        if hidden:
            txt += f"  ·  {hidden} oculto{'s' if hidden > 1 else ''}"
        if self.filter_edit.text().strip():
            shown = sum(1 for e in files if self.matches(e.name))
            txt = (f"{len(sel)} selecionado{'s' if len(sel) > 1 else ''}  ·  " if sel else "") + \
                f"Filtro: {shown} de {len(files)} ite{'ns' if len(files) != 1 else 'm'}" + \
                (f"  ·  {hidden} oculto{'s' if hidden > 1 else ''}" if hidden else "")
        self.foot.setText(txt)

    def set_active(self, on):
        v = "true" if on else "false"
        if self.property("active") == v:
            return
        self.setProperty("active", v)
        for wdg in (self, self.h_title, self.tree):  # o estilo vem do pai: repolir os filhos que mudam
            wdg.style().unpolish(wdg)
            wdg.style().polish(wdg)
            wdg.update()


# ---------------------------------------------------------------- diálogos
class TransferDialog(Dialog):
    """Confirmação de copiar/mover (F5/F6) com a pasta de destino editável, como no WinSCP."""

    def __init__(self, parent, verb, names, target, upload):
        n = len(names)
        what = names[0] if n == 1 else f"{n} itens"
        super().__init__(parent, f"{verb} {'para o servidor' if upload else 'para este computador'}",
                         width=520)
        lbl = QLabel(f"{verb} <b>{_esc(what)}</b> para a pasta:")
        lbl.setTextFormat(Qt.RichText)
        self.body.addWidget(lbl)
        self.target = QLineEdit(target)
        self.target.setMinimumHeight(32)
        self.body.addWidget(self.target)
        if n > 1:
            more = QLabel(", ".join(names[:6]) + ("…" if n > 6 else ""))
            more.setObjectName("Muted")
            more.setWordWrap(True)
            self.body.addWidget(more)
        self.add_button(verb, "primary", self.accept)
        self.add_button("Cancelar", "cancel", self.reject)


class PermDialog(Dialog):
    """Permissões (chmod): leitura, gravação e execução para dono, grupo e outros, com o número octal."""

    def __init__(self, parent, names, mode):
        super().__init__(parent, "Permissões", ", ".join(names[:3]) + ("…" if len(names) > 3 else ""), width=420)
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(8)
        self.checks = {}
        for c, t in enumerate(("Ler", "Gravar", "Executar"), start=1):
            h = QLabel(t)
            h.setObjectName("Muted")
            g.addWidget(h, 0, c, Qt.AlignCenter)
        for r, (who, shift) in enumerate((("Dono", 6), ("Grupo", 3), ("Outros", 0)), start=1):
            g.addWidget(QLabel(who), r, 0)
            for c, bit in enumerate((4, 2, 1), start=1):
                ck = QCheckBox()
                ck.setChecked(bool(mode >> shift & bit))
                ck.toggled.connect(self._sync_octal)
                self.checks[(shift, bit)] = ck
                g.addWidget(ck, r, c, Qt.AlignCenter)
        self.body.addLayout(g)
        row = QHBoxLayout()
        row.addWidget(QLabel("Octal:"))
        self.octal = QLineEdit()
        self.octal.setMaxLength(4)
        self.octal.setFixedWidth(80)
        self.octal.textEdited.connect(self._from_octal)
        row.addWidget(self.octal)
        row.addStretch(1)
        self.body.addLayout(row)
        self._sync_octal()
        self.add_button("Aplicar", "primary", self.accept)
        self.add_button("Cancelar", "cancel", self.reject)

    def mode(self):
        return sum(bit << shift for (shift, bit), ck in self.checks.items() if ck.isChecked())

    def _sync_octal(self):
        self.octal.setText(f"{self.mode():03o}")

    def _from_octal(self, text):
        try:
            m = int(text or "0", 8)
        except ValueError:
            return
        for (shift, bit), ck in self.checks.items():
            ck.blockSignals(True)
            ck.setChecked(bool(m >> shift & bit))
            ck.blockSignals(False)


def _esc(t):
    import html
    return html.escape(t)


def ask_overwrite(parent, names):
    """Arquivos que já existem no destino: substituir todos, pular esses ou cancelar."""
    m = QMessageBox(parent)
    m.setWindowTitle("Arquivos já existem")
    m.setIcon(QMessageBox.Warning)
    n = len(names)
    m.setText(f"{n} item{'s' if n > 1 else ''} já existe{'m' if n > 1 else ''} no destino: "
              + ", ".join(names[:4]) + ("…" if n > 4 else ""))
    m.setInformativeText("Substituir pelos novos ou pular os que já existem?")
    rep = m.addButton("Substituir", QMessageBox.AcceptRole)
    skip = m.addButton("Pular estes", QMessageBox.ActionRole)
    m.addButton("Cancelar", QMessageBox.RejectRole)
    m.setDefaultButton(rep)
    m.exec()
    return {rep: "replace", skip: "skip"}.get(m.clickedButton(), "cancel")


# ---------------------------------------------------------------- a aba
class SFTPSession(Session):
    proto = "SFTP"

    def __init__(self, conn, password="", settings=None, env=None):
        self.worker = None
        self.pw_cache = {}
        self.remote_path = ""
        self.home = ""
        self.transfers = {}
        self._tid = 0
        self._after = {}       # id da transferência -> função ao terminar bem
        self.edits = {}        # arquivo temporário -> {"remote_dir", "mtime"} (abertos para editar)
        self._fail_after = {}  # id da transferência -> função se der erro
        self.active = "local"
        super().__init__(conn, password, settings, env)

    def supports(self, feature):
        return False

    def info(self):
        n = sum(1 for t in self.transfers.values() if t["state"] == "run")
        base = f"SFTP · {self.conn.address()} · {self.remote_path or '…'}"
        return base + (f"    ·    {n} transferência(s) em andamento" if n else "")

    # ------------------------------------------------------------ montagem
    def _make_view(self):
        w = QWidget()
        w.setObjectName("FilesView")
        w.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 6)
        lay.setSpacing(6)
        a = theme.ACCENT
        w.setStyleSheet(f"""
            QLabel#PaneTitle {{ font-weight: 600; font-size: 11pt; }}
            QFrame#FilePane[active="true"] QLabel#PaneTitle {{ color: {a}; }}
            QFrame#FilePane QTreeWidget {{ border: 1px solid {theme.BORDER}; border-radius: 4px; }}
            QFrame#FilePane[active="true"] QTreeWidget {{ border: 1px solid {theme.alpha(a, 0.75)}; }}
            QFrame#FilePane QTreeWidget::item {{ min-height: 24px; }}
            QWidget#KeyBar QToolButton {{ padding: 4px 8px; border-radius: 4px; }}
            QWidget#KeyBar QToolButton:hover {{ background: {theme.alpha(a, 0.14)}; }}
        """)
        # os dois lados
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(10)
        self.lp = FilePane("local", "Este computador", "computer", os.sep)
        self.rp = FilePane("remote", f"{self.conn.title()}  ·  {self.conn.address()}", "folder-remote")
        self.lp.home = os.path.expanduser("~")
        for p in (self.lp, self.rp):
            split.addWidget(p)
            p.activated.connect(lambda p=p: self._set_active(p.side))
            p.tree.itemDoubleClicked.connect(lambda it, _c, p=p: self._open_item(p, it))
            p.tree.key.connect(lambda k, p=p: self._key(p, k))
            p.tree.dropped.connect(lambda side, paths, target, p=p: self._dropped(p, side, paths, target))
            p.tree.setContextMenuPolicy(Qt.CustomContextMenu)
            p.tree.customContextMenuRequested.connect(lambda pos, p=p: self._menu(p, pos))
        self.lp.go.connect(self._local_go)
        self.rp.go.connect(self.remote_go)
        # transferências
        tbox = QWidget()
        tl = QVBoxLayout(tbox)
        tl.setContentsMargins(0, 4, 0, 0)
        tl.setSpacing(4)
        th = QHBoxLayout()
        self.t_title = QLabel("Transferências")
        self.t_title.setObjectName("PaneTitle")
        th.addWidget(self.t_title)
        th.addStretch(1)
        self.b_clear = btn("Limpar concluídas", "tool", self._clear_done)
        self.b_clear.setIcon(_ticon("edit-clear-history", "delete"))
        th.addWidget(self.b_clear)
        tl.addLayout(th)
        self.ttree = QTreeWidget()
        self.ttree.setHeaderLabels(["Arquivo", "Direção", "Destino", "Progresso", "Situação"])
        self.ttree.setRootIsDecorated(False)
        self.ttree.setUniformRowHeights(True)
        h = self.ttree.header()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        self.ttree.setColumnWidth(1, 110)
        self.ttree.setColumnWidth(2, 260)
        self.ttree.setColumnWidth(3, 200)
        self.ttree.setColumnWidth(4, 230)
        self.ttree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ttree.customContextMenuRequested.connect(self._transfer_menu)
        tl.addWidget(self.ttree, 1)
        vsplit = QSplitter(Qt.Vertical)
        vsplit.setChildrenCollapsible(False)
        vsplit.addWidget(split)
        vsplit.addWidget(tbox)
        vsplit.setStretchFactor(0, 4)
        vsplit.setStretchFactor(1, 1)
        vsplit.setSizes([620, 160])
        lay.addWidget(vsplit, 1)
        # barra de teclas
        bar = QWidget()
        bar.setObjectName("KeyBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(0, 2, 0, 0)
        bl.setSpacing(2)

        def kb(key, text, ico, fb, slot, tip):
            b = QToolButton()
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setIcon(_ticon(ico, fb))
            b.setText(f"{key}  {text}")
            b.setToolTip(tip)
            b.clicked.connect(slot)
            bl.addWidget(b)
            return b
        kb("F2", "Renomear", "edit-rename", "edit", self.rename_current, "Renomear o item selecionado")
        kb("F4", "Editar", "document-edit", "edit", self.edit_selected,
           "Abrir para editar; ao salvar, o arquivo do servidor é atualizado sozinho")
        self.k_copy = kb("F5", "Copiar", "edit-copy", "copy", lambda: self.copy_selected(False),
                         "Copiar a seleção para a pasta do outro lado")
        self.k_move = kb("F6", "Mover", "go-next", "play", lambda: self.copy_selected(True),
                         "Mover a seleção para a pasta do outro lado (apaga a origem depois de copiar)")
        kb("F7", "Nova pasta", "folder-new", "newfolder", self.new_folder, "Criar uma pasta no lado ativo")
        kb("F8", "Excluir", "edit-delete", "delete", self.delete_selected, "Excluir a seleção (Delete)")
        kb("F9", "Permissões", "document-properties", "lock", self.properties_selected,
           "Mudar as permissões (chmod) da seleção")
        bl.addStretch(1)
        self.b_term = btn("Terminal SSH", "tool", self.open_terminal, "Abrir um terminal SSH nesta conexão")
        self.b_term.setIcon(_ticon("utilities-terminal", "keyboard"))
        bl.addWidget(self.b_term)
        lay.addWidget(bar)
        # atalhos que não conflitam com a janela
        from PySide6.QtGui import QKeySequence, QShortcut
        for seq, fn in (("Ctrl+R", lambda: self._pane().refresh()),
                        ("Ctrl+H", lambda: [p.set_hidden(not self._pane().show_hidden) for p in (self.lp, self.rp)]),
                        ("Ctrl+F", lambda: self._pane().show_filter(True)),
                        ("Alt+Left", lambda: self._pane().back()), ("Alt+Right", lambda: self._pane().forward())):
            QShortcut(QKeySequence(seq), w, fn, context=Qt.WidgetWithChildrenShortcut)
        # pasta local acompanha mudanças feitas por fora (gerenciador de arquivos, download terminado)
        self.lwatch = QFileSystemWatcher(w)
        self._lrefresh = QTimer(w)
        self._lrefresh.setSingleShot(True)
        self._lrefresh.setInterval(250)
        self._lrefresh.timeout.connect(lambda: self._local_go(self.lp.path))
        self.lwatch.directoryChanged.connect(lambda _p: self._lrefresh.start())
        # arquivos abertos para editar: conferidos a cada segundo e meio
        self._edit_timer = QTimer(w)
        self._edit_timer.setInterval(1500)
        self._edit_timer.timeout.connect(self._check_edits)
        self._local_go(self.lp.home)
        self._set_active("local")
        return w

    # ------------------------------------------------------------ conexão
    def _start_engine(self):
        self.hangup(silent=True)
        self.set_state("connecting", f"Abrindo SFTP em {self.conn.address()}…")
        self.started = time.time()
        wk = Worker(self)
        wk.sig.connected.connect(self._connected)
        wk.sig.listed.connect(self._listed)
        wk.sig.failed.connect(self._failed)
        wk.sig.progress.connect(self._progress)
        wk.sig.done.connect(self._done)
        wk.sig.changed.connect(lambda: self.remote_go(self.remote_path))
        wk.sig.local_changed.connect(lambda: self._lrefresh.start())
        self.worker = wk
        wk.put("connect")

    def start(self):
        self._start_engine()

    def hangup(self, silent=False, keep_tunnel=False):
        self._rc_timer.stop()
        if self.worker:
            w, self.worker = self.worker, None
            for sig in ("connected", "listed", "failed", "progress", "done", "changed", "local_changed"):
                try:
                    getattr(w.sig, sig).disconnect()
                except (RuntimeError, TypeError):
                    pass
            w.cancel.update(self.transfers)
            w.stop()
        if getattr(self, "_edit_timer", None):
            self._edit_timer.stop()
        if not silent and self.state != "closed":
            self.set_state("closed", "Você encerrou a conexão.")

    def _connected(self, home):
        self.home = self.rp.home = home
        self.log.emit("ok", f"SFTP: conectado a {self.conn.address()}")
        self.set_state("connected")
        self.remote_go(home)
        if self.edits:
            self._edit_timer.start()

    def _failed(self, msg):
        if self.state == "connecting" or not self.worker or not self.worker.sftp:
            self.log.emit("error", f"SFTP {self.conn.address()}: {msg}")
            self.set_state("error" if msg != "Conexão cancelada." else "closed", msg)
        else:
            message(self.window(), "Arquivos", msg, "error")

    def open_terminal(self):
        page = getattr(self.window(), "p_conn", None)
        if page is not None:
            page.open(self.conn, files=False)

    # ------------------------------------------------------------ lados
    def _pane(self, side=None):
        return self.lp if (side or self.active) == "local" else self.rp

    def _other(self, p):
        return self.rp if p is self.lp else self.lp

    def _set_active(self, side):
        self.active = side
        self.lp.set_active(side == "local")
        self.rp.set_active(side == "remote")
        up = side == "local"
        self.k_copy.setText("F5  Enviar  →" if up else "F5  ←  Baixar")
        self.k_move.setText("F6  Mover  →" if up else "F6  ←  Mover")

    def remote_go(self, path):
        if self.worker and path:
            self.worker.put("list", path)

    def _listed(self, path, entries):
        self.remote_path = path
        self.rp.fill(path, entries)
        self.state_changed.emit(self)

    def _local_go(self, path):
        path = os.path.expanduser(path or "")
        if not os.path.isdir(path):
            if self.lp.path:
                message(self.window(), "Arquivos", f"A pasta não existe: {path}", "warn")
            return
        try:
            entries = local_list(path)
        except OSError as e:
            message(self.window(), "Arquivos", f"Não foi possível abrir {path}: {e.strerror or e}", "error")
            return
        old = self.lp.path
        self.lp.fill(path, entries)
        if old != path:
            if old and old in self.lwatch.directories():
                self.lwatch.removePath(old)
            self.lwatch.addPath(path)
        try:
            free = shutil.disk_usage(path).free
            self.lp.h_info.setText(f"{human(free)} livres")
        except OSError:
            self.lp.h_info.setText("")

    def _open_item(self, p, it):
        if it.up or it.entry.is_dir:
            p.navigate(it.path)
        elif p is self.rp:
            self.edit_remote(it.path)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(it.path))

    def _key(self, p, k):
        self._set_active(p.side)
        if k == "Backspace":
            p.up()
        elif k == "Enter":
            it = p.tree.currentItem()
            if it is not None:
                self._open_item(p, it)
        elif k == "Tab":
            o = self._other(p)
            o.tree.setFocus()
            self._set_active(o.side)
        else:
            {"F2": self.rename_current, "F4": self.edit_selected, "F5": lambda: self.copy_selected(False),
             "F6": lambda: self.copy_selected(True), "F7": self.new_folder, "F8": self.delete_selected,
             "F9": self.properties_selected}[k]()

    def _menu(self, p, pos):
        self._set_active(p.side)
        sel = p.tree.selected()
        m = QMenu(self)
        up = p is self.lp
        if sel:
            m.addAction(_ticon("go-next" if up else "go-previous", "play"),
                        "Enviar para o servidor" if up else "Baixar para este computador",
                        lambda: self.copy_selected(False, ask_target=False))
            if len(sel) == 1 and not sel[0].entry.is_dir:
                m.addAction(_ticon("document-edit", "edit"), "Editar", self.edit_selected)
                if up:
                    m.addAction(_ticon("document-open", "folder"), "Abrir",
                                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(sel[0].path)))
            m.addSeparator()
            if len(sel) == 1:
                m.addAction(_ticon("edit-rename", "edit"), "Renomear…\tF2", self.rename_current)
            m.addAction(_ticon("edit-copy", "copy"), "Copiar caminho",
                        lambda: QGuiApplication.clipboard().setText("\n".join(i.path for i in sel)))
            m.addAction(_ticon("document-properties", "lock"), "Permissões…\tF9", self.properties_selected)
            m.addSeparator()
            m.addAction(_ticon("edit-delete", "delete"), "Excluir…\tF8", self.delete_selected)
            m.addSeparator()
        m.addAction(_ticon("folder-new", "newfolder"), "Nova pasta…\tF7", self.new_folder)
        m.addAction(_ticon("view-refresh", "refresh"), "Atualizar\tCtrl+R", p.refresh)
        a = m.addAction("Mostrar ocultos\tCtrl+H", lambda: [x.set_hidden(not p.show_hidden) for x in (self.lp, self.rp)])
        a.setCheckable(True)
        a.setChecked(p.show_hidden)
        if up:
            m.addAction(_ticon("system-file-manager", "folder"), "Abrir no gerenciador de arquivos",
                        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(p.path)))
        m.exec(p.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------ comandos (no lado ativo)
    def copy_selected(self, move=False, ask_target=True):
        src = self._pane()
        dst = self._other(src)
        sel = src.tree.selected()
        if not sel:
            return
        if src is self.rp and not self.worker:
            return
        target = dst.path
        upload = src is self.lp
        if ask_target:
            d = TransferDialog(self.window(), "Mover" if move else ("Enviar" if upload else "Baixar"),
                               [i.entry.name for i in sel], target, upload)
            if not d.exec():
                return
            target = d.target.text().strip() or target
        self._transfer(src.side, [i.path for i in sel], target, move)

    def _dropped(self, p, side, paths, target):
        self._set_active(p.side)
        src = "local" if side in ("local", "ext") else "remote"
        if src == p.side:
            return
        self._transfer(src, paths, target)

    def _transfer(self, src_side, paths, target, move=False):
        if not self.worker or not paths or not target:
            return
        upload = src_side == "local"
        base = os.path.basename if upload else posixpath.basename
        names = [base(p.rstrip("/")) for p in paths]
        if upload:
            known = self.rp.names() if target == self.rp.path else set()
            exists = [n for n in names if n in known]
        else:
            exists = [n for n in names if os.path.exists(os.path.join(target, n))]
        if exists:
            r = ask_overwrite(self.window(), exists)
            if r == "cancel":
                return
            if r == "skip":
                paths = [p for p, n in zip(paths, names) if n not in exists]
        for p in paths:
            if upload:
                self.upload([p], target, move)
            else:
                self.download([p], target, move)

    def rename_current(self):
        p = self._pane()
        it = p.tree.currentItem()
        if it is None or it.up:
            return
        name, ok = QInputDialog.getText(self.window(), "Renomear", "Novo nome:", text=it.entry.name)
        name = name.strip()
        if not ok or not name or name == it.entry.name or "/" in name:
            return
        if p is self.rp:
            if self.worker:
                self.worker.put("rename", it.path, posixpath.join(p.path, name))
        else:
            try:
                os.rename(it.path, os.path.join(p.path, name))
            except OSError as e:
                message(self.window(), "Renomear", f"Não foi possível renomear: {e.strerror or e}", "error")
            self._local_go(p.path)

    def new_folder(self):
        p = self._pane()
        where = "no servidor" if p is self.rp else "neste computador"
        name, ok = QInputDialog.getText(self.window(), "Nova pasta", f"Nome da pasta {where}:")
        name = name.strip()
        if not ok or not name or "/" in name:
            return
        if p is self.rp:
            if self.worker:
                self.worker.put("mkdir", posixpath.join(p.path, name))
        else:
            try:
                os.mkdir(os.path.join(p.path, name))
            except OSError as e:
                message(self.window(), "Nova pasta", f"Não foi possível criar a pasta: {e.strerror or e}", "error")
            self._local_go(p.path)

    def delete_selected(self):
        p = self._pane()
        sel = p.tree.selected()
        if not sel:
            return
        paths = [i.path for i in sel]
        names = ", ".join(i.entry.name for i in sel[:4]) + ("…" if len(sel) > 4 else "")
        if p is self.rp:
            if ask(self.window(), "Excluir no servidor", f"Excluir {len(paths)} item(ns) do servidor: {names}?",
                   details="Pastas são apagadas com tudo o que têm dentro. Não dá para desfazer.",
                   yes="Excluir", yes_kind="danger", kind="error") and self.worker:
                self.worker.put("remove", paths)
        else:
            if not ask(self.window(), "Excluir", f"Mover {len(paths)} item(ns) para a lixeira: {names}?",
                       yes="Excluir", yes_kind="danger", kind="warn"):
                return
            for path in paths:
                try:
                    _remove_local(path)
                except OSError as e:
                    message(self.window(), "Excluir", f"Não foi possível excluir {path}: {e.strerror or e}", "error")
                    break
            self._local_go(p.path)

    def properties_selected(self):
        p = self._pane()
        sel = p.tree.selected()
        if not sel:
            return
        d = PermDialog(self.window(), [i.entry.name for i in sel], stat.S_IMODE(sel[0].entry.mode))
        if not d.exec():
            return
        mode = d.mode()
        if p is self.rp:
            if self.worker:
                self.worker.put("chmod", [i.path for i in sel], mode)
        else:
            for i in sel:
                try:
                    os.chmod(i.path, mode)
                except OSError as e:
                    message(self.window(), "Permissões", f"{i.entry.name}: {e.strerror or e}", "error")
                    break
            self._local_go(p.path)

    def edit_selected(self):
        p = self._pane()
        it = p.tree.currentItem()
        sel = p.tree.selected()
        if sel and (it is None or it not in sel):
            it = sel[0]
        if it is None or it.up or it.entry.is_dir:
            return
        if p is self.rp:
            self.edit_remote(it.path)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(it.path))

    # ------------------------------------------------------------ editar arquivo do servidor
    def edit_remote(self, remote):
        """Baixa para uma pasta temporária, abre no programa padrão e envia de volta cada vez que for salvo."""
        if not self.worker:
            return
        key = hashlib.sha1(f"{self.conn.id}:{remote}".encode()).hexdigest()[:12]
        d = os.path.join(tempfile.gettempdir(), f"remotescope-{os.getuid()}", "editar", key)
        os.makedirs(d, exist_ok=True)
        local = os.path.join(d, posixpath.basename(remote))
        self.edits.pop(local, None)  # baixando de novo: não reenviar a cópia antiga

        def opened():
            try:
                self.edits[local] = {"remote_dir": posixpath.dirname(remote), "mtime": os.path.getmtime(local),
                                     "remote": remote}
            except OSError:
                return
            self._edit_timer.start()
            QDesktopServices.openUrl(QUrl.fromLocalFile(local))
            self.log.emit("info", f"SFTP: editando {remote} (salve no programa para atualizar o servidor)")
        tid = self.download([remote], d)
        if tid:
            self._after[tid] = opened

    def _check_edits(self):
        if not self.worker:
            return
        for local, e in list(self.edits.items()):
            try:
                m = os.path.getmtime(local)
            except OSError:
                del self.edits[local]
                continue
            if m != e["mtime"] and not e.get("busy"):
                e["mtime"] = m
                e["busy"] = True
                tid = self.upload([local], e["remote_dir"], label="⇧ salvar")

                def sent(e=e):
                    e["busy"] = False
                    self.log.emit("ok", f"SFTP: {e['remote']} atualizado no servidor")
                if tid:
                    self._after[tid] = sent
                    self._fail_after[tid] = lambda e=e: e.update(busy=False)

    # ------------------------------------------------------------ transferências
    def _new_transfer(self, name, direction, dest):
        self._tid += 1
        it = QTreeWidgetItem([name, direction, dest, "", "na fila"])
        it.setToolTip(2, dest)
        self.ttree.insertTopLevelItem(0, it)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setTextVisible(False)
        bar.setFixedHeight(10)
        holder = QWidget()
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(4, 0, 8, 0)
        hl.addWidget(bar)
        self.ttree.setItemWidget(it, 3, holder)
        self.transfers[self._tid] = {"item": it, "bar": bar, "state": "run", "t0": time.monotonic()}
        self._update_ttitle()
        return self._tid

    def _update_ttitle(self):
        run = sum(1 for t in self.transfers.values() if t["state"] == "run")
        self.t_title.setText(f"Transferências  ·  {run} em andamento" if run else "Transferências")

    def upload(self, paths, remote_dir, move=False, label=None):
        if not self.worker or not remote_dir:
            return None
        tid = None
        for p in paths:
            tid = self._new_transfer(os.path.basename(p.rstrip("/")), label or ("⇧ mover" if move else "⇧ enviar"),
                                     remote_dir)
            self.worker.put("put", tid, p, remote_dir, move)
        return tid

    def download(self, paths, local_dir, move=False):
        if not self.worker:
            return None
        tid = None
        for p in paths:
            tid = self._new_transfer(posixpath.basename(p.rstrip("/")), "⇩ mover" if move else "⇩ baixar",
                                     local_dir)
            self.worker.put("get", tid, p, local_dir, move)
        return tid

    def _progress(self, tid, done, total):
        t = self.transfers.get(tid)
        if not t:
            return
        t["bar"].setValue(int(done * 1000 / total) if total else 1000)
        el = max(0.001, time.monotonic() - t["t0"])
        t["item"].setText(4, f"{human(done)} de {human(total)} · {human(done / el)}/s")

    def _done(self, tid, err):
        t = self.transfers.get(tid)
        after = self._after.pop(tid, None)
        fail = self._fail_after.pop(tid, None)
        if not t:
            return
        t["state"] = "err" if err else "ok"
        set_prop(t["bar"], "state", "error" if err else "done")
        if err:
            t["item"].setText(4, "cancelado" if err == "cancelado" else "erro: " + err)
            t["item"].setForeground(4, _brush(theme.MUTED if err == "cancelado" else theme.ERROR))
            if err != "cancelado":
                self.log.emit("error", f"SFTP: {t['item'].text(0)}: {err}")
            if fail:
                fail()
        else:
            t["bar"].setValue(1000)
            el = time.monotonic() - t["t0"]
            t["item"].setText(4, f"concluído em {el:.1f} s".replace(".", ","))
            t["item"].setForeground(4, _brush(theme.GREEN))
            if t["item"].text(1).startswith("⇩") and t["item"].text(2) == self.lp.path:
                self._lrefresh.start()
            if after:
                after()
        self._update_ttitle()
        self.state_changed.emit(self)

    def _transfer_menu(self, pos):
        it = self.ttree.itemAt(pos)
        m = QMenu(self)
        tid = next((k for k, v in self.transfers.items() if v["item"] is it), None)
        if tid and self.transfers[tid]["state"] == "run" and self.worker:
            m.addAction(_ticon("process-stop", "close"), "Cancelar", lambda: self.worker.cancel.add(tid))
        m.addAction(_ticon("edit-clear-history", "delete"), "Limpar concluídas", self._clear_done)
        m.exec(self.ttree.viewport().mapToGlobal(pos))

    def _clear_done(self):
        for k in [k for k, v in self.transfers.items() if v["state"] != "run"]:
            v = self.transfers.pop(k)
            self.ttree.takeTopLevelItem(self.ttree.indexOfTopLevelItem(v["item"]))
        self._update_ttitle()
