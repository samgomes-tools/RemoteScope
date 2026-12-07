"""Janela de atualização: mostra a versão nova, baixa o AppImage, troca o arquivo e reinicia o app."""
import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QLabel, QProgressBar, QTextBrowser

from .kit import Dialog, InlineMessage
from ..app import VERSION
from ..core import update


def fmt_mb(b):
    return f"{b / 1048576:.1f} MB".replace(".", ",")


class _Sig(QObject):
    progress = Signal(int, int)
    finished = Signal(str, str)  # arquivo baixado, erro ("cancelado" se o usuário interrompeu)


class UpdateDialog(Dialog):
    """Oferece a versão nova. No AppImage, atualiza sozinho; fora dele, leva à página do GitHub."""

    def __init__(self, parent, info):
        super().__init__(parent, "Atualização disponível", "", width=520)
        self.info = info
        self.target = update.appimage_path()
        self.problem = update.self_update_problem(info, self.target)
        self.downloaded = ""
        self._cancel = False
        self.sig = _Sig(self)
        self.sig.progress.connect(self._progress)
        self.sig.finished.connect(self._finished)

        title = QLabel(f"O RemoteScope {info['version']} está disponível")
        title.setStyleSheet("font-size: 13pt; font-weight: 600;")
        self.body.addWidget(title)
        sub = QLabel(f"Você usa a versão {VERSION}." + (f"  Download: {fmt_mb(info['size'])}." if info.get("size") else ""))
        sub.setObjectName("Muted")
        self.body.addWidget(sub)
        if info.get("notes"):
            notes = QTextBrowser()
            notes.setOpenExternalLinks(True)
            notes.setMarkdown(info["notes"][:4000])
            notes.setMaximumHeight(200)
            self.body.addWidget(notes)
        self.msg = InlineMessage("", "info")
        self.msg.hide()
        self.body.addWidget(self.msg)
        if self.problem:
            self._show_msg(f"Não dá para atualizar automaticamente: {self.problem}. Baixe a versão nova pela "
                           "página do GitHub.", "info")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.body.addWidget(self.bar)
        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.status.hide()
        self.body.addWidget(self.status)

        self.b_later = self.add_button("Agora não", "cancel", self.reject)
        self.b_page = self.add_button("Ver no GitHub", None, lambda: parent.open_url(info["url"]))
        self.b_go = self.add_button("Atualizar agora", "primary", self._start)
        self.b_go.setVisible(not self.problem)
        self.b_go.setDefault(True)
        self.b_restart = self.add_button("Reiniciar agora", "primary", self._restart)
        self.b_restart.hide()

    def _show_msg(self, text, kind):
        self.msg.set_kind(kind)
        self.msg.setText(text)
        self.msg.show()

    # ------------------------------------------------------------ baixar
    def _start(self):
        self._cancel = False
        self.msg.hide()
        self.b_go.hide()
        self.b_page.hide()
        self.b_later.setText("Cancelar")
        self.b_later.clicked.disconnect()
        self.b_later.clicked.connect(self._stop)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.status.setText("Baixando…")
        self.status.show()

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

    def _progress(self, done, total):
        if total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            self.status.setText(f"Baixando… {fmt_mb(done)} de {fmt_mb(total)}")
        else:
            self.status.setText(f"Baixando… {fmt_mb(done)}")

    def _finished(self, path, err):
        self.bar.hide()
        self.status.hide()
        self.b_later.clicked.disconnect()
        self.b_later.clicked.connect(self.reject)
        if err:
            self.b_later.setText("Fechar")
            self.b_page.show()
            if err != "cancelado":
                self._show_msg(f"Não foi possível atualizar: {err}. O RemoteScope atual continua como estava.",
                               "error")
                self.b_go.setText("Tentar de novo")
                self.b_go.show()
            else:
                self.b_go.show()
            return
        self.downloaded = path
        self.b_later.setText("Depois")
        n = self.parent().p_conn.active_count()
        self._show_msg(f"<b>Pronto: o RemoteScope {self.info['version']} foi instalado.</b><br>Ele começa a valer "
                       "ao reiniciar o app." + (f" As {n} sessões abertas serão desconectadas." if n > 1 else
                                                " A sessão aberta será desconectada." if n == 1 else ""), "ok")
        self.b_restart.show()
        self.b_restart.setDefault(True)

    def _restart(self):
        self.accept()
        self.parent().restart_app(self.target)

    def reject(self):
        if self.bar.isVisible():  # baixando: o Esc cancela o download, não fecha
            self._stop()
            return
        super().reject()
