"""Diálogos: editar conexão, senha, importar."""
import re
import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from . import icons, theme
from .kit import Dialog, InlineMessage, btn

from ..core import secrets
from ..core.profiles import DEFAULT_PORT, PROTO_DESC, PROTOCOLS, Connection, parse_address
from .widgets import proto_icon, proto_pixmap

RESOLUTIONS = [  # (texto, valor); valor "auto" = acompanha o tamanho da aba. Só as mais usadas.
    ("Ajustar à aba (automática)", "auto"),
    ("── Principais ──", None),
    ("1920 × 1080 (Full HD)", "1920x1080"), ("1600 × 900", "1600x900"), ("1366 × 768", "1366x768"),
    ("1280 × 720 (HD)", "1280x720"), ("2560 × 1440 (QHD)", "2560x1440"), ("1280 × 1024", "1280x1024"),
    ("1024 × 768", "1024x768"),
]
CUSTOM = "custom"


def _screen_resolutions():
    """Resoluções dos monitores deste computador (em pixels reais)."""
    from PySide6.QtGui import QGuiApplication
    out = []
    for i, sc in enumerate(QGuiApplication.screens()):
        g = sc.geometry()
        r = sc.devicePixelRatio() or 1.0
        w, h = int(g.width() * r), int(g.height() * r)
        out.append((f"Monitor {i + 1}: {w} × {h} (tela cheia)", f"{w}x{h}"))
    return out


def _custom_list():
    from ..core.settings import Settings
    return [r for r in Settings()["custom_resolutions"] if re.match(r"^\d+x\d+$", r)]


def remember_custom(res):
    """Guarda uma resolução personalizada (até 6) para aparecer nas listas."""
    from ..core.settings import Settings
    st = Settings()
    known = {v for _, v in RESOLUTIONS}
    if res in known:
        return
    lst = [res] + [r for r in st["custom_resolutions"] if r != res]
    st["custom_resolutions"] = lst[:6]
    st.save()


def resolution_items(current=None):
    """Itens das listas de resolução: automática, monitores, principais, personalizadas e "Personalizada…"."""
    items = RESOLUTIONS[:1]
    mons = _screen_resolutions()
    if mons:
        items += [("── Este computador ──", None)] + mons
    items += RESOLUTIONS[1:]
    customs = _custom_list()
    if current and re.match(r"^\d+x\d+$", current) and current not in customs:
        customs = [current] + customs
    seen = {v for _, v in items if v}
    customs = [r for r in customs if r not in seen]
    if customs:
        items += [("── Personalizadas ──", None)] + [(r.replace("x", " × "), r) for r in customs]
    items += [("── ──", None), ("Personalizada…", CUSTOM)]
    return items



def _keyring_on():
    """Guardar senhas está ligado nas Configurações? (desligado por padrão)"""
    from ..core.settings import Settings
    return bool(Settings()["remember_passwords"])

class CustomResolutionDialog(Dialog):
    """Largura × altura escolhidas pelo usuário."""

    def __init__(self, parent, current=""):
        super().__init__(parent, "Resolução personalizada", "Tamanho da área de trabalho remota, em pixels.", 420)
        m = re.match(r"^(\d+)x(\d+)$", current or "")
        w0, h0 = (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)
        row = QHBoxLayout()
        self.w = QSpinBox()
        self.w.setRange(640, 8192)
        self.w.setSingleStep(2)
        self.w.setValue(w0)
        self.w.setSuffix(" px")
        self.h = QSpinBox()
        self.h.setRange(480, 8192)
        self.h.setValue(h0)
        self.h.setSuffix(" px")
        x = QLabel("×")
        x.setAlignment(Qt.AlignCenter)
        row.addWidget(QLabel("Largura"))
        row.addWidget(self.w, 1)
        row.addWidget(x)
        row.addWidget(QLabel("Altura"))
        row.addWidget(self.h, 1)
        self.body.addLayout(row)
        hint = QLabel("A largura é ajustada para um número par (exigência do RDP).")
        hint.setObjectName("Muted")
        self.body.addWidget(hint)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Usar esta resolução", "green", self.accept)

    def value(self):
        w = self.w.value() - (self.w.value() % 2)
        return f"{w}x{self.h.value()}"


def ask_custom_resolution(parent, current=""):
    d = CustomResolutionDialog(parent, current)
    if d.exec():
        v = d.value()
        remember_custom(v)
        return v
    return None


def QApplication_process():
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()


def _form():
    w = QWidget()
    f = QFormLayout(w)
    f.setContentsMargins(20, 6, 20, 16)
    f.setHorizontalSpacing(16)
    f.setVerticalSpacing(9)
    f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return w, f


def _page(w):
    """Página de aba com rolagem (sem moldura), para as abas compridas caberem em telas menores."""
    from PySide6.QtWidgets import QFrame, QScrollArea
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
    sa.setWidget(w)
    for f in w.findChildren(QFormLayout):
        _center_labels(f)
    return sa


def _center_labels(f):
    """Rótulos centralizados na altura dos campos de 32 px."""
    for i in range(f.rowCount()):
        it = f.itemAt(i, QFormLayout.LabelRole)
        lb = it.widget() if it else None
        if isinstance(lb, QLabel) and lb.text():
            lb.setMinimumHeight(32)
            lb.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)


def _section(f, text, first=False):
    """Título de grupo dentro do formulário: texto em destaque com uma linha fina embaixo."""
    lb = QLabel(text)
    lb.setStyleSheet(f"color:{theme.TITLE}; font-weight:600; font-size:11pt; padding-top:{4 if first else 16}px; "
                     f"padding-bottom:5px; border:none; border-bottom:1px solid {theme.BORDER};")
    f.addRow(lb)
    return lb


def _field(edit, ico, h=32):
    """Campo de texto com ícone à esquerda e altura padrão."""
    edit.setMinimumHeight(h)
    if ico:
        edit.addAction(icons.icon(ico, theme.MUTED, 16), QLineEdit.LeadingPosition)
    return edit


def _combo(items, current):
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(18)
    c.setMinimumHeight(32)
    for text, val in items:
        c.addItem(text, val)
    i = c.findData(current)
    c.setCurrentIndex(max(0, i))
    return c


def _hint(text, kind="info"):
    """Dica no estilo de mensagem do KDE (info, warn, error)."""
    return InlineMessage(text, kind)


def _theme_icon(name, fallback):
    from PySide6.QtGui import QIcon
    ic = QIcon.fromTheme(name)
    return ic if not ic.isNull() else icons.icon(fallback, None, 48)


