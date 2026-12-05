"""Diálogos: editar conexão, senha, importar, Sobre."""
import re
import os
import platform
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from . import theme
from .kit import Dialog, btn

from ..app import APP_NAME, AUTHOR, VERSION
from ..core import secrets
from ..core.profiles import DEFAULT_PORT, PROTO_DESC, PROTOCOLS, Connection, parse_address
from .widgets import KeyVal, logo_pixmap, proto_icon, proto_pixmap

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
    f.setContentsMargins(18, 16, 18, 16)
    f.setHorizontalSpacing(16)
    f.setVerticalSpacing(10)
    f.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return w, f


def _combo(items, current):
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(18)
    for text, val in items:
        c.addItem(text, val)
    i = c.findData(current)
    c.setCurrentIndex(max(0, i))
    return c


def _hint(text):
    lb = QLabel(text)
    lb.setObjectName("Muted")
    lb.setWordWrap(True)
    return lb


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
        super().__init__(parent, "Nova conexão" if self.new else "Editar conexão",
                         "Os dados ficam em ~/.config/remotescope; as senhas, no chaveiro do sistema.", width=640)
        c = self.conn
        self.password_changed = False
        self.tabs = QTabWidget()
        self.tabs.setObjectName("Form")

        # ---- básico
        w, f = _form()
        self.name = QLineEdit(c.name)
        self.name.setPlaceholderText("Ex.: Servidor da loja")
        self.group = QComboBox()
        self.group.setEditable(True)
        self.group.addItem("")
        self.group.addItems(list(groups))
        self.group.setCurrentText(c.group)
        self.group.lineEdit().setPlaceholderText("Sem grupo")
        self.proto = QComboBox()
        for p in PROTOCOLS:
            self.proto.addItem(proto_icon(p), f"{p}  —  {PROTO_DESC[p]}", p)
        self.proto.setCurrentIndex(PROTOCOLS.index(c.protocol))
        self.host = QLineEdit(c.host)
        self.host.setPlaceholderText("IP ou nome (pode colar usuario@host:porta)")
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.port.setSpecialValueText("padrão")
        self.port.setValue(c.port if c.port and c.port != DEFAULT_PORT.get(c.protocol) else 0)
        self.port.setFixedWidth(120)
        self.user = QLineEdit(c.username)
        self.domain = QLineEdit(c.domain)
        self.domain.setPlaceholderText("opcional")
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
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
        f.addRow("Nome", self.name)
        f.addRow("Grupo", self.group)
        f.addRow("Protocolo", self.proto)
        f.addRow("Servidor", hp)
        f.addRow("Usuário", self.user)
        self.domain_lbl = QLabel("Domínio")
        f.addRow(self.domain_lbl, self.domain)
        f.addRow("Senha", self.pw)
        f.addRow("", self.save_pw)
        f.addRow("", self.fav)
        self.tabs.addTab(w, "Básico")

        # ---- tela
        w, f = _form()
        self.res = QComboBox()
        self.res.setMaxVisibleItems(20)
        self._res_prev = 0
        self._fill_res(c.resolution or "auto")
        self.res.activated.connect(self._res_picked)
        self.depth = _combo([("32 bits (melhor)", 32), ("24 bits", 24), ("16 bits (mais rápido)", 16),
                             ("15 bits", 15), ("8 bits", 8)], c.color_depth)
        self.scale = QCheckBox("Escalar a imagem para caber na aba (sem barras de rolagem)")
        self.scale.setChecked(c.scale)
        f.addRow("Resolução", self.res)
        self.depth_lbl = QLabel("Cores")
        f.addRow(self.depth_lbl, self.depth)
        f.addRow("", self.scale)
        f.addRow("", _hint("Na resolução automática, o RDP acompanha o tamanho da aba ao redimensionar. "
                           "O VNC sempre usa a resolução do computador remoto."))
        self.tabs.addTab(w, "Tela")

        # ---- RDP
        w, f = _form()
        self.sound = _combo([("Tocar neste computador", "local"), ("Tocar no computador remoto", "remote"),
                             ("Sem som", "off")], c.rdp_sound)
        self.mic = QCheckBox("Enviar o microfone")
        self.mic.setChecked(c.rdp_microphone)
        self.clip = QCheckBox("Compartilhar a área de transferência (copiar e colar)")
        self.clip.setChecked(c.rdp_clipboard)
        self.printers = QCheckBox("Usar as impressoras deste computador no Windows remoto")
        self.printers.setChecked(c.rdp_printers)
        from ..core import deps as _dp
        pnames, pdefault = _dp.local_printers()
        self.printer = QComboBox()
        self.printer.addItem("Todas as impressoras deste computador", "")
        self.printer.addItem("Só a impressora padrão" + (f" ({pdefault})" if pdefault else ""), "@default")
        for n in pnames:
            self.printer.addItem(n, n)
        if c.rdp_printer and self.printer.findData(c.rdp_printer) < 0:
            self.printer.addItem(f"{c.rdp_printer} (não encontrada agora)", c.rdp_printer)
        self.printer.setCurrentIndex(max(0, self.printer.findData(c.rdp_printer)))
        self.pdriver = QComboBox()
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
        self.folder = QLineEdit(c.rdp_share_folder)
        self.folder.setPlaceholderText("nenhuma")
        bf = btn("…", None, self._pick_folder)
        bf.setFixedWidth(40)
        hf = QHBoxLayout()
        hf.setSpacing(6)
        hf.addWidget(self.folder, 1)
        hf.addWidget(bf)
        self.gw = QLineEdit(c.rdp_gateway)
        self.gw.setPlaceholderText("opcional (Gateway de Área de Trabalho Remota)")
        self.net = _combo([("Automática", "auto"), ("Rede local (LAN)", "lan"), ("Banda larga", "broadband"),
                           ("Conexão lenta", "modem")], c.rdp_quality)
        from ..core import deps as _deps
        from ..core.rdp import KEYBOARDS, FROM_SYSTEM
        sysk = FROM_SYSTEM.get(_deps.system_keyboard(), "")
        auto_txt = "Igual ao deste computador" + (f" ({KEYBOARDS[sysk][2]})" if sysk else "")
        self.kbd = _combo([(auto_txt, "auto")] + [(v[2], k) for k, v in KEYBOARDS.items()], c.rdp_keyboard)
        self.extra = QLineEdit(c.rdp_extra)
        self.extra.setPlaceholderText("argumentos extras do FreeRDP, ex.: /kbd:layout:0x416")
        f.addRow("Som", self.sound)
        f.addRow("", self.mic)
        f.addRow("", self.clip)
        f.addRow("", self.printers)
        f.addRow("Impressora", self.printer)
        f.addRow("Driver no Windows", self.pdriver)
        f.addRow("Pasta compartilhada", hf)
        f.addRow("Gateway", self.gw)
        f.addRow("Qualidade de rede", self.net)
        f.addRow("Teclado", self.kbd)
        f.addRow("Avançado", self.extra)
        self.rdp_tab = w
        self.tabs.addTab(w, "RDP")

        # ---- VNC
        w, f = _form()
        self.vq = _combo([("Melhor (sem perdas)", "best"), ("Boa (JPEG, equilibrada)", "good"),
                          ("Rápida (rede lenta)", "poor")], c.vnc_quality)
        self.vview = QCheckBox("Somente visualizar (não envia mouse nem teclado)")
        self.vview.setChecked(c.vnc_view_only)
        self.vshared = QCheckBox("Sessão compartilhada (não derruba outros clientes conectados)")
        self.vshared.setChecked(c.vnc_shared)
        f.addRow("Qualidade", self.vq)
        f.addRow("", self.vview)
        f.addRow("", self.vshared)
        f.addRow("", _hint("Porta: 5900 + número do display. Ex.: servidor:1 = porta 5901. "
                           "Autenticações aceitas: sem senha, senha VNC e VeNCrypt (TLS/X509). Criptografia em Segurança."))
        self.vnc_tab = w
        self.tabs.addTab(w, "VNC")

        # ---- SSH
        w, f = _form()
        self.key = QLineEdit(c.ssh_key)
        self.key.setPlaceholderText("padrão do ssh (~/.ssh/id_*)")
        bk = btn("…", None, self._pick_key)
        bk.setFixedWidth(40)
        hk = QHBoxLayout()
        hk.setSpacing(6)
        hk.addWidget(self.key, 1)
        hk.addWidget(bk)
        self.cmd = QLineEdit(c.ssh_command)
        self.cmd.setPlaceholderText("opcional, ex.: htop")
        self.x11fwd = QCheckBox("Encaminhar X11 (-X)")
        self.x11fwd.setChecked(c.ssh_x11)
        f.addRow("Chave privada", hk)
        f.addRow("Comando ao entrar", self.cmd)
        f.addRow("", self.x11fwd)
        f.addRow("", _hint("A senha do SSH é digitada no próprio terminal. Para entrar sem senha, use chave."))
        self.ssh_tab = w
        self.tabs.addTab(w, "SSH")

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
        self.fp = QLineEdit(c.rdp_cert_fingerprint)
        self.fp.setPlaceholderText("opcional: fixa o certificado (SHA-256)")
        self.krb = QCheckBox("Permitir Kerberos (domínio Active Directory)")
        self.krb.setToolTip("Desligado, o login usa NTLM direto e conecta mais rápido fora de domínio.")
        self.krb.setChecked(c.rdp_kerberos)
        self.radmin = QCheckBox("Restricted Admin (não envia a senha ao servidor)")
        self.radmin.setToolTip("Exige que o modo esteja habilitado no Windows e um usuário administrador.")
        self.radmin.setChecked(c.rdp_restricted_admin)
        f.addRow("Protocolo de segurança", self.sec)
        f.addRow("Versão do TLS", self.tls_min)
        f.addRow("Nível de segurança TLS", self.seclevel)
        f.addRow("Certificado", self.cert)
        f.addRow("Impressão digital", self.fp)
        f.addRow("", self.krb)
        f.addRow("", self.radmin)
        self.cert_warn = _hint("⚠  Ignorar o certificado permite que alguém na rede se passe pelo servidor. "
                               "Use só em rede de confiança.")
        self.cert_warn.setStyleSheet(f"color:{theme.ERROR};")
        f.addRow("", self.cert_warn)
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
        self.vca = QLineEdit(c.vnc_ca_file)
        self.vca.setPlaceholderText("CA do servidor (.pem); vazio = certificados do sistema")
        bca = btn("…", None, lambda: self._pick_file(self.vca, "Certificado da CA", "Certificados (*.pem *.crt)"))
        bca.setFixedWidth(40)
        hca = QHBoxLayout()
        hca.setSpacing(6)
        hca.addWidget(self.vca, 1)
        hca.addWidget(bca)
        f.addRow("Criptografia", self.venc)
        f.addRow("Versão do TLS", self.vtls)
        f.addRow("", self.vverify)
        f.addRow("CA", hca)
        f.addRow("", _hint("A senha VNC sem TLS trafega só como desafio, mas a imagem e o teclado vão sem "
                           "criptografia. Para acesso pela internet, use TLS ou um túnel SSH."))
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
        self.jump = QLineEdit(c.ssh_jump)
        self.jump.setPlaceholderText("opcional: usuario@bastiao:22 (ProxyJump)")
        f.addRow("Chave do servidor", self.hostkey)
        f.addRow("Servidor intermediário", self.jump)
        f.addRow("", self.keyonly)
        f.addRow("", self.agent)
        self.sec_ssh = w
        sl.addWidget(w)
        sl.addStretch(1)
        self.tabs.addTab(sec_page, "Segurança")

        # ---- rede: túnel, Wake-on-LAN e status
        w, f = _form()
        self.tunnel = QLineEdit(c.tunnel)
        self.tunnel.setPlaceholderText("opcional: usuario@servidor-ssh:22 (RDP/VNC passam por ele)")
        self.tkey = QLineEdit(c.tunnel_key)
        self.tkey.setPlaceholderText("chave do túnel (vazio = padrão do ssh / agente)")
        self.btk = btn("…", None, lambda: self._pick_file(self.tkey, "Chave privada do túnel", "Todos (*)"))
        self.btk.setFixedWidth(40)
        htk = QHBoxLayout()
        htk.setSpacing(6)
        htk.addWidget(self.tkey, 1)
        htk.addWidget(self.btk)
        self.tun_lbl = QLabel("Túnel SSH")
        self.tkey_lbl = QLabel("Chave do túnel")
        f.addRow(self.tun_lbl, self.tunnel)
        f.addRow(self.tkey_lbl, htk)
        self.tun_hint = _hint("Com túnel, a porta do RDP/VNC não precisa ficar aberta na internet: só a do SSH.")
        f.addRow("", self.tun_hint)
        self.mac = QLineEdit(c.wol_mac)
        self.mac.setPlaceholderText("AA:BB:CC:DD:EE:FF")
        bmac = btn("Descobrir", None, self._find_mac, "Lê o MAC pela rede local (o computador precisa estar ligado)")
        hm = QHBoxLayout()
        hm.setSpacing(6)
        hm.addWidget(self.mac, 1)
        hm.addWidget(bmac)
        self.bcast = QLineEdit(c.wol_broadcast)
        self.bcast.setPlaceholderText("255.255.255.255 (padrão)")
        self.wport = QSpinBox()
        self.wport.setRange(1, 65535)
        self.wport.setValue(c.wol_port or 9)
        self.wport.setFixedWidth(110)
        hb = QHBoxLayout()
        hb.setSpacing(8)
        hb.addWidget(self.bcast, 1)
        hb.addWidget(QLabel("Porta"))
        hb.addWidget(self.wport)
        self.wauto = QCheckBox("Ligar automaticamente ao conectar, se estiver offline")
        self.wauto.setChecked(c.wol_auto)
        f.addRow("Wake-on-LAN (MAC)", hm)
        f.addRow("Broadcast", hb)
        f.addRow("", self.wauto)
        self.mon = QCheckBox("Mostrar se está Online, Instável ou Offline na lista")
        self.mon.setChecked(c.monitor)
        f.addRow("Status", self.mon)
        self.mac_msg = QLabel()
        self.mac_msg.setObjectName("Muted")
        self.mac_msg.setWordWrap(True)
        f.addRow("", self.mac_msg)
        self.tabs.addTab(w, "Rede")

        # ---- notas
        self.notes = QPlainTextEdit(c.notes)
        self.notes.setPlaceholderText("Anotações livres sobre esta conexão")
        self.tabs.addTab(self.notes, "Notas")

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
        self._proto_changed()
        self.resize(700, 620)

    def _proto_changed(self):
        p = self.proto.currentData()
        for tab, name in ((self.rdp_tab, "RDP"), (self.vnc_tab, "VNC"), (self.ssh_tab, "SSH")):
            self.tabs.setTabVisible(self.tabs.indexOf(tab), p == name)
        self.sec_rdp.setVisible(p == "RDP")
        self.sec_vnc.setVisible(p == "VNC")
        self.sec_ssh.setVisible(p == "SSH")
        for wdg in (self.tunnel, self.tkey, self.btk, self.tun_lbl, self.tkey_lbl, self.tun_hint):
            wdg.setVisible(p != "SSH")
        self.domain.setVisible(p == "RDP")
        self.domain_lbl.setVisible(p == "RDP")
        self.depth.setVisible(p == "RDP")
        self.depth_lbl.setVisible(p == "RDP")
        self.tabs.setTabVisible(1, p != "SSH")
        self.port.setToolTip(f"Padrão: {DEFAULT_PORT[p]}")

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

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta para compartilhar", self.folder.text() or os.path.expanduser("~"))
        if d:
            self.folder.setText(d)

    def _find_mac(self):
        from ..core import wol
        host = self.host.text().strip()
        if not host:
            self.mac_msg.setText("Informe o servidor primeiro (aba Básico).")
            return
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
        c.rdp_gateway = self.gw.text().strip()
        c.rdp_quality = self.net.currentData()
        c.rdp_keyboard = self.kbd.currentData()
        c.rdp_extra = self.extra.text().strip()
        c.vnc_quality = self.vq.currentData()
        c.vnc_view_only = self.vview.isChecked()
        c.vnc_shared = self.vshared.isChecked()
        c.ssh_key = self.key.text().strip()
        c.ssh_command = self.cmd.text().strip()
        c.ssh_x11 = self.x11fwd.isChecked()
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
                self.tabs.setCurrentWidget(self.mac.parentWidget())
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
    def __init__(self, parent, conn, reason=""):
        super().__init__(parent, "Senha", f"{conn.protocol} · {conn.title()}", width=460)
        row = QHBoxLayout()
        row.setSpacing(14)
        ic = QLabel()
        ic.setPixmap(proto_pixmap(conn.protocol, 44))
        row.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        if reason:
            r = QLabel(reason)
            r.setWordWrap(True)
            r.setStyleSheet(f"color:{theme.WARN};" if "incorret" in reason.lower() else "")
            col.addWidget(r)
        if conn.username or conn.protocol == "RDP":
            self.user = QLineEdit(conn.username)
            self.user.setPlaceholderText("Usuário")
            col.addWidget(self.user)
        else:
            self.user = None
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw.setPlaceholderText("Senha")
        col.addWidget(self.pw)
        self.remember = QCheckBox("Lembrar a senha (chaveiro do sistema)")
        self.remember.setEnabled(secrets.available() and _keyring_on())
        self.remember.setVisible(_keyring_on())  # desligado nas Configurações: nem oferece
        col.addWidget(self.remember)
        row.addLayout(col, 1)
        self.body.addLayout(row)
        self.add_button("Cancelar", "cancel", self.reject)
        self.add_button("Conectar", "green", self.accept).setDefault(True)
        (self.pw if not self.user or self.user.text() else self.user).setFocus()


