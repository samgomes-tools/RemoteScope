"""Aba de arquivos (SFTP): este computador à esquerda, servidor à direita, fila de transferências embaixo."""
import os
import posixpath
import queue
import stat
import threading
import time

from PySide6.QtCore import QDir, QMimeData, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDrag, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QFileSystemModel, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QMenu, QProgressBar, QSplitter, QTreeView, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import theme
from .kit import ask, btn, message

from ..core import sshlib
from . import sshflow
from .sessions import Session

REMOTE_MIME = "application/x-remotescope-remote"


def _ibtn(ico, slot, tip):
    """Botão quadrado só com ícone, da mesma altura dos campos de caminho."""
    from . import icons
    from PySide6.QtCore import QSize
    b = btn("", "tool", slot, tip)
    b.setIcon(icons.icon(ico))
    b.setIconSize(QSize(16, 16))
    b.setFixedSize(34, 34)
    return b


def human(n):
    if n is None or n < 0:
        return ""
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}".replace(".", ",")
        n /= 1024


def perms(mode):
    return stat.filemode(mode) if mode else ""


class _Sig(QObject):
    listed = Signal(str, object)          # caminho, entradas
    failed = Signal(str)                  # mensagem
    connected = Signal(str)               # pasta inicial
    progress = Signal(int, int, int)      # id da transferência, feito, total
    done = Signal(int, str)               # id, erro ("" = ok)
    changed = Signal()                    # pasta remota mudou (recarregar)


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
                    self.sig.done.emit(tid, str(e) or e.__class__.__name__)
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

    def op_remove(self, paths):
        for p in paths:
            st = self.sftp.lstat(p)
            if stat.S_ISDIR(st.st_mode):
                sshlib.rmtree(self.sftp, p)
            else:
                self.sftp.remove(p)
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

    def op_get(self, tid, remote, local_dir):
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
        self.sig.done.emit(tid, "")

    def op_put(self, tid, local, remote_dir):
        name = os.path.basename(local.rstrip("/"))
        dest = posixpath.join(remote_dir, name)
        if os.path.isdir(local):
            files = []
            for root, dirs, fs in os.walk(local):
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
            self.sig.progress.emit(tid, total, total)
        else:
            size = os.path.getsize(local)
            self.sftp.put(local, dest, callback=self._cb(tid, 0, size))
            self.sig.progress.emit(tid, size, size)
        self.sig.done.emit(tid, "")
        self.sig.changed.emit()


class LocalModel(QFileSystemModel):
    HEAD = ("Nome", "Tamanho", "Tipo", "Modificado")

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole and section < len(self.HEAD):
            return self.HEAD[section]
        return super().headerData(section, orientation, role)


class RemoteTree(QTreeWidget):
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    def mimeData(self, items):
        md = QMimeData()
        md.setData(REMOTE_MIME, "\n".join(i.data(0, Qt.UserRole) for i in items if i.data(0, Qt.UserRole)).encode())
        return md

    def mimeTypes(self):
        return [REMOTE_MIME, "text/uri-list"]

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.dropped.emit(paths)
            e.acceptProposedAction()


class LocalTree(QTreeView):
    dropped_remote = Signal(list, str)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    def _target_dir(self, pos):
        idx = self.indexAt(pos)
        m = self.model()
        if idx.isValid():
            p = m.filePath(idx)
            return p if m.isDir(idx) else os.path.dirname(p)
        return m.filePath(self.rootIndex())

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            e.acceptProposedAction()
        else:
            e.ignore()  # arrastar entre pastas locais fica para o gerenciador de arquivos

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            paths = bytes(e.mimeData().data(REMOTE_MIME)).decode().split("\n")
            self.dropped_remote.emit([p for p in paths if p], self._target_dir(e.position().toPoint()))
            e.acceptProposedAction()

    def startDrag(self, actions):
        idx = self.selectedIndexes()
        m = self.model()
        urls = list(dict.fromkeys(m.filePath(i) for i in idx if i.column() == 0))
        if not urls:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(u) for u in urls])
        d = QDrag(self)
        d.setMimeData(md)
        d.exec(Qt.CopyAction)