class ConnectionDialog(Dialog):
    """Criar ou editar uma conexão."""

    def _fill_res(self, current):
        from PySide6.QtGui import QStandardItemModel
        self.res.blockSignals(True)
        self.res.clear()
        for text, val in resolution_items(current):
            self.res.addItem(text, val)
            if val is None:  # separador de grupo, não selecionável
                m = self.res.model()
                if isinstance(m, QStandardItemModel):
                    m.item(self.res.count() - 1).setEnabled(False)
        i = self.res.findData(current)
        self.res.setCurrentIndex(i if i >= 0 else 0)
        self._res_prev = self.res.currentIndex()
        self.res.blockSignals(False)

    def _res_picked(self, i):
        if self.res.itemData(i) != CUSTOM:
            self._res_prev = i
            return
        cur = self.res.itemData(self._res_prev) or ""
        v = ask_custom_resolution(self, cur if cur != "auto" else "")
        self._fill_res(v or self.res.itemData(self._res_prev) or "auto")

    def __init__(self, parent, conn=None, groups=(), has_password=False, new=False):
        self.new = new or conn is None
        self.conn = Connection.from_dict(conn.to_dict()) if conn else Connection()
        super().__init__(parent, "Nova conexão" if self.new else "Editar conexão", "", width=660)
        c = self.conn
        self.password_changed = False

        # cabeçalho: ícone do protocolo, nome e endereço (acompanham o que é digitado)
        head = QHBoxLayout()
        head.setSpacing(14)
        self.h_icon = QLabel()
        self.h_icon.setFixedSize(48, 48)
        self.h_icon.setAlignment(Qt.AlignCenter)
        head.addWidget(self.h_icon)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.h_title = QLabel()
        self.h_title.setStyleSheet(f"font-size:14pt; font-weight:600; color:{theme.TITLE};")
        col.addWidget(self.h_title)
        self.h_sub = QLabel()
        self.h_sub.setObjectName("Muted")
        col.addWidget(self.h_sub)
        head.addLayout(col, 1)
        self.body.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("Form")
        self.tabs.setIconSize(QSize(16, 16))

        # ---- básico
        w, f = _form()
        self.name = _field(QLineEdit(c.name), "edit")
        self.name.setPlaceholderText("Ex.: Servidor da loja")
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItem("")
        self.group.addItems(list(groups))
        self.group.setCurrentText(c.group)
        self.group.lineEdit().setPlaceholderText("Sem grupo")
        self.group.setMinimumHeight(32)
        self.proto = QComboBox()
        self.proto.setMinimumHeight(32)
        for p in PROTOCOLS:
            self.proto.addItem(proto_icon(p), f"{p}  —  {PROTO_DESC[p]}", p)
        self.proto.setCurrentIndex(PROTOCOLS.index(c.protocol))
        self.host = _field(QLineEdit(c.host), "monitor")
        self.host.setPlaceholderText("IP ou nome (pode colar usuario@host:porta)")
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.port.setSpecialValueText("padrão")
        self.port.setValue(c.port if c.port and c.port != DEFAULT_PORT.get(c.protocol) else 0)
        self.port.setFixedWidth(110)
        self.port.setMinimumHeight(32)
        self.user = _field(QLineEdit(c.username), "user")
        self.user.setPlaceholderText("nome de usuário")
        self.domain = _field(QLineEdit(c.domain), "group")
        self.domain.setPlaceholderText("opcional (ex.: EMPRESA)")
        self.domain.setToolTip("Domínio do Windows (Active Directory). Deixe vazio para conta local.")
        self.pw = _field(QLineEdit(), "lock")
        self.pw.setEchoMode(QLineEdit.Password)
        self._eye = self.pw.addAction(icons.icon("eye", theme.MUTED, 16), QLineEdit.TrailingPosition)
        self._eye.setToolTip("Mostrar a senha")
        self._eye.triggered.connect(self._toggle_pw)
        self.pw.setPlaceholderText("•••••• (salva)" if has_password else "deixe em branco para perguntar ao conectar")
        self.pw.textEdited.connect(lambda _: setattr(self, "password_changed", True))
        self.save_pw = QCheckBox("Guardar a senha no chaveiro do sistema")
        self.save_pw.setChecked(has_password)  # por padrão não guarda; marcado só se a senha já está guardada
        self.save_pw.setEnabled(secrets.available() and _keyring_on())
        if secrets.available() and not _keyring_on():
            self.save_pw.setToolTip("Guardar senhas está desligado. Ative em Configurações → Senhas e segurança.")
        if not secrets.available():
            self.save_pw.setToolTip("Instale o secret-tool pela aba Diagnóstico para guardar senhas.")
        self.fav = QCheckBox("Favorita (aparece no topo)")
        self.fav.setChecked(c.favorite)
        hp = QHBoxLayout()
        hp.setSpacing(8)
        hp.addWidget(self.host, 1)
        hp.addWidget(QLabel("Porta"))
        hp.addWidget(self.port)
        _section(f, "Identificação", first=True)
        f.addRow("Nome", self.name)
        f.addRow("Grupo", self.group)
        f.addRow("", self.fav)
        _section(f, "Endereço")
        f.addRow("Protocolo", self.proto)
        f.addRow("Servidor", hp)
        _section(f, "Login")
        f.addRow("Usuário", self.user)
        self.domain_lbl = QLabel("Domínio")
        f.addRow(self.domain_lbl, self.domain)
        f.addRow("Senha", self.pw)
        f.addRow("", self.save_pw)
        self.tabs.addTab(_page(w), icons.icon("edit", None, 16), "Básico")

        # ---- tela
        w, f = _form()
        self.res = QComboBox()
        self.res.setMinimumHeight(32)
        self.res.setMaxVisibleItems(20)
        self._res_prev = 0
        self._fill_res(c.resolution or "auto")
        self.res.activated.connect(self._res_picked)
        self.depth = _combo([("32 bits (melhor)", 32), ("24 bits", 24), ("16 bits (mais rápido)", 16),
                             ("15 bits", 15), ("8 bits", 8)], c.color_depth)
        self.scale = QCheckBox("Escalar a imagem para caber na aba (sem barras de rolagem)")
        self.scale.setChecked(c.scale)
        _section(f, "Imagem", first=True)
        f.addRow("Resolução", self.res)
        self.depth_lbl = QLabel("Cores")
        f.addRow(self.depth_lbl, self.depth)
        f.addRow("", self.scale)
        f.addRow(_hint("Na resolução automática, o RDP acompanha o tamanho da aba ao redimensionar. "
                       "O VNC sempre usa a resolução do computador remoto."))
        self.tabs.addTab(_page(w), icons.icon("monitor", None, 16), "Tela")

        # ---- RDP
        w, f = _form()
        self.sound = _combo([("Tocar neste computador", "local"), ("Tocar no computador remoto", "remote"),
                             ("Sem som", "off")], c.rdp_sound)
        self.mic = QCheckBox("Enviar o microfone")
        self.mic.setChecked(c.rdp_microphone)
        self.clip = QCheckBox("Compartilhar a área de transferência (copiar e colar)")
        self.clip.setChecked(c.rdp_clipboard)
        self.clip.clicked.connect(self._clip_clicked)
        self.printers = QCheckBox("Usar as impressoras deste computador no Windows remoto")
        self.printers.setChecked(c.rdp_printers)
        from ..core import deps as _dp
        pnames, pdefault = _dp.local_printers()
        self.printer = QComboBox()
        self.printer.setMinimumHeight(32)
        self.printer.addItem("Todas as impressoras deste computador", "")
        self.printer.addItem("Só a impressora padrão" + (f" ({pdefault})" if pdefault else ""), "@default")
        for n in pnames:
            self.printer.addItem(n, n)
        if c.rdp_printer and self.printer.findData(c.rdp_printer) < 0:
            self.printer.addItem(f"{c.rdp_printer} (não encontrada agora)", c.rdp_printer)
        self.printer.setCurrentIndex(max(0, self.printer.findData(c.rdp_printer)))
        self.pdriver = QComboBox()
        self.pdriver.setMinimumHeight(32)
        self.pdriver.setEditable(True)
        for t, v in (("Automático (padrão do FreeRDP)", ""), ("Microsoft PS Class Driver", "Microsoft PS Class Driver"),
                     ("Generic / Text Only (cupom, etiqueta)", "Generic / Text Only"),
                     ("MS Publisher Imagesetter", "MS Publisher Imagesetter")):
            self.pdriver.addItem(t, v)
        i = self.pdriver.findData(c.rdp_printer_driver)
        if i >= 0:
            self.pdriver.setCurrentIndex(i)
        else:
            self.pdriver.setEditText(c.rdp_printer_driver)
        self.pdriver.setToolTip("Driver usado pelo Windows para a impressora redirecionada. "
                                "Se a impressão sair errada, troque aqui.")
        self.printer.setEnabled(self.printers.isChecked())
        self.pdriver.setEnabled(self.printers.isChecked())
        self.printers.toggled.connect(self.printer.setEnabled)
        self.printers.toggled.connect(self.pdriver.setEnabled)
        if not pnames:
            self.printers.setToolTip("Nenhuma impressora encontrada no CUPS deste computador.")
        self.home = QCheckBox("Compartilhar a minha pasta pessoal (no Windows aparece como \"Home\")")
        self.home.setChecked(c.rdp_home)
        self.home.setToolTip(f"Mostra a pasta {os.path.expanduser('~')} deste computador em Este Computador, "
                             "no Windows remoto.")
        self.folder = _field(QLineEdit(c.rdp_share_folder), "folder")
        self.folder.setPlaceholderText("nenhuma")
        bf = btn("Escolher…", None, self._pick_folder)
        hf = QHBoxLayout()
        hf.setSpacing(6)
        hf.addWidget(self.folder, 1)
        hf.addWidget(bf)
        self.removable = QCheckBox("Pendrives e HDs externos (também os conectados com a sessão aberta)")
        self.removable.setChecked(c.rdp_removable)
        self.smartcard = QCheckBox("Leitor de cartão e token (certificado digital A3, e-CPF, e-CNPJ)")
        self.smartcard.setChecked(c.rdp_smartcard)
        self.smartcard.setToolTip("Usa os leitores deste computador no Windows remoto. Precisa do serviço pcscd "
                                  "rodando aqui (pacote pcscd / pcsc-lite).")
        self.usb = QCheckBox("Outros aparelhos USB conectados com a sessão aberta")
        self.usb.setChecked(c.rdp_usb)
        self.usb.setToolTip("Passa o aparelho USB direto para o Windows (o Linux deixa de usá-lo enquanto isso). "
                            "Pode precisar de permissão de acesso aos dispositivos USB neste computador.\n"
                            "Para pendrives, prefira a opção de pendrives e HDs externos.")
        self.multimon = QCheckBox("Tela cheia em todos os monitores (abre numa janela própria)")
        self.multimon.setChecked(c.rdp_multimon)
        self.multimon.setToolTip("O Windows remoto ocupa todos os monitores deste computador. "
                                 "Ctrl+Alt+Enter sai da tela cheia.")
        self.app = _field(QLineEdit(c.rdp_remoteapp), None)
        self.app.setPlaceholderText(r"vazio = área de trabalho inteira; ex.: ||Excel ou C:\Sistema\erp.exe")
        self.app_args = _field(QLineEdit(c.rdp_remoteapp_args), None)
        self.app_args.setPlaceholderText("opcional")
        self.app.textChanged.connect(lambda t: (self.app_args.setEnabled(bool(t.strip())),
                                                self.multimon.setEnabled(not t.strip())))
        self.app_args.setEnabled(bool(c.rdp_remoteapp.strip()))
        self.multimon.setEnabled(not c.rdp_remoteapp.strip())
        self.gw = _field(QLineEdit(c.rdp_gateway), None)
        self.gw.setPlaceholderText("opcional (Gateway de Área de Trabalho Remota)")
        self.perf = _combo([("Automático", "auto"), ("Fluido — rede local, menos imagem rasgada", "smooth"),
                            ("Leve — internet lenta", "light")], c.rdp_perf)
        self.perf.setToolTip("Fluido usa o pipeline gráfico do RDP com H.264 (se o FreeRDP tiver) ou RemoteFX: "
                             "a tela chega em quadros inteiros.\nLeve comprime mais e tira papel de parede, temas e "
                             "animações.\nOs dois exigem cores em 32 bits (aba Tela).")
        self.net = _combo([("Automática", "auto"), ("Rede local (LAN)", "lan"), ("Banda larga", "broadband"),
                           ("Conexão lenta", "modem")], c.rdp_quality)
        from ..core import deps as _deps
        from ..core.rdp import KEYBOARDS, FROM_SYSTEM
        sysk = FROM_SYSTEM.get(_deps.system_keyboard(), "")
        auto_txt = "Igual ao deste computador" + (f" ({KEYBOARDS[sysk][2]})" if sysk else "")
        self.kbd = _combo([(auto_txt, "auto")] + [(v[2], k) for k, v in KEYBOARDS.items()], c.rdp_keyboard)
        self.extra = _field(QLineEdit(c.rdp_extra), "settings")
        self.extra.setPlaceholderText("argumentos extras do FreeRDP, ex.: /kbd:layout:0x416")
        _section(f, "Som", first=True)
        f.addRow("Áudio", self.sound)
        f.addRow("", self.mic)
        _section(f, "Compartilhar com o Windows")
        f.addRow("", self.clip)
        f.addRow("", self.home)
        f.addRow("Pasta", hf)
        f.addRow("", self.printers)
        f.addRow("Impressora", self.printer)
        f.addRow("Driver no Windows", self.pdriver)
        f.addRow("", self.removable)
        f.addRow("", self.smartcard)
        f.addRow("", self.usb)
        _section(f, "Janela")
        f.addRow("", self.multimon)
        f.addRow("Programa (RemoteApp)", self.app)
        f.addRow("Argumentos", self.app_args)
        f.addRow(_hint("Com um programa, só ele abre do Windows, numa janela própria (sem a área de trabalho). "
                           "O Windows precisa permitir RemoteApp para esse programa."))
        _section(f, "Conexão")
        f.addRow("Modo da imagem", self.perf)
        f.addRow("Qualidade de rede", self.net)
        f.addRow("Teclado", self.kbd)
        f.addRow("Gateway", self.gw)
        f.addRow("Avançado", self.extra)
        self.rdp_tab = _page(w)
        self.tabs.addTab(self.rdp_tab, proto_icon("RDP"), "RDP")

        # ---- VNC
        w, f = _form()
        self.vq = _combo([("Melhor (sem perdas)", "best"), ("Boa (JPEG, equilibrada)", "good"),
                          ("Rápida (rede lenta)", "poor")], c.vnc_quality)
        self.vview = QCheckBox("Somente visualizar (não envia mouse nem teclado)")
        self.vview.setChecked(c.vnc_view_only)
        self.vshared = QCheckBox("Sessão compartilhada (não derruba outros clientes conectados)")
        self.vshared.setChecked(c.vnc_shared)
        _section(f, "Imagem e controle", first=True)
        f.addRow("Qualidade", self.vq)
        f.addRow("", self.vview)
        f.addRow("", self.vshared)
        f.addRow(_hint("Porta: 5900 + número do display. Ex.: servidor:1 = porta 5901. "
                       "Autenticações aceitas: sem senha, senha VNC e VeNCrypt (TLS/X509). Criptografia em Segurança."))
        self.vnc_tab = _page(w)
        self.tabs.addTab(self.vnc_tab, proto_icon("VNC"), "VNC")

        # ---- SSH
        w, f = _form()
        self.key = _field(QLineEdit(c.ssh_key), "keys")
        self.key.setPlaceholderText("padrão do ssh (~/.ssh/id_*)")
        bk = btn("Escolher…", None, self._pick_key)
        hk = QHBoxLayout()
        hk.setSpacing(6)
        hk.addWidget(self.key, 1)
        hk.addWidget(bk)
        self.cmd = _field(QLineEdit(c.ssh_command), "play")
        self.cmd.setPlaceholderText("opcional, ex.: htop")
        self.x11fwd = QCheckBox("Encaminhar X11 (-X)")
        self.x11fwd.setChecked(c.ssh_x11)
        self.ssh_open = _combo([("Terminal", "terminal"),
                                ("Arquivos (SFTP, como o WinSCP)", "files")], c.ssh_open)
        _section(f, "Login e terminal", first=True)
        f.addRow("Ao conectar, abrir", self.ssh_open)
        f.addRow("Chave privada", hk)
        f.addRow("Comando ao entrar", self.cmd)
        f.addRow("", self.x11fwd)
        f.addRow(_hint("A senha do SSH é digitada no próprio terminal. Para entrar sem senha, use chave."))
        self.ssh_tab = _page(w)
        self.tabs.addTab(self.ssh_tab, proto_icon("SSH"), "SSH")

        # ---- segurança
        sec_page = QWidget()
        sl = QVBoxLayout(sec_page)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        # RDP
        w, f = _form()
        self.sec = _combo([("Automática (negocia com o servidor)", "auto"), ("NLA (recomendada)", "nla"), ("NLA estendida (EXT)", "ext"), ("TLS", "tls"),
                           ("RDP padrão (antiga, sem TLS)", "rdp")], c.rdp_security)
        self.tls_min = _combo([("Automática", ""), ("TLS 1.3", "1.3"), ("TLS 1.2", "1.2"), ("TLS 1.1", "1.1"),
                               ("TLS 1.0 (Windows 7 / Server 2008)", "1.0")], c.rdp_tls_min)
        self.seclevel = _combo([("Padrão do sistema", -1), ("0 — servidores antigos", 0),
                                ("1", 1), ("2 — mais restrito", 2), ("3", 3), ("4", 4), ("5 — máximo", 5)],
                               c.rdp_tls_seclevel)
        cert_now = "ignore" if c.rdp_ignore_cert else c.rdp_cert
        self.cert = _combo([("Confiar no 1º uso, avisar se mudar", "tofu"),
                            ("Recusar certificados não confiáveis", "deny"),
                            ("Ignorar (aceitar qualquer certificado)", "ignore")], cert_now)
        self.fp = _field(QLineEdit(c.rdp_cert_fingerprint), "lock")
        self.fp.setPlaceholderText("opcional: fixa o certificado (SHA-256)")
        self.krb = QCheckBox("Permitir Kerberos (domínio Active Directory)")
        self.krb.setToolTip("Desligado, o login usa NTLM direto e conecta mais rápido fora de domínio.")
        self.krb.setChecked(c.rdp_kerberos)
        self.radmin = QCheckBox("Restricted Admin (não envia a senha ao servidor)")
        self.radmin.setToolTip("Exige que o modo esteja habilitado no Windows e um usuário administrador.")
        self.radmin.setChecked(c.rdp_restricted_admin)
        _section(f, "Criptografia", first=True)
        f.addRow("Protocolo de segurança", self.sec)
        f.addRow("Versão do TLS", self.tls_min)
        f.addRow("Nível de segurança TLS", self.seclevel)
        _section(f, "Certificado do servidor")
        f.addRow("Certificado", self.cert)
        f.addRow("Impressão digital", self.fp)
        self.cert_warn = _hint("Ignorar o certificado permite que alguém na rede se passe pelo servidor. "
                               "Use só em rede de confiança.", "error")
        f.addRow(self.cert_warn)
        _section(f, "Login")
        f.addRow("", self.krb)
        f.addRow("", self.radmin)
        self.cert.currentIndexChanged.connect(lambda _: self.cert_warn.setVisible(self.cert.currentData() == "ignore"))
        self.cert_warn.setVisible(cert_now == "ignore")
        self.sec_rdp = w
        sl.addWidget(w)
        # VNC
        w, f = _form()
        self.venc = _combo([("Automática — usa TLS (VeNCrypt) se o servidor oferecer", "auto"),
                            ("Exigir criptografia TLS", "require"),
                            ("Sem criptografia (só rede local de confiança)", "none")], c.vnc_encryption)
        self.vtls = _combo([("Automática", ""), ("TLS 1.2 ou mais novo", "1.2"), ("Somente TLS 1.3", "1.3")],
                           c.vnc_tls_min)
        self.vverify = QCheckBox("Verificar o certificado X509 do servidor")
        self.vverify.setChecked(c.vnc_verify_cert)
        self.vca = _field(QLineEdit(c.vnc_ca_file), "lock")
        self.vca.setPlaceholderText("CA do servidor (.pem); vazio = certificados do sistema")
        bca = btn("Escolher…", None, lambda: self._pick_file(self.vca, "Certificado da CA", "Certificados (*.pem *.crt)"))
        hca = QHBoxLayout()
        hca.setSpacing(6)
        hca.addWidget(self.vca, 1)
        hca.addWidget(bca)
        _section(f, "Criptografia", first=True)
        f.addRow("Criptografia", self.venc)
        f.addRow("Versão do TLS", self.vtls)
        _section(f, "Certificado do servidor")
        f.addRow("", self.vverify)
        f.addRow("CA", hca)
        f.addRow(_hint("A senha VNC sem TLS trafega só como desafio, mas a imagem e o teclado vão sem "
                           "criptografia. Para acesso pela internet, use TLS ou um túnel SSH.", "warn"))
        self.sec_vnc = w
        sl.addWidget(w)
        # SSH
        w, f = _form()
        self.hostkey = _combo([("Perguntar ao ver um servidor novo (padrão do ssh)", "ask"),
                               ("Aceitar servidores novos, recusar se a chave mudar", "accept-new"),
                               ("Estrita — só servidores já conhecidos", "yes"),
                               ("Não verificar (inseguro)", "no")], c.ssh_hostkey)
        self.keyonly = QCheckBox("Entrar só com chave (desativa senha)")
        self.keyonly.setChecked(c.ssh_key_only)
        self.agent = QCheckBox("Encaminhar o agente SSH (-A) — só para servidores de confiança")
        self.agent.setChecked(c.ssh_agent_forward)
        self.jump = _field(QLineEdit(c.ssh_jump), None)
        self.jump.setPlaceholderText("opcional: usuario@bastiao:22 (ProxyJump)")
        _section(f, "Servidor", first=True)
        f.addRow("Chave do servidor", self.hostkey)
        f.addRow("Servidor intermediário", self.jump)
        _section(f, "Login")
        f.addRow("", self.keyonly)
        f.addRow("", self.agent)
        self.sec_ssh = w
        sl.addWidget(w)
        sl.addStretch(1)
        self.tabs.addTab(_page(sec_page), icons.icon("lock", None, 16), "Segurança")

        # ---- rede: túnel, Wake-on-LAN e status
        w, f = _form()
        self.tunnel = _field(QLineEdit(c.tunnel), None)
        self.tunnel.setPlaceholderText("opcional: usuario@servidor-ssh:22 (RDP/VNC passam por ele)")
        self.tkey = _field(QLineEdit(c.tunnel_key), "keys")
        self.tkey.setPlaceholderText("chave do túnel (vazio = padrão do ssh / agente)")
        self.btk = btn("Escolher…", None, lambda: self._pick_file(self.tkey, "Chave privada do túnel", "Todos (*)"))
        htk = QHBoxLayout()
        htk.setSpacing(6)
        htk.addWidget(self.tkey, 1)
        htk.addWidget(self.btk)
        self.tun_lbl = QLabel("Servidor SSH")
        self.tkey_lbl = QLabel("Chave do túnel")
        self.tun_sec = _section(f, "Túnel SSH", first=True)
        f.addRow(self.tun_lbl, self.tunnel)
        f.addRow(self.tkey_lbl, htk)
        self.tun_hint = _hint("Com túnel, a porta do RDP/VNC não precisa ficar aberta na internet: só a do SSH.")
        f.addRow(self.tun_hint)
        self.mac = _field(QLineEdit(c.wol_mac), "power")
        self.mac.setPlaceholderText("AA:BB:CC:DD:EE:FF")
        bmac = btn("Descobrir", None, self._find_mac, "Lê o MAC pela rede local (o computador precisa estar ligado)")
        hm = QHBoxLayout()
        hm.setSpacing(6)
        hm.addWidget(self.mac, 1)
        hm.addWidget(bmac)
        self.bcast = _field(QLineEdit(c.wol_broadcast), None)
        self.bcast.setPlaceholderText("255.255.255.255 (padrão)")
        self.wport = QSpinBox()
        self.wport.setRange(1, 65535)
        self.wport.setValue(c.wol_port or 9)
        self.wport.setFixedWidth(110)
        self.wport.setMinimumHeight(32)
        hb = QHBoxLayout()
        hb.setSpacing(8)
        hb.addWidget(self.bcast, 1)
        hb.addWidget(QLabel("Porta"))
        hb.addWidget(self.wport)
        self.wauto = QCheckBox("Ligar automaticamente ao conectar, se estiver offline")
        self.wauto.setChecked(c.wol_auto)
        self.wol_sec = _section(f, "Ligar pela rede (Wake-on-LAN)")
        f.addRow("Endereço MAC", hm)
        self.mac_msg = QLabel()
        self.mac_msg.setObjectName("Muted")
        self.mac_msg.setWordWrap(True)
        self.mac_msg.hide()
        f.addRow("", self.mac_msg)
        f.addRow("Broadcast", hb)
        f.addRow("", self.wauto)
        _section(f, "Status na lista")
        self.mon = QCheckBox("Mostrar se está Online, Instável ou Offline na lista")
        self.mon.setChecked(c.monitor)
        f.addRow("", self.mon)
        self.net_tab = _page(w)
        self.tabs.addTab(self.net_tab, icons.icon("all", None, 16), "Rede")

        # ---- notas
        self.notes = QPlainTextEdit(c.notes)
        self.notes.setPlaceholderText("Anotações livres sobre esta conexão: ramal, quem atende, horários…")
        nw = QWidget()
        nl = QVBoxLayout(nw)
        nl.setContentsMargins(20, 14, 20, 16)
        nl.addWidget(self.notes)
        self.tabs.addTab(nw, icons.icon("list", None, 16), "Notas")

        self.body.addWidget(self.tabs)
        self.err = QLabel()
        self.err.setStyleSheet(f"color:{theme.ERROR};")
        self.err.hide()
        self.body.addWidget(self.err)
        self.add_button("Cancelar", "cancel", self.reject)
        self.b_ok = self.add_button("Criar" if self.new else "Salvar", "green", self._accept)
        self.b_ok.setDefault(True)
        self.proto.currentIndexChanged.connect(self._proto_changed)
        self.host.editingFinished.connect(self._parse_host)
        for e in (self.name, self.host):
            e.textChanged.connect(self._update_head)
        self.port.valueChanged.connect(self._update_head)
        self._proto_changed()
        self.resize(720, 740)

    def _proto_changed(self):
        p = self.proto.currentData()
        for tab, name in ((self.rdp_tab, "RDP"), (self.vnc_tab, "VNC"), (self.ssh_tab, "SSH")):
            self.tabs.setTabVisible(self.tabs.indexOf(tab), p == name)
        self.sec_rdp.setVisible(p == "RDP")
        self.sec_vnc.setVisible(p == "VNC")
        self.sec_ssh.setVisible(p == "SSH")
        for wdg in (self.tunnel, self.tkey, self.btk, self.tun_lbl, self.tkey_lbl, self.tun_hint):
            wdg.setVisible(p != "SSH")
        self.tun_sec.setVisible(p != "SSH")
        self.domain.setVisible(p == "RDP")
        self.domain_lbl.setVisible(p == "RDP")
        self.depth.setVisible(p == "RDP")
        self.depth_lbl.setVisible(p == "RDP")
        self.tabs.setTabVisible(1, p != "SSH")
        self.port.setToolTip(f"Padrão: {DEFAULT_PORT[p]}")
        self._update_head()

    def _update_head(self, *_):
        p = self.proto.currentData()
        self.h_icon.setPixmap(proto_pixmap(p, 44))
        host = self.host.text().strip()
        port = self.port.value()
        addr = (f"{host}:{port}" if port else host) if host else "sem servidor"
        name = self.name.text().strip()
        self.h_title.setText(name or host or ("Nova conexão" if self.new else "Sem nome"))
        self.h_sub.setText(f"{p}  ·  {addr}")

    def _toggle_pw(self):
        show = self.pw.echoMode() == QLineEdit.Password
        self.pw.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self._eye.setToolTip("Esconder a senha" if show else "Mostrar a senha")

    def _parse_host(self):
        t = self.host.text().strip()
        if "@" in t or "://" in t or (t.count(":") == 1 and not t.startswith("[")):
            proto, host, port, user = parse_address(t, self.proto.currentData())
            self.proto.setCurrentIndex(PROTOCOLS.index(proto))
            self.host.setText(host)
            if port:
                self.port.setValue(port)
            if user and not self.user.text():
                self.user.setText(user)

    def _clip_clicked(self, on):
        """Ao ligar a área de transferência: avisa do cuidado ao copiar arquivos do Windows."""
        if not on:
            return
        from .kit import message
        message(self, "Área de transferência compartilhada",
                "Com esta opção, dá para copiar e colar texto e arquivos entre este computador e o Windows remoto.",
                "warn",
                "Ao copiar arquivos do Windows e colar aqui, não feche a janela de origem no Windows (Explorer, "
                "arquivo .zip, e-mail…) nem copie outra coisa até a cópia terminar: os arquivos são lidos do Windows "
                "aos poucos, enquanto são colados, e a cópia pode falhar no meio.\n\n"
                "Para arquivos grandes, prefira as pastas compartilhadas (no Windows, em Este Computador: a sua "
                "pasta pessoal aparece como \"Home\"): quem copia é o próprio Windows.")

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta para compartilhar", self.folder.text() or os.path.expanduser("~"))
        if d:
            self.folder.setText(d)

    def _find_mac(self):
        from ..core import wol
        host = self.host.text().strip()
        if not host:
            self.mac_msg.show()
            self.mac_msg.setText("Informe o servidor primeiro (aba Básico).")
            return
        self.mac_msg.show()
        self.mac_msg.setText("Procurando…")
        QApplication_process()
        m = wol.mac_from_arp(host)
        if m:
            self.mac.setText(m)
            self.mac_msg.setText(f"✓  MAC de {host} encontrado na rede local.")
        else:
            self.mac_msg.setText("Não achei o MAC: o computador precisa estar ligado e na mesma rede local. "
                                 "Dá para ver no Windows com  ipconfig /all  (Endereço Físico).")

    def _pick_file(self, edit, title, filt):
        f, _ = QFileDialog.getOpenFileName(self, title, os.path.dirname(edit.text()) or os.path.expanduser("~"), filt)
        if f:
            edit.setText(f)

    def _pick_key(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chave privada", os.path.expanduser("~/.ssh"))
        if f:
            self.key.setText(f)

    def _accept(self):
        self._parse_host()
        host = self.host.text().strip()
        if not host:
            self.err.setText("Informe o servidor (IP ou nome).")
            self.err.show()
            self.tabs.setCurrentIndex(0)
            self.host.setFocus()
            return
        res = self.res.currentData()
        if res in (None, CUSTOM):
            res = "auto"
        c = self.conn
        if (res or "auto") != c.resolution or host != c.host:
            c.rdp_server_size = ""  # mudou a tela ou o servidor: aprende de novo
        c.name = self.name.text().strip()
        c.group = self.group.currentText().strip()
        c.protocol = self.proto.currentData()
        c.host = host
        c.port = self.port.value()
        c.username = self.user.text().strip()
        c.domain = self.domain.text().strip() if c.protocol == "RDP" else ""
        c.favorite = self.fav.isChecked()
        c.resolution = res or "auto"
        c.color_depth = self.depth.currentData()
        c.scale = self.scale.isChecked()
        c.rdp_security = self.sec.currentData()
        c.rdp_cert = self.cert.currentData()
        c.rdp_ignore_cert = False
        c.rdp_cert_fingerprint = self.fp.text().strip()
        c.rdp_tls_min = self.tls_min.currentData()
        c.rdp_tls_seclevel = self.seclevel.currentData()
        c.rdp_restricted_admin = self.radmin.isChecked()
        c.rdp_kerberos = self.krb.isChecked()
        c.vnc_encryption = self.venc.currentData()
        c.vnc_tls_min = self.vtls.currentData()
        c.vnc_verify_cert = self.vverify.isChecked()
        c.vnc_ca_file = self.vca.text().strip()
        c.ssh_hostkey = self.hostkey.currentData()
        c.ssh_key_only = self.keyonly.isChecked()
        c.ssh_agent_forward = self.agent.isChecked()
        c.ssh_jump = self.jump.text().strip()
        c.rdp_sound = self.sound.currentData()
        c.rdp_microphone = self.mic.isChecked()
        c.rdp_clipboard = self.clip.isChecked()
        c.rdp_printers = self.printers.isChecked()
        c.rdp_printer = self.printer.currentData() or ""
        drv = self.pdriver.currentText().strip()
        c.rdp_printer_driver = "" if drv.startswith("Automático") else (self.pdriver.currentData()
                                                                        if self.pdriver.currentText() == self.pdriver.itemText(self.pdriver.currentIndex()) and self.pdriver.currentData() is not None else drv)
        c.rdp_share_folder = self.folder.text().strip()
        c.rdp_home = self.home.isChecked()
        c.rdp_removable = self.removable.isChecked()
        c.rdp_smartcard = self.smartcard.isChecked()
        c.rdp_usb = self.usb.isChecked()
        c.rdp_multimon = self.multimon.isChecked()
        c.rdp_remoteapp = self.app.text().strip()
        c.rdp_remoteapp_args = self.app_args.text().strip()
        c.rdp_gateway = self.gw.text().strip()
        c.rdp_quality = self.net.currentData()
        c.rdp_perf = self.perf.currentData()
        c.rdp_keyboard = self.kbd.currentData()
        c.rdp_extra = self.extra.text().strip()
        c.vnc_quality = self.vq.currentData()
        c.vnc_view_only = self.vview.isChecked()
        c.vnc_shared = self.vshared.isChecked()
        c.ssh_key = self.key.text().strip()
        c.ssh_command = self.cmd.text().strip()
        c.ssh_x11 = self.x11fwd.isChecked()
        c.ssh_open = self.ssh_open.currentData()
        c.notes = self.notes.toPlainText()
        c.tunnel = self.tunnel.text().strip() if c.protocol != "SSH" else ""
        c.tunnel_key = self.tkey.text().strip()
        mac = self.mac.text().strip()
        if mac:
            from ..core import wol
            nm = wol.normalize_mac(mac)
            if not nm:
                self.err.setText("Endereço MAC inválido. Use o formato AA:BB:CC:DD:EE:FF.")
                self.err.show()
                self.tabs.setCurrentWidget(self.net_tab)
                return
            mac = nm
        c.wol_mac = mac
        c.wol_broadcast = self.bcast.text().strip()
        c.wol_port = self.wport.value()
        c.wol_auto = self.wauto.isChecked() and bool(mac)
        c.monitor = self.mon.isChecked()
        self.accept()

    def result_values(self):
        """(conexão, senha nova ou None se não mudou, guardar senha?)"""
        pw = self.pw.text() if self.password_changed else None
        return self.conn, pw, self.save_pw.isChecked() and self.save_pw.isEnabled()


class PasswordDialog(Dialog):
    """Acesso à sessão: cabeçalho com a conexão, aviso (se houver) e Usuário / Domínio (RDP) / Senha."""

    def __init__(self, parent, conn, reason="", user_only=False):
        super().__init__(parent, f"Entrar em {conn.title()}", "", width=440)
        self.conn = conn
        self.setObjectName("LoginDialog")
        rdp = conn.protocol == "RDP"

        # cabeçalho: ícone do protocolo num quadrado, nome e endereço
        head = QHBoxLayout()
        head.setSpacing(14)
        ic = QLabel()
        ic.setPixmap(proto_pixmap(conn.protocol, 44))
        ic.setFixedSize(48, 48)
        ic.setAlignment(Qt.AlignCenter)
        head.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QLabel(conn.title())
        name.setStyleSheet(f"font-size:14pt; font-weight:600; color:{theme.TITLE};")
        col.addWidget(name)
        addr = QLabel(f"{conn.protocol}  ·  {conn.address()}")
        addr.setObjectName("Muted")
        col.addWidget(addr)
        col.addStretch(1)
        head.addLayout(col, 1)
        self.body.addLayout(head)

        if reason:
            self.body.addWidget(InlineMessage(reason, "error" if "incorret" in reason.lower() else "warn"))

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        def field(text, placeholder, ico):
            e = QLineEdit(text)
            e.setPlaceholderText(placeholder)
            e.setMinimumHeight(32)
            e.addAction(icons.icon(ico, theme.MUTED, 16), QLineEdit.LeadingPosition)
            return e

        self.user = self.domain = None
        if conn.username or rdp or conn.protocol == "SSH":
            local = os.environ.get("USER", "") if conn.protocol == "SSH" and not user_only else ""
            self.user = field(conn.username, f"vazio = {local}" if local else
                              "ex.: root, ubuntu, pi" if user_only else "nome de usuário", "user")
            form.addRow("Usuário", self.user)
        if rdp:
            self.domain = field(conn.domain, "opcional (ex.: EMPRESA)", "group")
            self.domain.setToolTip("Domínio do Windows (Active Directory). Deixe vazio para conta local.")
            form.addRow("Domínio", self.domain)
            # "DOMINIO\usuario" ou "usuario@dominio" digitado no usuário vai para o campo Domínio
            self.user.editingFinished.connect(self._split_user)
        self.pw = field("", "senha", "lock")
        self.pw.setEchoMode(QLineEdit.Password)
        self._eye = self.pw.addAction(icons.icon("eye", theme.MUTED, 16), QLineEdit.TrailingPosition)
        self._eye.setToolTip("Mostrar a senha")
        self._eye.triggered.connect(self._toggle_pw)
        form.addRow("Senha", self.pw)
        _center_labels(form)
        self.body.addLayout(form)

        self.remember = QCheckBox("Lembrar a senha no chaveiro do sistema")
        self.remember.setEnabled(secrets.available() and _keyring_on())
        self.remember.setVisible(_keyring_on())  # desligado nas Configurações: nem oferece
        self.body.addWidget(self.remember)

        self.add_button("Cancelar", "cancel", self.reject)
        ok = self.add_button("Conectar", "green", self.accept)
        ok.setDefault(True)
        if user_only:
            # SSH sem usuário: só o usuário aqui (a senha o terminal pede); fica guardado na conexão
            form.setRowVisible(self.pw, False)
            self.remember.setVisible(False)
            self.user.textChanged.connect(lambda t: ok.setEnabled(bool(t.strip())))
            ok.setEnabled(bool(self.user.text().strip()))
            self.user.setFocus()
            return
        (self.pw if not self.user or self.user.text() else self.user).setFocus()

    def _split_user(self):
        t = self.user.text().strip()
        if "\\" in t:
            d, u = t.split("\\", 1)
        elif t.count("@") == 1 and "." not in t.split("@")[1]:
            u, d = t.split("@", 1)  # usuario@EMPRESA (sem ponto; usuario@empresa.com fica como está)
        else:
            return
        if d and u:
            self.user.setText(u)
            self.domain.setText(d)

    def _toggle_pw(self):
        show = self.pw.echoMode() == QLineEdit.Password
        self.pw.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)
        self._eye.setToolTip("Esconder a senha" if show else "Mostrar a senha")