def ask_password(parent, conn, reason=""):
    """Retorna (senha, lembrar) ou None. Atualiza o usuário da conexão se for alterado."""
    d = PasswordDialog(parent, conn, reason)
    if d.exec() != QDialog.Accepted:
        return None
    if d.user is not None:
        conn.username = d.user.text().strip()
    return d.pw.text(), d.remember.isChecked()


class CertDialog(Dialog):
    """Certificado RDP não confiável: mostra a impressão digital e deixa o usuário decidir."""

    def __init__(self, parent, conn, fingerprint, info=""):
        super().__init__(parent, "Certificado do servidor", f"RDP · {conn.title()} ({conn.address()})", width=560)
        row = QHBoxLayout()
        row.setSpacing(16)
        ic = QLabel("⚠")
        ic.setFixedSize(44, 44)
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet(f"background:#3a2f1c; color:{theme.WARN}; border-radius:22px; font-size:18pt; font-weight:800;")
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
        w = QLabel("Confira a impressão digital com o administrador do servidor antes de confiar. "
                   "Se ela mudar sem motivo, alguém pode estar se passando pelo servidor.")
        w.setWordWrap(True)
        w.setStyleSheet(f"color:{theme.ERROR};")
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
        ic = QLabel("⚿")
        ic.setFixedSize(44, 44)
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet(f"background:#1d3a52; color:{theme.ACCENT}; border-radius:22px; font-size:18pt;")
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


