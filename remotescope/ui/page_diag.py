"""Aba Diagnóstico: sistema, motores e dependências (com instalação pela distro), erros recentes e log."""
import socket
import time

from PySide6.QtCore import QObject, QProcess, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QScrollArea,
                               QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QLayout)

from . import theme
from .kit import btn, message

from ..core import deps
from .widgets import KeyVal, card, hbox, status_dot

LEVEL_COLOR = {"ok": theme.GREEN, "info": theme.TEXT, "warn": theme.WARN, "error": theme.ERROR}


class _ProbeSig(QObject):
    done = Signal(str, str)


class _Probe(QRunnable):
    def __init__(self, host, port):
        super().__init__()
        self.host, self.port = host, port
        self.sig = _ProbeSig()

    def run(self):
        t = time.monotonic()
        try:
            s = socket.create_connection((self.host, self.port), timeout=5)
        except socket.gaierror:
            self.sig.done.emit("error", f"{self.host}: nome não encontrado (DNS).")
            return
        except ConnectionRefusedError:
            self.sig.done.emit("error", f"{self.host}:{self.port} recusou a conexão (nada escutando nessa porta "
                                        "ou firewall).")
            return
        except OSError as e:
            self.sig.done.emit("error", f"{self.host}:{self.port} sem resposta ({e}).")
            return
        ms = (time.monotonic() - t) * 1000
        kind = ""
        try:
            s.settimeout(1.5)
            if self.port in (3389,) or (3380 <= self.port <= 3399):
                # pedido de conexão X.224 mínimo: servidor RDP responde com TPKT 0x03
                s.sendall(bytes.fromhex("030000130ee000000000000100080003000000"))
                kind = "RDP" if s.recv(4)[:1] == b"\x03" else ""
            else:
                b = s.recv(16)
                if b.startswith(b"RFB "):
                    kind = "VNC " + b.decode(errors="replace").strip()
                elif b.startswith(b"SSH-"):
                    kind = b.decode(errors="replace").strip()
        except OSError:
            pass
        finally:
            s.close()
        self.sig.done.emit("ok", f"{self.host}:{self.port} respondeu em {ms:.0f} ms"
                                 + (f" · {kind}" if kind else "") + ".")