class SFTPSession(Session):
    proto = "SFTP"

    def __init__(self, conn, password="", settings=None, env=None):
        self.worker = None
        self.pw_cache = {}
        self.remote_path = ""
        self.home = ""
        self.transfers = {}
        self._tid = 0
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
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        split = QSplitter(Qt.Horizontal)
        # local
        lw = QWidget()
        ll = QVBoxLayout(lw)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(6)
        t = QLabel("Este computador")
        t.setObjectName("Section")
        ll.addWidget(t)
        self.l_path = QLineEdit(QDir.homePath())
        self.l_path.setFixedHeight(34)
        self.l_path.returnPressed.connect(lambda: self._local_go(self.l_path.text()))
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(_ibtn("up", lambda: self._local_go(os.path.dirname(self._local_dir())), "Pasta acima"))
        row.addWidget(_ibtn("home", lambda: self._local_go(QDir.homePath()), "Pasta pessoal"))
        row.addWidget(self.l_path, 1)
        row.addWidget(_ibtn("refresh", lambda: self._local_go(self._local_dir()), "Atualizar"))
        ll.addLayout(row)
        self.lmodel = LocalModel()
        self.lmodel.setRootPath("")
        self.lmodel.setFilter(QDir.AllEntries | QDir.NoDotAndDotDot | QDir.AllDirs)
        self.ltree = LocalTree()
        self.ltree.setModel(self.lmodel)
        self.ltree.setRootIndex(self.lmodel.index(QDir.homePath()))
        self.ltree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.ltree.setRootIsDecorated(False)
        self.ltree.setItemsExpandable(False)
        self.ltree.setAlternatingRowColors(True)
        self.ltree.setSortingEnabled(True)
        self.ltree.sortByColumn(0, Qt.AscendingOrder)
        self.ltree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ltree.doubleClicked.connect(self._local_open)
        self.ltree.dropped_remote.connect(self._download_to)
        ll.addWidget(self.ltree, 1)
        split.addWidget(lw)
        # meio
        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(4, 0, 4, 0)
        ml.addStretch(1)
        self.b_up = btn("ENVIAR  →", "green", self.upload_selected, "Enviar o que está selecionado à esquerda")
        self.b_down = btn("←  BAIXAR", "blue", self.download_selected, "Baixar o que está selecionado à direita")
        for b in (self.b_up, self.b_down):
            b.setMinimumWidth(120)
            ml.addWidget(b)
        ml.addStretch(1)
        split.addWidget(mid)
        # remoto
        rw = QWidget()
        rl = QVBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)
        self.r_title = QLabel(f"Servidor · {self.conn.title()}")
        self.r_title.setObjectName("Section")
        rl.addWidget(self.r_title)
        self.r_path = QLineEdit()
        self.r_path.setFixedHeight(34)
        self.r_path.returnPressed.connect(lambda: self.remote_go(self.r_path.text()))
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(_ibtn("up", lambda: self.remote_go(posixpath.dirname(self.remote_path.rstrip("/")) or "/"),
                            "Pasta acima"))
        row.addWidget(_ibtn("home", lambda: self.remote_go(self.home or "."), "Pasta pessoal no servidor"))
        row.addWidget(self.r_path, 1)
        row.addWidget(_ibtn("refresh", lambda: self.remote_go(self.remote_path), "Atualizar"))
        row.addWidget(_ibtn("newfolder", self.new_folder, "Nova pasta no servidor"))
        rl.addLayout(row)
        self.rtree = RemoteTree()
        self.rtree.setHeaderLabels(["Nome", "Tamanho", "Modificado", "Permissões"])
        self.rtree.setRootIsDecorated(False)
        self.rtree.setAlternatingRowColors(True)
        self.rtree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.rtree.setUniformRowHeights(True)
        self.rtree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.rtree.itemDoubleClicked.connect(self._remote_open)
        self.rtree.dropped.connect(lambda paths: self.upload(paths, self.remote_path))
        self.rtree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.rtree.customContextMenuRequested.connect(self._remote_menu)
        rl.addWidget(self.rtree, 1)
        split.addWidget(rw)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(2, 1)
        lay.addWidget(split, 1)
        # transferências
        t = QLabel("Transferências")
        t.setObjectName("Section")
        lay.addWidget(t)
        self.ttree = QTreeWidget()
        self.ttree.setHeaderLabels(["Arquivo", "Direção", "Progresso", "Situação"])
        self.ttree.setRootIsDecorated(False)
        self.ttree.setMaximumHeight(150)
        self.ttree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ttree.setColumnWidth(2, 220)
        self.ttree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ttree.customContextMenuRequested.connect(self._transfer_menu)
        lay.addWidget(self.ttree)
        w.setAttribute(Qt.WA_StyledBackground, True)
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
        self.worker = wk
        wk.put("connect")

    def start(self):
        self._start_engine()

    def hangup(self, silent=False, keep_tunnel=False):
        self._rc_timer.stop()
        if self.worker:
            w, self.worker = self.worker, None
            for sig in ("connected", "listed", "failed", "progress", "done", "changed"):
                try:
                    getattr(w.sig, sig).disconnect()
                except (RuntimeError, TypeError):
                    pass
            w.cancel.update(self.transfers)
            w.stop()
        if not silent and self.state != "closed":
            self.set_state("closed", "Você encerrou a conexão.")

    def _connected(self, home):
        self.home = home
        self.log.emit("ok", f"SFTP: conectado a {self.conn.address()}")
        self.set_state("connected")
        self.remote_go(home)

    def _failed(self, msg):
        if self.state == "connecting" or not self.worker or not self.worker.sftp:
            self.log.emit("error", f"SFTP {self.conn.address()}: {msg}")
            self.set_state("error" if msg != "Conexão cancelada." else "closed", msg)
        else:
            message(self.window(), "Arquivos", msg, "error")

    # ------------------------------------------------------------ remoto
    def remote_go(self, path):
        if self.worker and path:
            self.worker.put("list", path)

    def _listed(self, path, entries):
        self.remote_path = path
        self.r_path.setText(path)
        t = self.rtree
        t.setUpdatesEnabled(False)
        t.clear()
        items = []
        for e in entries:
            it = QTreeWidgetItem(["📁  " + e.name if e.is_dir else "    " + e.name,
                                  "" if e.is_dir else human(e.size),
                                  time.strftime("%d/%m/%Y %H:%M", time.localtime(e.mtime)) if e.mtime else "",
                                  perms(e.mode)])
            it.setData(0, Qt.UserRole, posixpath.join(path, e.name))
            it.setData(1, Qt.UserRole, e.is_dir)
            if e.is_dir:
                it.setForeground(0, _brush(theme.ACCENT))
            items.append(it)
        t.addTopLevelItems(items)
        t.setUpdatesEnabled(True)
        self.state_changed.emit(self)

    def _remote_open(self, it):
        if it.data(1, Qt.UserRole):
            self.remote_go(it.data(0, Qt.UserRole))
        else:
            self.download([it.data(0, Qt.UserRole)], self._local_dir())

    def _remote_menu(self, pos):
        sel = self.rtree.selectedItems()
        m = QMenu(self)
        if sel:
            m.addAction(QIcon.fromTheme("download"), "Baixar para a pasta da esquerda", self.download_selected)
            if len(sel) == 1:
                m.addAction(QIcon.fromTheme("edit-rename"), "Renomear…", lambda: self.rename(sel[0]))
            m.addAction(QIcon.fromTheme("edit-copy"), "Copiar caminho", lambda: __import__("PySide6.QtGui", fromlist=["QGuiApplication"])
                        .QGuiApplication.clipboard().setText("\n".join(i.data(0, Qt.UserRole) for i in sel)))
            m.addSeparator()
            m.addAction(QIcon.fromTheme("edit-delete"), "Excluir…", lambda: self.delete(sel))
            m.addSeparator()
        m.addAction(QIcon.fromTheme("folder-new"), "Nova pasta…", self.new_folder)
        m.addAction(QIcon.fromTheme("view-refresh"), "Atualizar", lambda: self.remote_go(self.remote_path))
        m.exec(self.rtree.viewport().mapToGlobal(pos))

    def new_folder(self):
        name, ok = QInputDialog.getText(self.window(), "Nova pasta", "Nome da pasta no servidor:")
        if ok and name.strip() and self.worker:
            self.worker.put("mkdir", posixpath.join(self.remote_path, name.strip()))

    def rename(self, it):
        old = it.data(0, Qt.UserRole)
        name, ok = QInputDialog.getText(self.window(), "Renomear", "Novo nome:", text=posixpath.basename(old))
        if ok and name.strip() and self.worker:
            self.worker.put("rename", old, posixpath.join(posixpath.dirname(old), name.strip()))

    def delete(self, items):
        paths = [i.data(0, Qt.UserRole) for i in items]
        names = ", ".join(posixpath.basename(p) for p in paths[:4]) + ("…" if len(paths) > 4 else "")
        if ask(self.window(), "Excluir no servidor", f"Excluir {len(paths)} item(ns) do servidor: {names}?",
               details="Pastas são apagadas com tudo o que têm dentro. Não dá para desfazer.",
               yes="Excluir", yes_kind="danger", kind="error") and self.worker:
            self.worker.put("remove", paths)

    # ------------------------------------------------------------ local
    def _local_dir(self):
        return self.lmodel.filePath(self.ltree.rootIndex()) or QDir.homePath()

    def _local_go(self, path):
        if os.path.isdir(path):
            self.ltree.setRootIndex(self.lmodel.index(path))
            self.l_path.setText(path)

    def _local_open(self, idx):
        p = self.lmodel.filePath(idx)
        if os.path.isdir(p):
            self._local_go(p)
        else:
            self.upload([p], self.remote_path)

    # ------------------------------------------------------------ transferências
    def _new_transfer(self, name, direction):
        self._tid += 1
        it = QTreeWidgetItem([name, direction, "", "na fila"])
        self.ttree.insertTopLevelItem(0, it)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        self.ttree.setItemWidget(it, 2, bar)
        self.transfers[self._tid] = {"item": it, "bar": bar, "state": "run", "t0": time.monotonic()}
        return self._tid

    def upload_selected(self):
        idx = [i for i in self.ltree.selectedIndexes() if i.column() == 0]
        self.upload([self.lmodel.filePath(i) for i in idx], self.remote_path)

    def download_selected(self):
        self.download([i.data(0, Qt.UserRole) for i in self.rtree.selectedItems()], self._local_dir())

    def upload(self, paths, remote_dir):
        if not self.worker or not remote_dir:
            return
        for p in paths:
            tid = self._new_transfer(os.path.basename(p.rstrip("/")), "⇧ enviar")
            self.worker.put("put", tid, p, remote_dir)

    def download(self, paths, local_dir):
        if not self.worker:
            return
        for p in paths:
            tid = self._new_transfer(posixpath.basename(p.rstrip("/")), "⇩ baixar")
            self.worker.put("get", tid, p, local_dir)

    def _download_to(self, paths, local_dir):
        self.download(paths, local_dir)

    def _progress(self, tid, done, total):
        t = self.transfers.get(tid)
        if not t:
            return
        t["bar"].setValue(int(done * 1000 / total) if total else 1000)
        el = max(0.001, time.monotonic() - t["t0"])
        t["item"].setText(3, f"{human(done)} de {human(total)} · {human(done / el)}/s")

    def _done(self, tid, err):
        t = self.transfers.get(tid)
        if not t:
            return
        t["state"] = "err" if err else "ok"
        from .kit import set_prop
        set_prop(t["bar"], "state", "error" if err else "done")
        if err:
            t["item"].setText(3, "erro: " + err)
            t["item"].setForeground(3, _brush(theme.ERROR))
            self.log.emit("error", f"SFTP: {t['item'].text(0)}: {err}")
        else:
            t["bar"].setValue(1000)
            el = time.monotonic() - t["t0"]
            t["item"].setText(3, f"concluído em {el:.1f} s".replace(".", ","))
            t["item"].setForeground(3, _brush(theme.GREEN))
            if t["item"].text(1).startswith("⇩"):
                self.lmodel.setRootPath(self._local_dir())
        self.state_changed.emit(self)

    def _transfer_menu(self, pos):
        it = self.ttree.itemAt(pos)
        m = QMenu(self)
        tid = next((k for k, v in self.transfers.items() if v["item"] is it), None)
        if tid and self.transfers[tid]["state"] == "run" and self.worker:
            m.addAction("Cancelar", lambda: self.worker.cancel.add(tid))
        m.addAction("Limpar concluídas", self._clear_done)
        m.exec(self.ttree.viewport().mapToGlobal(pos))

    def _clear_done(self):
        for k in [k for k, v in self.transfers.items() if v["state"] != "run"]:
            v = self.transfers.pop(k)
            self.ttree.takeTopLevelItem(self.ttree.indexOfTopLevelItem(v["item"]))


def _brush(c):
    from PySide6.QtGui import QBrush, QColor
    return QBrush(QColor(c))