class AboutDialog(Dialog):
    def __init__(self, parent, env=None):
        super().__init__(parent, "Sobre", "", width=560)
        top = QHBoxLayout()
        top.setSpacing(18)
        lg = QLabel()
        lg.setPixmap(logo_pixmap(84))
        top.addWidget(lg, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        n = QLabel(APP_NAME)
        n.setStyleSheet(f"color:{theme.TITLE}; font-size:20pt;")
        col.addWidget(n)
        v = QLabel(f"Versão {VERSION}")
        v.setObjectName("Muted")
        col.addWidget(v)
        d = QLabel("Acesso remoto para Linux: RDP, VNC e SSH em abas, com conexões salvas, "
                   "importação do Remmina e senhas no chaveiro do sistema.")
        d.setWordWrap(True)
        col.addSpacing(6)
        col.addWidget(d)
        dev = QLabel(f"Desenvolvido por {AUTHOR}")
        dev.setStyleSheet(f"color:{theme.ACCENT}; font-weight:700; font-size:11pt;")
        col.addSpacing(8)
        col.addWidget(dev)
        top.addLayout(col, 1)
        self.body.addLayout(top)
        sec = QLabel("Sistema")
        sec.setObjectName("Section")
        self.body.addSpacing(6)
        self.body.addWidget(sec)
        kv = KeyVal()
        from PySide6 import __version__ as pyside_ver
        from PySide6.QtCore import qVersion
        from PySide6.QtGui import QGuiApplication
        if env:
            kv.set("Distribuição", env.distro["name"])
            kv.set("Sessão", f"{env.session['kind']}" + (f" · {env.session['desktop']}" if env.session['desktop'] else "")
                   + f" · janela via {'XWayland' if QGuiApplication.platformName() == 'xcb' and env.session['wayland'] else ('X11' if QGuiApplication.platformName() == 'xcb' else QGuiApplication.platformName())}")
            fr = env.freerdp
            kv.set("Motor RDP", f"FreeRDP {fr['version']} ({fr['bin']})" if fr else "não instalado",
                   None if fr else theme.ERROR)
            kv.set("Motor VNC", "embutido (RFB 3.8, Tight/ZRLE)")
            kv.set("Motor SSH", f"OpenSSH {env.ssh['version']}" if env.ssh else "não instalado",
                   None if env.ssh else theme.ERROR)
        kv.set("Kernel", platform.release())
        kv.set("Python / Qt", f"{platform.python_version()} / Qt {qVersion()} (PySide {pyside_ver})")
        kv.set("Executando", os.environ.get("AppImage") or sys.argv[0])
        self.kv = kv
        self.body.addWidget(kv)
        self.add_button("Fechar", "blue", self.accept).setDefault(True)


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