def ask_ssh_user(parent, conn):
    """SSH sem usuário: pergunta com qual usuário entrar (sem ele o ssh usa o nome deste computador e o servidor
    recusa a senha). Devolve o usuário ou None se cancelou."""
    d = PasswordDialog(parent, conn, "Informe o usuário do servidor SSH. Ele fica guardado nesta conexão.",
                       user_only=True)
    if d.exec() != QDialog.Accepted:
        return None
    return d.user.text().strip() or None


def ask_password(parent, conn, reason=""):
    """Retorna (senha, lembrar) ou None. Atualiza o usuário e o domínio da conexão se forem alterados."""
    d = PasswordDialog(parent, conn, reason)
    if d.exec() != QDialog.Accepted:
        return None
    if d.domain is not None:
        d._split_user()
        conn.domain = d.domain.text().strip()
    if d.user is not None:
        conn.username = d.user.text().strip()
    return d.pw.text(), d.remember.isChecked()


class CertDialog(Dialog):
    """Certificado RDP não confiável: mostra a impressão digital e deixa o usuário decidir."""

    def __init__(self, parent, conn, fingerprint, info=""):
        super().__init__(parent, "Certificado do servidor", f"RDP · {conn.title()} ({conn.address()})", width=560)
        row = QHBoxLayout()
        row.setSpacing(16)
        ic = QLabel()
        ic.setPixmap(_theme_icon("dialog-warning", "info").pixmap(48, 48))
        row.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        t = QLabel("O certificado apresentado pelo servidor não é confiável: é a primeira conexão com ele, "
                   "o certificado mudou ou não confere com a impressão digital salva.")
        t.setWordWrap(True)
        col.addWidget(t)
        lab = QLabel("Impressão digital SHA-256")
        lab.setObjectName("Section")
        col.addWidget(lab)
        fp = QLabel(fingerprint.upper())
        fp.setWordWrap(True)
        fp.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fp.setStyleSheet(f"font-family:{theme.MONO}; color:{theme.TITLE}; background:{theme.PANEL}; border:1px solid {theme.BORDER}; border-radius:4px; padding:8px;")
        col.addWidget(fp)
        if info.strip():
            i = QLabel(info.strip())
            i.setObjectName("Muted")
            i.setWordWrap(True)
            col.addWidget(i)
        w = InlineMessage("Confira a impressão digital com o administrador do servidor antes de confiar. "
                          "Se ela mudar sem motivo, alguém pode estar se passando pelo servidor.", "warn")
        col.addWidget(w)
        row.addLayout(col, 1)
        self.body.addLayout(row)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Confiar e conectar", "green", self.accept)


