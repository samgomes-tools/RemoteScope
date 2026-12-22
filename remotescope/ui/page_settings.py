"""Configurações no estilo das Configurações do Sistema do KDE: categorias à esquerda, formulário à direita
e a barra Padrões / Descartar / Aplicar embaixo (Aplicar só acende quando algo mudou)."""
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout,
                               QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QScrollArea, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import theme
from .kit import btn

from ..core import deps, secrets
from ..core.profiles import PROTOCOLS
from ..core.settings import DEFAULTS

# (chave, título, ícone do tema, descrição curta)
CATEGORIES = [
    ("general", "Geral", "preferences-system-windows", "Início, exibição e conexão rápida"),
    ("sessions", "Sessões", "video-display", "Abas, teclado, escala e reconexão"),
    ("status", "Status e rede", "network-wired", "Verificação em segundo plano, miniaturas e busca na rede local"),
    ("security", "Senhas e segurança", "security-high", "Chaveiro e certificados"),
    ("files", "Capturas e terminal", "utilities-terminal", "Pastas e programas externos"),
    ("data", "Importar e exportar", "document-import", "Remmina, arquivos .rdp e backup das conexões"),
    ("about", "Sobre", "help-about", "Versão, motores e sistema"),
]


class SettingsPage(QWidget):
    saved = Signal()

    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self._loading = False
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)

        # categorias
        self.cats = QListWidget()
        self.cats.setObjectName("SettingsCats")
        self.cats.setFixedWidth(230)
        self.cats.setIconSize(QSize(22, 22))
        self.cats.setFocusPolicy(Qt.NoFocus)
        self.cats.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(self.cats)

        from .motion import FadeStack, SlidingHighlight
        self.pages = FadeStack()
        body.addWidget(self.pages, 1)
        self._glide = SlidingHighlight(self.cats)
        self.forms = {}
        for key, title, ico, sub in CATEGORIES:
            it = QListWidgetItem(QIcon.fromTheme(ico), title)
            it.setToolTip(sub)
            it.setSizeHint(QSize(0, 36))
            self.cats.addItem(it)
            self.pages.addWidget(self._page(key, title, sub))
        self.cats.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.cats.currentRowChanged.connect(lambda i: CATEGORIES[i][0] == "security" and self.load_creds())
        self.cats.setCurrentRow(0)

        # barra de botões
        bar = QWidget()
        bar.setObjectName("SettingsBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 8, 12, 8)
        self.b_defaults = btn("Padrões", None, self.defaults)
        self.b_defaults.setIcon(QIcon.fromTheme("edit-undo"))
        self.b_defaults.setToolTip("Voltar todas as opções ao padrão (só vale depois de Aplicar)")
        bl.addWidget(self.b_defaults)
        self.dirty_lbl = QLabel("")
        self.dirty_lbl.setObjectName("Muted")
        bl.addWidget(self.dirty_lbl)
        bl.addStretch(1)
        self.b_discard = btn("Descartar", None, self.load)
        self.b_discard.setIcon(QIcon.fromTheme("dialog-cancel"))
        self.b_apply = btn("Aplicar", "primary", self.save)
        self.b_apply.setIcon(QIcon.fromTheme("dialog-ok-apply"))
        bl.addWidget(self.b_discard)
        bl.addWidget(self.b_apply)
        root.addWidget(bar)
        self.bar = bar
        # Importar e exportar / Sobre não têm o que aplicar
        self.pages.currentChanged.connect(self._sync_bar)

        self._build_fields()
        self.load()

    # ------------------------------------------------------------------ montagem
    def _page(self, key, title, sub):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("SettingsPage")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(28, 18, 28, 18)
        lay.setSpacing(4)
        t = QLabel(title)
        t.setObjectName("ListTitle")
        lay.addWidget(t)
        d = QLabel(sub)
        d.setObjectName("Muted")
        lay.addWidget(d)
        lay.addSpacing(14)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)  # rótulos à direita, como no KDE
        form.setFormAlignment(Qt.AlignHCenter | Qt.AlignTop)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldsStayAtSizeHint)
        lay.addLayout(form)
        lay.addStretch(1)
        sa.setWidget(inner)
        self.forms[key] = form
        return sa

    def _sep(self, key):
        line = QFrame()
        line.setFrameShape(QFrame.NoFrame)
        line.setObjectName("FormSep")
        line.setFixedWidth(460)
        line.setFixedHeight(1)
        self.forms[key].addRow(line)

    def _note(self, key, text):
        lb = QLabel(text)
        lb.setObjectName("Muted")
        lb.setWordWrap(True)
        lb.setFixedWidth(460)
        self.forms[key].addRow("", lb)
        return lb

    def _checks(self, key, label, *boxes):
        first = True
        for b in boxes:
            self.forms[key].addRow(label if first else "", b)
            first = False

    def _combo(self, items):
        c = QComboBox()
        for text, data in items:
            c.addItem(text, data)
        c.setMinimumWidth(300)
        return c

    def _build_fields(self):
        # Geral
        self.start = self._combo([("Conexões", "connections"), ("Diagnóstico", "diag"),
                                  ("Configurações", "settings")])
        self.forms["general"].addRow("Ao abrir, mostrar:", self.start)
        self.view = self._combo([("Lista detalhada", "details"), ("Cartões", "icons")])
        self.forms["general"].addRow("Exibir conexões como:", self.view)
        self.places = QCheckBox("Painel de lugares (esquerda)")
        self.info = QCheckBox("Painel de informações (direita)")
        self._checks("general", "Mostrar:", self.places, self.info)
        kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        self.anim = QCheckBox("Animações da interface" + (" (seguem a velocidade escolhida no Plasma)" if kde else ""))
        self._checks("general", "Efeitos:", self.anim)
        self._sep("general")
        self.proto = self._combo([(p, p) for p in PROTOCOLS])
        self.proto.setMinimumWidth(140)
        self.forms["general"].addRow("Protocolo padrão:", self.proto)
        self.scale = QCheckBox("Começar com a imagem escalada para caber na aba")
        self._checks("general", "Conexão rápida:", self.scale)
        self._sep("general")
        self.upd = QCheckBox("Verificar ao abrir se há versão nova no GitHub (uma vez por dia)")
        self._checks("general", "Atualizações:", self.upd)
        b_upd = btn("Verificar agora", None, lambda: self.window().check_updates(manual=True))
        b_upd.setIcon(QIcon.fromTheme("view-refresh"))
        b_upd.setToolTip("Consulta agora a última versão publicada no GitHub")
        row = QHBoxLayout()
        row.addWidget(b_upd)
        row.addStretch(1)
        self.forms["general"].addRow("", row)

        # Sessões
        self.embed = QCheckBox("Abrir RDP e SSH dentro das abas (como o KRDC)")
        self.xw = QCheckBox("No Wayland, usar XWayland (necessário para embutir; vale ao reabrir)")
        self._checks("sessions", "Abas:", self.embed, self.xw)
        self.confirm = QCheckBox("Confirmar antes de fechar uma aba conectada")
        self._checks("sessions", "", self.confirm)
        self._sep("sessions")
        self.grab = QCheckBox("Capturar o teclado ao conectar (Alt+Tab e atalhos vão para o remoto)")
        self._checks("sessions", "Teclado:", self.grab)
        self.autorc = QCheckBox("Reconectar sozinho se a conexão cair (até 40 tentativas)")
        self._checks("sessions", "Queda de conexão:", self.autorc)

        # Status
        self.mon = QCheckBox("Verificar em segundo plano se cada conexão está online")
        self._checks("status", "Status:", self.mon)
        self.interval = self._combo([(f"A cada {sec} s" if sec < 60 else f"A cada {sec // 60} min", sec)
                                     for sec in (10, 20, 30, 60, 120, 300)])
        self.interval.setMinimumWidth(160)
        self.forms["status"].addRow("Frequência:", self.interval)
        self.mon.toggled.connect(self.interval.setEnabled)
        self._sep("status")
        self.thumbs = QCheckBox("Guardar uma miniatura da última imagem de cada sessão")
        self._checks("status", "Miniaturas:", self.thumbs)
        self.disc = QCheckBox("Procurar computadores com SSH, RDP ou VNC na rede local (aba \u201cNa rede\u201d)")
        self.disc.setToolTip("Testa as portas 22, 3389, 5900 e 5901 dos computadores da rede deste computador "
                             "ao abrir o app e quando você pede. Desligado, a aba \u201cNa rede\u201d some.")
        self._checks("status", "Descoberta:", self.disc)

        # Segurança
        self.remember = QCheckBox("Guardar senhas no chaveiro do sistema (KWallet / GNOME Keyring)")
        self._checks("security", "Senhas:", self.remember)
        self.sec_hint = self._note("security", "")
        self._sep("security")
        self._build_creds()
        self._sep("security")
        self.cert = QCheckBox("Conexões rápidas RDP ignoram o certificado do servidor")
        self._checks("security", "Certificados:", self.cert)
        self._note("security", "Use só em rede de confiança: sem verificar o certificado, não dá para saber "
                               "se o computador do outro lado é mesmo o que você pensa.")

        # Arquivos e terminal
        self.shots = QLineEdit()
        self.shots.setMinimumWidth(300)
        b = btn("Escolher…", None, self._pick)
        b.setIcon(QIcon.fromTheme("folder"))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.shots, 1)
        row.addWidget(b)
        self.forms["files"].addRow("Pasta das capturas:", row)
        self.term = self._combo([("Automático", "auto")] +
                                [(name, name) for name, argv in deps.TERMINALS if deps.which(argv[0])])
        self.term.setMinimumWidth(200)
        self.forms["files"].addRow("Terminal do SSH:", self.term)
        self._note("files", "Usado quando o SSH abre fora das abas.")

        # Importar e exportar (antes no menu ☰)
        def action(text, ico, slot, tip):
            b = btn(text, None, slot)
            b.setIcon(QIcon.fromTheme(ico))
            b.setToolTip(tip)
            b.setMinimumWidth(300)
            b.setStyleSheet("text-align: left; padding-left: 10px;")
            return b
        win = lambda: self.window()  # noqa: E731
        f = self.forms["data"]
        f.addRow("Remmina:", action("Importar os perfis deste computador…", "document-import",
                                    lambda: win().import_remmina(), "Lê ~/.local/share/remmina"))
        f.addRow("Arquivos:", action("Importar arquivos .remmina ou .rdp…", "document-open",
                                     lambda: win().import_files(), "Escolha um ou mais arquivos"))
        f.addRow("Arquivos .rdp:", action("Abrir .rdp e rdp:// com o RemoteScope", "document-open-remote",
                                          self._associate, "Duplo clique num arquivo .rdp abre a conexão aqui"))
        self._sep("data")
        f.addRow("Backup:", action("Exportar todas as conexões…", "document-save",
                                   lambda: win().export_backup(), "Arquivo .rsbackup protegido por senha"))
        f.addRow("", action("Importar um backup…", "document-open",
                            lambda: win().import_backup(), "Junta as conexões de um arquivo .rsbackup"))
        self._note("data", "O backup leva as conexões, grupos e favoritos, criptografado com a senha que você "
                           "escolher. As senhas do chaveiro só vão junto se você marcar ao exportar.")

        # Sobre (antes no menu ☰)
        from ..app import APP_NAME, AUTHOR, VERSION
        from .widgets import logo_pixmap
        head = QHBoxLayout()
        head.setSpacing(14)
        lg = QLabel()
        lg.setPixmap(logo_pixmap(72))
        head.addWidget(lg, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        n = QLabel(f"{APP_NAME} {VERSION}")
        n.setStyleSheet("font-size: 16pt;")
        col.addWidget(n)
        d = QLabel("Acesso remoto para Linux: RDP, VNC e SSH em abas.")
        d.setObjectName("Muted")
        col.addWidget(d)
        dev = QLabel(f"Desenvolvido por {AUTHOR}")
        dev.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 600;")
        col.addSpacing(6)
        col.addWidget(dev)
        thanks = QLabel("Agradecimento especial:<br><b>Gustavo Freitas</b><br><b>Alexdenis Honorio</b>")
        thanks.setTextFormat(Qt.RichText)
        col.addSpacing(4)
        col.addWidget(thanks)
        head.addLayout(col, 1)
        holder = QWidget()
        holder.setFixedWidth(520)
        holder.setLayout(head)
        self.forms["about"].addRow(holder)
        self._sep("about")
        self.about_kv = QLabel()
        self.about_kv.setTextFormat(Qt.RichText)
        self.about_kv.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.forms["about"].addRow(self.about_kv)
        row = QHBoxLayout()
        row.addWidget(action("Verificar os motores de novo", "view-refresh", self._recheck, "Atalho: F5"))
        row.addStretch(1)
        self.forms["about"].addRow("", row)
        row = QHBoxLayout()
        row.addWidget(action("Verificar atualizações agora", "system-software-update",
                             lambda: win().check_updates(manual=True), "Consulta a última versão publicada no GitHub"))
        row.addStretch(1)
        self.forms["about"].addRow("", row)

        # qualquer mudança acende o Aplicar
        for w in self.findChildren(QCheckBox):
            w.toggled.connect(self._changed)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(self._changed)
        self.shots.textChanged.connect(self._changed)

    # ------------------------------------------------------------------ usuários e senhas salvos
    def _build_creds(self):
        """Lista do que o app guardou de cada conexão (usuário na conexão, senhas no chaveiro), para apagar."""
        box = QWidget()
        box.setFixedWidth(560)
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        t = self.creds = QTreeWidget()
        t.setObjectName("CredList")
        t.setHeaderLabels(["Conexão", "Usuário", "Senha guardada"])
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setMinimumHeight(190)
        t.setMaximumHeight(260)
        h = t.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        t.itemSelectionChanged.connect(self._creds_sel)
        v.addWidget(t)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.b_forget_pw = btn("Excluir a senha", None, lambda: self._forget_creds(user=False))
        self.b_forget_pw.setIcon(QIcon.fromTheme("edit-clear-history"))
        self.b_forget_pw.setToolTip("Apaga a senha do chaveiro; o usuário continua na conexão")
        self.b_forget_all = btn("Excluir usuário e senha", None, lambda: self._forget_creds(user=True))
        self.b_forget_all.setIcon(QIcon.fromTheme("edit-delete"))
        self.b_forget_all.setToolTip("Apaga a senha do chaveiro e tira o usuário da conexão")
        row.addWidget(self.b_forget_pw)
        row.addWidget(self.b_forget_all)
        row.addStretch(1)
        b_every = btn("Excluir todas as senhas…", None, self._forget_every)
        b_every.setIcon(QIcon.fromTheme("edit-clear-all"))
        b_every.setToolTip("Apaga do chaveiro todas as senhas guardadas pelo RemoteScope")
        row.addWidget(b_every)
        v.addLayout(row)
        self.creds_hint = QLabel("")
        self.creds_hint.setObjectName("Muted")
        self.creds_hint.setWordWrap(True)
        v.addWidget(self.creds_hint)
        self.forms["security"].addRow("Usuários e senhas\nsalvos:", box)
        self._creds_sel()

    def _conn_page(self):
        w = self.window()
        return getattr(w, "p_conn", None)

    def load_creds(self):
        """Preenche a lista. O chaveiro é lido numa thread (o KWallet pode pedir para destravar)."""
        pc = self._conn_page()
        if pc is None:
            return
        self._fill_creds(pc, None, loading=secrets.available())
        if not secrets.available():
            return
        import threading
        from .sshflow import invoker
        inv = invoker()
        self._creds_gen = gen = getattr(self, "_creds_gen", 0) + 1

        def work():
            found = secrets.saved_ids()
            inv.call(lambda: gen == self._creds_gen and self._fill_creds(pc, found))
        threading.Thread(target=work, name="chaveiro-lista", daemon=True).start()

    def _fill_creds(self, pc, found, loading=False):
        t = self.creds
        keep = {it.data(0, Qt.UserRole) for it in t.selectedItems()}
        t.clear()
        failed = found is None and not loading and secrets.available()
        found = dict(found or {})
        for c in pc.store.items:
            kinds = found.pop(c.id, set())
            if c.id in pc._pw_cache:
                kinds = kinds | {""}
            if not c.username and not kinds:
                continue
            pw = ", ".join(secrets.KINDS[k] for k in secrets.SUFFIXES if k in kinds) or "—"
            if loading and not kinds:
                pw = "…"
            it = QTreeWidgetItem([c.title(), c.username or "—", pw])
            it.setIcon(0, QIcon.fromTheme("network-server"))
            it.setToolTip(0, f"{c.protocol} {c.address()}")
            it.setData(0, Qt.UserRole, c.id)
            t.addTopLevelItem(it)
        for cid, kinds in found.items():  # senhas de conexões que já não existem
            it = QTreeWidgetItem(["(conexão excluída)", "—",
                                  ", ".join(secrets.KINDS[k] for k in secrets.SUFFIXES if k in kinds)])
            it.setIcon(0, QIcon.fromTheme("edit-delete"))
            it.setToolTip(0, "A conexão foi apagada, mas a senha ficou no chaveiro")
            it.setData(0, Qt.UserRole, cid)
            t.addTopLevelItem(it)
        for i in range(t.topLevelItemCount()):
            if t.topLevelItem(i).data(0, Qt.UserRole) in keep:
                t.topLevelItem(i).setSelected(True)
        if loading:
            msg = "Lendo o chaveiro do sistema…"
        elif not secrets.available():
            msg = "O secret-tool não está instalado: nenhuma senha fica guardada, só os usuários das conexões."
        elif failed:
            msg = ("Não foi possível ler o chaveiro (ele pode estar trancado). A lista mostra só os usuários e as "
                   "senhas usadas desde que o app abriu; excluir apaga do chaveiro do mesmo jeito.")
        elif t.topLevelItemCount() == 0:
            msg = "Nenhum usuário ou senha salvo."
        else:
            msg = ("Selecione uma ou mais linhas. Vale na hora (não precisa de Aplicar); na próxima conexão o "
                   "que foi apagado é pedido de novo.")
        self.creds_hint.setText(msg)
        self._creds_sel()

    def _creds_sel(self):
        items = self.creds.selectedItems()
        self.b_forget_pw.setEnabled(bool(items))
        self.b_forget_all.setEnabled(bool(items))

    def _forget_creds(self, user):
        from .kit import ask
        pc = self._conn_page()
        ids = [it.data(0, Qt.UserRole) for it in self.creds.selectedItems()]
        if not pc or not ids:
            return
        names = [it.text(0) for it in self.creds.selectedItems()]
        what = "o usuário e a senha" if user else "a senha"
        alvo = f"de \"{names[0]}\"" if len(ids) == 1 else f"de {len(ids)} conexões"
        if not ask(self.window(), "Excluir usuário e senha" if user else "Excluir senha",
                   f"Excluir {what} {alvo}?",
                   details="Na próxima conexão o app pede de novo.", yes="Excluir", yes_kind="danger", kind="warn"):
            return
        for cid in ids:
            c = pc.store.get(cid)
            if c is not None:
                pc.forget_credentials(c, user=user)
            else:
                secrets.clear_all(cid)
        self.load_creds()

    def _forget_every(self):
        from .kit import ask
        pc = self._conn_page()
        if not pc:
            return
        if not ask(self.window(), "Excluir todas as senhas",
                   "Excluir todas as senhas que o RemoteScope guardou no chaveiro?",
                   details="Os usuários das conexões continuam. Na próxima conexão cada senha é pedida de novo.",
                   yes="Excluir todas", yes_kind="danger", kind="error",
                   confirm="Sim, apagar todas as senhas"):
            return
        ids = set((secrets.saved_ids() or {}).keys()) | {c.id for c in pc.store.items}
        for cid in ids:
            secrets.clear_all(cid)
            c = pc.store.get(cid)
            if c is not None:
                c._has_pw = False
        pc._pw_cache.clear()
        pc.log.emit("info", "Todas as senhas guardadas foram excluídas do chaveiro")
        pc.selection_changed()
        self.load_creds()

    # ------------------------------------------------------------------ dados
    def _pick(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta das capturas", self.shots.text() or os.path.expanduser("~"))
        if d:
            self.shots.setText(d)

    @staticmethod
    def _set(combo, value):
        combo.setCurrentIndex(max(0, combo.findData(value)))

    def _associate(self):
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from ..core import desktop
        from .kit import message
        from .widgets import logo_pixmap
        buf = QBuffer(ba := QByteArray())
        buf.open(QIODevice.WriteOnly)
        logo_pixmap(256).save(buf, "PNG")
        try:
            desktop.associate(bytes(ba))
        except OSError as e:
            message(self.window(), "Arquivos .rdp", "Não foi possível registrar o RemoteScope.", "error", str(e))
            return
        message(self.window(), "Arquivos .rdp",
                "Pronto: arquivos .rdp e .remmina e links rdp:// agora abrem no RemoteScope.", "ok",
                "Antes de conectar, o app mostra o servidor e o que o arquivo compartilha, para você confirmar."
                "\n\nSe você mover o AppImage de pasta, clique de novo neste botão.")

    def _fill(self, s, shots_dir):
        self._loading = True
        self._set(self.start, s["start_tab"])
        self._set(self.view, s["view_mode"])
        self.places.setChecked(s["places_panel"])
        self.info.setChecked(s["info_panel"])
        self.anim.setChecked(s["animations"])
        self.embed.setChecked(s["embed_sessions"])
        self.mon.setChecked(s["monitor_enabled"])
        self.interval.setEnabled(s["monitor_enabled"])
        self._set(self.interval, s["monitor_interval"])
        self.thumbs.setChecked(s["thumbnails"])
        self.disc.setChecked(s["discovery"])
        self.xw.setChecked(s["force_xwayland"])
        self.grab.setChecked(s["keyboard_grab_default"])
        self.scale.setChecked(s["scale_default"])
        self.upd.setChecked(s["check_updates"])
        self.confirm.setChecked(s["confirm_disconnect"])
        self.autorc.setChecked(s["auto_reconnect"])
        self._set(self.proto, s["default_protocol"])
        self.cert.setChecked(s["rdp_ignore_cert"])
        self.remember.setChecked(s["remember_passwords"])
        ok = secrets.available()
        self.remember.setEnabled(ok)
        self.sec_hint.setText("As senhas ficam no chaveiro da sua sessão; o RemoteScope não grava senha em arquivo."
                              if ok else "O secret-tool não está instalado: as senhas serão pedidas a cada "
                                         "conexão. Instale pela página Diagnóstico.")
        self.shots.setText(shots_dir)
        self._set(self.term, s["terminal"])
        self._loading = False

    def _sync_bar(self, *_):
        i = self.pages.currentIndex()
        self.bar.setVisible(not (0 <= i < len(CATEGORIES) and CATEGORIES[i][0] in ("data", "about")))

    def _recheck(self):
        self.window().refresh_all()
        self._fill_about()

    def _fill_about(self):
        import html
        import platform
        from PySide6 import __version__ as pyside_ver
        from PySide6.QtCore import qVersion
        from PySide6.QtGui import QGuiApplication
        env = getattr(self.window(), "env", None)
        rows = []
        if env:
            fr, ssh = env.freerdp, env.ssh
            rows += [("Distribuição", env.distro["name"]),
                     ("Sessão", env.session["kind"] + (f" · {env.session['desktop']}" if env.session["desktop"] else "")
                      + f" · {QGuiApplication.platformName()}"),
                     ("Motor RDP", f"FreeRDP {fr['version']}" if fr else "não instalado"),
                     ("Motor VNC", "embutido (RFB 3.8, Tight/ZRLE)"),
                     ("Motor SSH", f"OpenSSH {ssh['version']}" if ssh else "não instalado")]
        rows += [("Tema", f"{'escuro' if theme.DARK else 'claro'}, seguindo o sistema · ícones {theme.ICONS}"),
                 ("Kernel", platform.release()),
                 ("Python / Qt", f"{platform.python_version()} / Qt {qVersion()} (PySide {pyside_ver})"),
                 ("Executando", os.environ.get("APPIMAGE") or os.environ.get("AppImage") or
                  (f"pacote .{os.environ['REMOTESCOPE_PACKAGE']} (/opt/remotescope)"
                   if os.environ.get("REMOTESCOPE_PACKAGE") in ("deb", "rpm") else "código-fonte"))]
        self.about_kv.setText("<table cellspacing='0' cellpadding='3'>" + "".join(
            f"<tr><td align='right' style='color:{theme.MUTED}; padding-right:12px'>{html.escape(k)}</td>"
            f"<td>{html.escape(str(v))}</td></tr>" for k, v in rows) + "</table>")

    def showEvent(self, ev):
        super().showEvent(ev)
        self._sync_bar()
        i = self.cats.currentRow()
        if 0 <= i < len(CATEGORIES) and CATEGORIES[i][0] == "security":
            self.load_creds()
        self._fill_about()

    def load(self):
        self._fill(self.s, self.s.screenshot_dir())
        self._mark(False)

    def defaults(self):
        d = dict(DEFAULTS)
        self._fill(d, "")
        self._mark(self._values() != self._values_of(self.s))

    def _values(self):
        return {
            "start_tab": self.start.currentData(), "view_mode": self.view.currentData(),
            "places_panel": self.places.isChecked(), "info_panel": self.info.isChecked(),
            "animations": self.anim.isChecked(),
            "embed_sessions": self.embed.isChecked(), "monitor_enabled": self.mon.isChecked(),
            "monitor_interval": self.interval.currentData(), "thumbnails": self.thumbs.isChecked(),
            "force_xwayland": self.xw.isChecked(), "keyboard_grab_default": self.grab.isChecked(),
            "scale_default": self.scale.isChecked(), "confirm_disconnect": self.confirm.isChecked(),
            "auto_reconnect": self.autorc.isChecked(), "default_protocol": self.proto.currentData(),
            "rdp_ignore_cert": self.cert.isChecked(), "remember_passwords": self.remember.isChecked(),
            "screenshot_dir": self.shots.text().strip(), "terminal": self.term.currentData(),
            "check_updates": self.upd.isChecked(), "discovery": self.disc.isChecked(),
        }

    def _values_of(self, s):
        v = {k: s[k] for k in self._values()}
        v["screenshot_dir"] = (s.screenshot_dir() if hasattr(s, "screenshot_dir") else s["screenshot_dir"])
        return v

    def _changed(self, *_):
        if not self._loading:
            self._mark(self._values() != self._values_of(self.s))

    def _mark(self, dirty):
        self.b_apply.setEnabled(dirty)
        self.b_discard.setEnabled(dirty)
        self.dirty_lbl.setText("Há mudanças não aplicadas" if dirty else "")

    def save(self):
        s = self.s
        v = self._values()
        if v["screenshot_dir"] == s.screenshot_dir() and not s["screenshot_dir"]:
            v["screenshot_dir"] = ""  # continua seguindo a pasta padrão
        for k, val in v.items():
            s[k] = val
        s.save()
        self._mark(False)
        self.saved.emit()