class DiagPage(QWidget):
    changed = Signal()

    def __init__(self, env, settings):
        super().__init__()
        self.env, self.settings = env, settings
        self.errors = []
        self.proc = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(22, 18, 22, 22)
        lay.setSpacing(16)
        lay.setSizeConstraint(QLayout.SetMinimumSize)
        sa.setWidget(inner)
        outer.addWidget(sa)

        # resumo
        self.summary, sl = card()
        row = QHBoxLayout()
        row.setSpacing(16)
        self.sum_dot = QWidget()
        self.sum_dot_l = QHBoxLayout(self.sum_dot)
        self.sum_dot_l.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.sum_dot, 0, Qt.AlignTop)
        col = QVBoxLayout()
        self.sum_title = QLabel()
        self.sum_title.setStyleSheet(f"color:{theme.TITLE}; font-size:14pt;")
        self.sum_text = QLabel()
        self.sum_text.setObjectName("Muted")
        self.sum_text.setWordWrap(True)
        col.addWidget(self.sum_title)
        col.addWidget(self.sum_text)
        row.addLayout(col, 1)
        sl.addLayout(row)
        lay.addWidget(self.summary)

        two = QHBoxLayout()
        two.setSpacing(16)
        c1, l1 = card("Sistema")
        self.sys = KeyVal()
        l1.addWidget(self.sys)
        l1.addStretch(1)
        two.addWidget(c1, 1)
        c2, l2 = card("Testar porta")
        l2.addWidget(QLabel("Confere se o computador remoto responde, antes de conectar."))
        self.t_host = QLineEdit()
        self.t_host.setPlaceholderText("servidor ou IP")
        self.t_port = QSpinBox()
        self.t_port.setRange(1, 65535)
        self.t_port.setValue(3389)
        self.t_port.setFixedWidth(100)
        self.b_probe = btn("Testar", "blue", self.probe)
        l2.addLayout(hbox(self.t_host, self.t_port, self.b_probe))
        self.t_result = QLabel()
        self.t_result.setWordWrap(True)
        l2.addWidget(self.t_result)
        l2.addStretch(1)
        two.addWidget(c2, 1)
        lay.addLayout(two)

        c3, l3 = card("Motores e dependências")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Componente", "Para que serve", "Situação", "Versão / caminho"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QTreeWidget.NoSelection)
        self.tree.setFocusPolicy(Qt.NoFocus)
        h = self.tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tree.setMinimumHeight(250)
        l3.addWidget(self.tree)
        self.manual = QLabel()
        self.manual.setWordWrap(True)
        self.manual.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.manual.setObjectName("Muted")
        l3.addWidget(self.manual)
        # ações logo abaixo da lista de dependências, alinhadas à direita
        self.b_fix = btn("⇩  INSTALAR O QUE FALTA", "green", self.install_missing)
        l3.addLayout(hbox(None, btn("⟳  VERIFICAR DE NOVO", None, lambda: self.refresh(log=True)), self.b_fix))
        lay.addWidget(c3)

        c4, l4 = card("Erros recentes")
        self.err_tree = QTreeWidget()
        self.err_tree.setHeaderLabels(["Hora", "Conexão", "Erro"])
        self.err_tree.setRootIsDecorated(False)
        self.err_tree.setAlternatingRowColors(True)
        self.err_tree.setWordWrap(True)
        eh = self.err_tree.header()
        eh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        eh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        eh.setStretchLastSection(True)
        self.err_tree.setMinimumHeight(150)
        l4.addWidget(self.err_tree)
        self.err_empty = QLabel("Nenhum erro nesta sessão do app.")
        self.err_empty.setObjectName("Muted")
        l4.addWidget(self.err_empty)
        l4.addLayout(hbox(None, btn("⎘  COPIAR RELATÓRIO", None, self.copy_report),
                          btn("Limpar", "cancel", self.clear_errors)))
        lay.addWidget(c4)

        c5, l5 = card("Log dos motores")
        self.console = QPlainTextEdit()
        self.console.setObjectName("Console")
        self.console.setReadOnly(True)
        self.console.setMinimumHeight(200)
        self.console.setMaximumBlockCount(3000)
        l5.addWidget(self.console)
        lay.addWidget(c5)
        self.refresh(log=False)

    # ------------------------------------------------------------ estado
    def problems(self):
        return self.env.problems()

    def refresh(self, log=True):
        e = self.env.refresh()
        d, s = e.distro, e.session
        self.sys.set("Distribuição", f"{d['name']}  ·  família {d['family']}"
                     + (f"  ·  {d['pm']}" if d['pm'] else ""))
        plat = QGuiApplication.platformName()
        self.sys.set("Sessão gráfica", f"{s['kind']}" + (f" · {s['desktop']}" if s["desktop"] else ""))
        via = {"xcb": "X11" + (" (XWayland)" if s["wayland"] else ""), "wayland": "Wayland nativo",
               "offscreen": "sem tela (teste)"}.get(plat, plat)
        self.sys.set("Janela do app", via)
        can = plat == "xcb"
        self.sys.set("Sessões nas abas", "RDP e SSH embutidos nas abas" if can and self.settings["embed_sessions"] else
                     ("desativado nas Configurações" if can else
                      "não (RDP/SSH abrem em janela separada; ative \"Usar XWayland\" nas Configurações)"),
                     theme.GREEN if can and self.settings["embed_sessions"] else theme.WARN)
        self.sys.set("Motor VNC", "embutido no app (sem dependências)", theme.GREEN)

        self.tree.clear()
        fam = d["family"]
        for key, name, purpose, level, pkgs in deps.COMPONENTS:
            have = e.present(key)
            it = QTreeWidgetItem([name, purpose, "", ""])
            if key == "freerdp" and have:
                ver = f"{have['version']}  ·  {have['path']}"
                if not have["x11"]:
                    ver += "  (sem xfreerdp: abre em janela separada)"
            elif key == "ssh" and have:
                ver = f"{have['version']}  ·  {have['path']}"
            else:
                ver = have if isinstance(have, str) else ""
            if have:
                it.setText(2, "✓  instalado")
                it.setForeground(2, _brush(theme.GREEN))
            else:
                it.setText(2, "✕  falta" if level == "req" else "!  opcional, falta")
                it.setForeground(2, _brush(theme.ERROR if level == "req" else theme.WARN))
                pk = pkgs.get(fam)
                ver = f"pacote: {pk}" if pk else "instale pelo gerenciador da sua distro"
            it.setText(3, ver)
            it.setForeground(3, _brush(theme.MUTED))
            self.tree.addTopLevelItem(it)
        # terminal externo (informativo)
        it = QTreeWidgetItem(["Terminal", "SSH em janela separada (sem X11)",
                              "✓  " + e.term_name if e.term_name else "—", " ".join(e.term_argv or [])])
        it.setForeground(2, _brush(theme.GREEN if e.term_name else theme.MUTED))
        it.setForeground(3, _brush(theme.MUTED))
        self.tree.addTopLevelItem(it)
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setSizeHint(0, self.tree.topLevelItem(i).sizeHint(0).expandedTo(
                __import__("PySide6.QtCore", fromlist=["QSize"]).QSize(0, 32)))

        missing = e.missing()
        pk = e.packages_for(missing)
        man = deps.manual_command(fam, pk)
        self.manual.setText(f"Comando manual equivalente:  {man}" if man else
                            ("" if not missing else "Distribuição não reconhecida: instale os pacotes "
                             "FreeRDP, OpenSSH, xterm e libsecret pelo gerenciador da sua distro."))
        self.manual.setVisible(bool(self.manual.text()))
        self.b_fix.setVisible(bool(pk) and bool(e.pkexec))
        pr = self.problems()
        clear_dot = self.sum_dot_l
        while clear_dot.count():
            w = clear_dot.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        if pr:
            clear_dot.addWidget(status_dot("warn"))
            self.sum_title.setText("Falta algo para usar todos os protocolos")
            self.sum_text.setText("Falta: " + ", ".join(pr) + ". O VNC funciona mesmo assim; RDP e SSH "
                                  "precisam dos motores. Clique em instalar e digite a sua senha.")
        elif e.missing("opt"):
            clear_dot.addWidget(status_dot("ok"))
            self.sum_title.setText("Tudo pronto para conectar")
            self.sum_text.setText("RDP, VNC e SSH funcionam. Opcionais que faltam: "
                                  + ", ".join(c[1] for c in e.missing("opt")) + ".")
        else:
            clear_dot.addWidget(status_dot("ok"))
            self.sum_title.setText("Tudo pronto para conectar")
            self.sum_text.setText("Motores RDP (FreeRDP), VNC (embutido) e SSH (OpenSSH) encontrados.")
        if log:
            self.log("info", f"Verificação: {d['name']}, sessão {s['kind']}, janela via {via}. "
                             + ("Falta: " + ", ".join(c[1] for c in missing) if missing else "nada faltando."))
        self.changed.emit()

    # ------------------------------------------------------------ instalação
    def install_missing(self):
        self.install([c[0] for c in self.env.missing()])

    def install(self, keys):
        comps = [c for c in deps.COMPONENTS if c[0] in keys]
        pk = self.env.packages_for(comps)
        cmd = deps.install_command(self.env.distro["family"], pk)
        if not cmd:
            message(self.window(), "Instalar", "Não reconheci a sua distribuição. Instale manualmente: "
                    + ", ".join(c[1] for c in comps) + ".", "warn")
            return
        if not self.env.pkexec:
            message(self.window(), "Instalar", "O pkexec não está disponível para pedir a senha. Rode no terminal:",
                    "warn", deps.manual_command(self.env.distro["family"], pk))
            return
        if self.proc:
            return
        self.log("info", f"Instalando {', '.join(pk)} com {self.env.distro['pm']} (vai pedir a sua senha)…")
        from ..core import paths
        from PySide6.QtCore import QProcessEnvironment
        p = QProcess(self)
        env = QProcessEnvironment()
        for k, v in paths.clean_env().items():
            env.insert(k, v)
        p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(lambda: self._inst_out(p))
        p.finished.connect(lambda code, _st: self._inst_done(code, pk))
        self.proc = p
        self.b_fix.setEnabled(False)
        p.start(cmd[0], cmd[1:])

    def _inst_out(self, p):
        for ln in bytes(p.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
            if ln.strip():
                self.console.appendPlainText("    " + ln)

    def _inst_done(self, code, pk):
        self.proc = None
        self.b_fix.setEnabled(True)
        if code == 0:
            self.log("ok", "Instalação concluída: " + ", ".join(pk))
        elif code in (126, 127):
            self.log("warn", "Instalação cancelada (a senha não foi confirmada).")
        else:
            self.log("error", f"A instalação falhou (código {code}). Veja o log acima.")
        self.refresh(log=True)

    # ------------------------------------------------------------ teste de porta
    def probe(self):
        h = self.t_host.text().strip()
        if not h:
            self.t_host.setFocus()
            return
        self.b_probe.setEnabled(False)
        self.t_result.setText("Testando…")
        self.t_result.setStyleSheet(f"color:{theme.MUTED};")
        pr = _Probe(h, self.t_port.value())
        pr.sig.done.connect(self._probe_done)
        self._probe = pr
        QThreadPool.globalInstance().start(pr)

    def _probe_done(self, level, text):
        self.b_probe.setEnabled(True)
        self.t_result.setText(("✓  " if level == "ok" else "✕  ") + text)
        self.t_result.setStyleSheet(f"color:{LEVEL_COLOR[level]};")
        self.log(level, "Teste de porta: " + text)

    # ------------------------------------------------------------ erros e log
    def log(self, level, text):
        stamp = time.strftime("%H:%M:%S")
        tag = {"ok": "OK  ", "info": "INFO", "warn": "AVISO", "error": "ERRO"}.get(level, level)
        first, *rest = text.splitlines() or [""]
        self.console.appendPlainText(f"[{stamp}] {tag:5} {first}")
        for ln in rest:
            self.console.appendPlainText("               " + ln)

    def add_error(self, conn, msg):
        stamp = time.strftime("%H:%M:%S")
        self.errors.insert(0, (stamp, conn, msg))
        it = QTreeWidgetItem([stamp, conn, msg])
        it.setForeground(2, _brush(theme.ERROR))
        it.setToolTip(2, msg)
        self.err_tree.insertTopLevelItem(0, it)
        self.err_empty.hide()
        self.changed.emit()

    def clear_errors(self):
        self.errors.clear()
        self.err_tree.clear()
        self.err_empty.show()
        self.changed.emit()

    def copy_report(self):
        from ..app import VERSION
        e = self.env
        lines = [f"RemoteScope {VERSION}", f"Distro: {e.distro['name']} ({e.distro['family']})",
                 f"Sessão: {e.session['kind']} {e.session['desktop']} · janela {QGuiApplication.platformName()}",
                 f"FreeRDP: {e.freerdp['version'] + ' ' + e.freerdp['bin'] if e.freerdp else 'falta'}",
                 f"OpenSSH: {e.ssh['version'] if e.ssh else 'falta'}",
                 f"xterm: {'sim' if e.xterm else 'não'} · secret-tool: {'sim' if e.secret else 'não'}", "",
                 "Erros:"] + [f"  {t} {c}: {m}" for t, c, m in self.errors] + ["", "Log:",
                                                                             self.console.toPlainText()[-6000:]]
        QGuiApplication.clipboard().setText("\n".join(lines))
        self.log("ok", "Relatório copiado para a área de transferência.")


def _brush(c):
    from PySide6.QtGui import QBrush, QColor
    return QBrush(QColor(c))