class HostKeyDialog(Dialog):
    """Servidor SSH desconhecido: mostra a impressão digital da chave e pergunta se confia."""

    def __init__(self, parent, title, err):
        super().__init__(parent, "Servidor SSH desconhecido", f"{title} · {err.host}:{err.port}", width=540)
        row = QHBoxLayout()
        row.setSpacing(16)
        ic = QLabel()
        ic.setPixmap(_theme_icon("dialog-password", "keys").pixmap(48, 48))
        row.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        t = QLabel("É a primeira conexão com este servidor. Confira a impressão digital da chave dele antes "
                   "de confiar; ela fica salva em ~/.ssh/known_hosts.")
        t.setWordWrap(True)
        col.addWidget(t)
        lab = QLabel(f"Chave {err.key.get_name()}")
        lab.setObjectName("Section")
        col.addWidget(lab)
        fp = QLabel(err.fingerprint)
        fp.setWordWrap(True)
        fp.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fp.setStyleSheet(f"font-family:{theme.MONO}; color:{theme.TITLE}; background:{theme.PANEL}; border:1px solid {theme.BORDER}; border-radius:4px; padding:8px;")
        col.addWidget(fp)
        row.addLayout(col, 1)
        self.body.addLayout(row)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Confiar e conectar", "green", self.accept)


