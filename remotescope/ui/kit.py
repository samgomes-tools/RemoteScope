"""Peças de interface no estilo do sistema (substitui o kit visual antigo): botões, diálogos e mensagens."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QToolButton, QVBoxLayout)

# tipos antigos -> aparência nova
_PRIMARY = {"green", "blue", "big", "primary"}
# siglas que continuam em maiúsculas quando o texto vira "Frase normal"
_KEEP = {"RDP", "VNC", "SSH", "SFTP", "TLS", "NLA", "IP", "MAC", "OK", "UTF-8", "X11", "KDE", "AUR", "DNS", "URL",
         "CPU", "RAM", "VPN", "LAN", "WOL", "PDV", "FREERDP", "OPENSSH", "XTERM", "REMMINA", "KWALLET"}
_NAMES = {"FREERDP": "FreeRDP", "OPENSSH": "OpenSSH", "XTERM": "xterm", "REMMINA": "Remmina", "KWALLET": "KWallet"}
# símbolos usados antes nos textos -> ícone do tema
_GLYPH = {"＋": "list-add", "+": "list-add", "⇩": "document-import", "⟳": "view-refresh", "ⓘ": "help-about",
          "✕": "window-close", "▶": "network-connect", "✎": "document-edit", "⏏": "network-disconnect",
          "⧉": "edit-copy", "★": "rating", "☆": "rating-unrated", "⏻": "system-shutdown", "📁": "folder",
          "⚿": "document-encrypt", "◌": "view-refresh", "⎘": "edit-copy", "✓": "dialog-ok-apply",
          "⚠": "dialog-warning", "▦": "view-grid", "⤓": "download", "↻": "view-refresh", "⬆": "go-up",
          "⬇": "go-down", "🗑": "edit-delete", "⌫": "edit-clear", "⚙": "configure", "🔑": "dialog-password"}


def sentence(text):
    """'CONECTAR VIA SSH' -> 'Conectar via SSH' (estilo dos botões do KDE)."""
    if not text or not text.isupper():
        return text
    out = []
    first = True
    for w in text.split(" "):
        core = w.strip("().,:;…·→←")
        if core.upper() in _KEEP:
            out.append(w.replace(core, _NAMES.get(core.upper(), core)))
            first = first and not core
        elif first and any(ch.isalpha() for ch in w):
            out.append(w.lower().capitalize() if w[0].isalpha() else w.lower().replace(core.lower(), core.capitalize()))
            first = False
        else:
            out.append(w.lower())
    return " ".join(out)


def split_glyph(text):
    """Separa o símbolo inicial ('⟳  ATUALIZAR') e devolve (ícone ou None, texto limpo)."""
    t = (text or "").strip()
    if t and t[0] in _GLYPH and (len(t) == 1 or t[1] in " \u2009"):
        return QIcon.fromTheme(_GLYPH[t[0]]), sentence(t[1:].strip())
    return None, sentence(t)


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def set_prop(w, name, value):
    if w.property(name) != value:
        w.setProperty(name, value)
        repolish(w)


def btn(text, kind=None, slot=None, tip=None, parent=None):
    """Botão comum. kind: primary/green/blue = ação principal (cor de destaque), danger = destrutivo,
    tool/mini = botão plano de barra de ferramentas."""
    ico, text = split_glyph(text)
    if kind in ("tool", "mini"):
        b = QToolButton(parent)
        b.setText(text)
        b.setAutoRaise(True)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly)
        b.setFocusPolicy(Qt.TabFocus)
    else:
        b = QPushButton(text, parent)
        if kind in _PRIMARY:
            b.setProperty("kind", "primary")
        elif kind == "danger":
            b.setProperty("kind", "danger")
    if ico is not None and not ico.isNull():
        b.setIcon(ico)
    elif kind == "cancel" and isinstance(b, QPushButton):
        b.setIcon(QIcon.fromTheme("dialog-cancel"))
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(slot)
    return b


def vsep():
    f = QFrame()
    f.setFrameShape(QFrame.VLine)
    f.setFrameShadow(QFrame.Plain)
    f.setStyleSheet("color: palette(mid);")
    return f


def clear_layout(layout):
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


class Dialog(QDialog):
    """Diálogo do sistema: título na janela, conteúdo e botões no rodapé na ordem do KDE (OK antes de Cancelar)."""

    def __init__(self, parent, title, subtitle="", width=560):
        super().__init__(parent)
        self.setWindowTitle(sentence(title))
        self.setMinimumWidth(width)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("Muted")
            sub.setWordWrap(True)
            lay.addWidget(sub)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        lay.addLayout(self.body, 1)
        self.buttons = QDialogButtonBox()
        self.buttons.setCenterButtons(False)
        lay.addWidget(self.buttons)

    def add_button(self, text, kind=None, slot=None):
        b = btn(text, kind, None)
        role = QDialogButtonBox.RejectRole if kind == "cancel" else (
            QDialogButtonBox.AcceptRole if kind in _PRIMARY or kind == "danger" else QDialogButtonBox.ActionRole)
        self.buttons.addButton(b, role)
        if kind == "cancel":
            b.setIcon(QIcon.fromTheme("dialog-cancel"))
        elif kind == "danger":
            b.setIcon(QIcon.fromTheme("edit-delete"))
        elif kind in _PRIMARY:
            b.setIcon(QIcon.fromTheme("dialog-ok-apply"))
        if slot:
            b.clicked.connect(slot)
        return b



_ICON = {"info": QMessageBox.Information, "ok": QMessageBox.Information, "warn": QMessageBox.Warning,
         "error": QMessageBox.Critical, "question": QMessageBox.Question}


def _box(parent, title, text, kind, details):
    m = QMessageBox(parent)
    m.setWindowTitle(title)
    m.setIcon(_ICON.get(kind, QMessageBox.Information))
    m.setText(text)
    if details:
        m.setInformativeText(details)
    return m


def message(parent, title, text, kind="info", details=None):
    m = _box(parent, title, text, kind, details)
    m.addButton("OK", QMessageBox.AcceptRole)
    m.exec()


def ask(parent, title, text, yes="Confirmar", no="Cancelar", kind="warn", yes_kind="green", details=None,
        confirm=None):
    """Pergunta sim/não. confirm: texto de uma caixa que precisa ser marcada antes (ações destrutivas)."""
    m = _box(parent, title, text, "question" if kind == "info" else kind, details)
    yes_txt, no_txt = sentence(yes), sentence(no)
    y = m.addButton(yes_txt, QMessageBox.AcceptRole)
    n = m.addButton(no_txt, QMessageBox.RejectRole)
    if yes_kind == "danger":
        y.setIcon(QIcon.fromTheme("edit-delete"))
    m.setDefaultButton(n if yes_kind == "danger" else y)
    if confirm:
        ck = QCheckBox(confirm)
        m.setCheckBox(ck)
        y.setEnabled(False)
        ck.toggled.connect(y.setEnabled)
    m.exec()
    return m.clickedButton() is y


def _msg_dialog(parent, title, text, kind, details=None):
    """Usado pelas ferramentas de captura de tela."""
    d = Dialog(parent, title)
    row = QHBoxLayout()
    ic = QLabel()
    ic.setPixmap(QIcon.fromTheme({"error": "dialog-error", "warn": "dialog-warning"}.get(kind, "dialog-information"))
                 .pixmap(48, 48))
    row.addWidget(ic, 0, Qt.AlignTop)
    col = QVBoxLayout()
    t = QLabel(text)
    t.setWordWrap(True)
    col.addWidget(t)
    if details:
        dd = QLabel(details)
        dd.setObjectName("Muted")
        dd.setWordWrap(True)
        col.addWidget(dd)
    row.addLayout(col, 1)
    d.body.addLayout(row)
    return d


_MSG_ICON = {"info": "dialog-information", "warn": "dialog-warning", "error": "dialog-error",
             "ok": "dialog-positive"}


class InlineMessage(QFrame):
    """Mensagem dentro da janela no estilo do KDE (KMessageWidget): ícone do tema, fundo levemente colorido
    e borda na cor do tipo (info = destaque, warn = amarelo, error = vermelho, ok = verde)."""

    def __init__(self, text="", kind="info", parent=None):
        super().__init__(parent)
        self.setObjectName("InlineMessage")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)
        self.ic = QLabel()
        lay.addWidget(self.ic, 0, Qt.AlignTop)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.AutoText)
        self.label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.label.setOpenExternalLinks(True)
        lay.addWidget(self.label, 1)
        self.kind = None
        self.set_kind(kind)
        self.setText(text)

    def set_kind(self, kind):
        from . import icons, theme
        if kind == self.kind:
            return
        self.kind = kind
        color = {"info": theme.ACCENT, "warn": theme.WARN, "error": theme.ERROR, "ok": theme.GREEN}[kind]
        self.setStyleSheet(f"QFrame#InlineMessage {{ background: {theme.alpha(color, 0.18)}; "
                           f"border: 1px solid {color}; border-radius: 5px; }} "
                           f"QFrame#InlineMessage QLabel {{ background: transparent; border: none; }}")
        ico = QIcon.fromTheme(_MSG_ICON[kind])
        if ico.isNull():
            ico = icons.icon({"info": "info", "warn": "info", "error": "close", "ok": "ok"}[kind], color, 22)
        self.ic.setPixmap(ico.pixmap(22, 22))

    def setText(self, text):
        self.label.setText(text)

    def text(self):
        return self.label.text()