class ImportDialog(Dialog):
    """Escolher quais perfis do Remmina importar."""

    def __init__(self, parent, profiles):
        super().__init__(parent, "Importar do Remmina",
                         "Perfis encontrados no seu computador. Senhas do Remmina não são importadas "
                         "(ficam cifradas no chaveiro dele).", width=620)
        self.list = QListWidget()
        self.list.setMinimumHeight(300)
        for path, conn in profiles:
            it = QListWidgetItem(proto_icon(conn.protocol), f"{conn.title()}    ·    {conn.protocol} {conn.address()}"
                                 + (f"    ·    {conn.username}" if conn.username else ""))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            self.list.addItem(it)
        self.body.addWidget(self.list)
        row = QHBoxLayout()
        row.addWidget(btn("Marcar todos", None, lambda: self._all(True)))
        row.addWidget(btn("Desmarcar", None, lambda: self._all(False)))
        row.addStretch(1)
        self.body.addLayout(row)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Importar", "green", self.accept).setDefault(True)

    def _all(self, on):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def chosen(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]


class BackupPasswordDialog(Dialog):
    """Senha do arquivo de backup (exportar pede confirmação e se as senhas vão junto)."""

    def __init__(self, parent, exporting, count=0):
        title = "Exportar conexões" if exporting else "Importar backup"
        sub = (f"{count} conexão(ões) vão para um arquivo protegido por senha (.rsbackup), para levar a outro "
               "computador ou guardar como cópia de segurança." if exporting else
               "Digite a senha usada quando o backup foi exportado.")
        super().__init__(parent, title, sub, width=480)
        self.exporting = exporting
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText("Senha do arquivo")
        self.body.addWidget(self.pw)
        self.pw2 = None
        self.with_pw = None
        if exporting:
            self.pw2 = QLineEdit()
            self.pw2.setEchoMode(QLineEdit.Password)
            self.pw2.setPlaceholderText("Repita a senha")
            self.body.addWidget(self.pw2)
            self.with_pw = QCheckBox("Incluir as senhas guardadas no chaveiro")
            self.with_pw.setChecked(secrets.available())
            self.with_pw.setEnabled(secrets.available())
            self.body.addWidget(self.with_pw)
            note = QLabel("Sem a senha do arquivo não dá para abrir o backup, nem por aqui. Guarde-a bem.")
            note.setObjectName("Muted")
            note.setWordWrap(True)
            self.body.addWidget(note)
        self.err = QLabel()
        self.err.setStyleSheet(f"color:{theme.ERROR};")
        self.err.hide()
        self.body.addWidget(self.err)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Exportar" if exporting else "Importar", "green", self._ok).setDefault(True)
        self.pw.setFocus()

    def _ok(self):
        if len(self.pw.text()) < (6 if self.exporting else 1):
            self.err.setText("Use uma senha com pelo menos 6 caracteres." if self.exporting else "Digite a senha.")
            self.err.show()
            return
        if self.exporting and self.pw.text() != self.pw2.text():
            self.err.setText("As duas senhas não são iguais.")
            self.err.show()
            return
        self.accept()
