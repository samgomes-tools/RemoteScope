"""Página principal no estilo do KRDC: barra de conexão rápida, abas de sessão e a lista de conexões."""
import time

from PySide6.QtCore import QEvent, QProcess, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QPalette, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QScrollArea, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolButton,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QStyleOptionTab, QStylePainter, QTabBar, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import theme
from .kit import ask, btn, message, vsep

from ..core import monitor, secrets
from . import icons, thumbs
from ..core.profiles import PROTO_COLOR, PROTOCOLS, Connection, parse_address
from .copyview import CopyDialog, CopyMonitor, CopyPill
from .connstatus import ConnIndicator
from .dialogs import ConnectionDialog, ask_password
from .sessions import STATE_COLOR, make_session
from .widgets import KeyVal, dot_icon, proto_icon, proto_pixmap

COLS = ["Nome", "Status", "Resposta", "Protocolo", "Servidor", "Usuário", "Grupo", "Última conexão"]
C_STATUS, C_RESP, C_PROTO, C_LAST = 1, 2, 3, 7
COL_DEFAULT = {0: 260, 1: 100, 2: 72, 3: 84, 4: 132, 5: 130, 6: 92, 7: 122}
COL_MIN = 60


def col_min(c):
    return 160 if c == 0 else 96 if c == C_LAST else COL_MIN
STATUS_RANK = {"online": 0, "unstable": 1, "offline": 2, "checking": 3, "off": 4}


def when(ts):
    if not ts:
        return "nunca"
    d = time.time() - ts
    if d < 60:
        return "agora"
    if d < 3600:
        return f"há {int(d // 60)} min"
    if d < 86400:
        return f"há {int(d // 3600)} h"
    if d < 86400 * 2:
        return "ontem"
    return time.strftime("%d/%m/%Y", time.localtime(ts))



def _tab_icon(s):
    """Ícone da aba da sessão: o do protocolo (pasta para os arquivos/SFTP), apagado se caiu."""
    return proto_icon("SFTP" if getattr(s, "proto", "") == "SFTP" else s.conn.protocol,
                      dim=s.state in ("closed", "error"))


def _tab_title(s):
    return f"{s.conn.title()} — Arquivos" if getattr(s, "proto", "") == "SFTP" else s.conn.title()

class SessionTabBar(QTabBar):
    """Barra das abas das sessões. A aba da lista de conexões fica escondida (volta-se a ela pelo botão
    "Conexões" da barra de cima); o Qt ainda desenharia a aba atual mesmo escondida, então, com a lista na frente,
    só as abas visíveis são desenhadas."""

    def paintEvent(self, ev):
        cur = self.currentIndex()
        if cur < 0 or self.isTabVisible(cur):
            super().paintEvent(ev)
            return
        p = QStylePainter(self)
        for i in range(self.count()):
            if not self.isTabVisible(i) or not self.tabRect(i).intersects(ev.rect()):
                continue
            opt = QStyleOptionTab()
            self.initStyleOption(opt, i)
            p.drawControl(QStyle.CE_TabBarTab, opt)


class SessionTabs(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(SessionTabBar(self))


def files_useful(s):
    """O botão Arquivos da sessão só aparece quando faz algo que o próprio Windows não faz: no SSH, transferir
    arquivos; no RDP, abrir aqui a pasta compartilhada que a conexão escolheu. Sem pasta escolhida não aparece:
    a pasta pessoal já está no Windows como "Home" e os arquivos se acessam pelo Explorer de lá."""
    if s is None:
        return False
    if s.proto == "SSH":
        return True
    return s.proto == "RDP" and bool(s.conn.rdp_share_folder)


def engine_opts(c):
    """O que o programa da sessão (FreeRDP, VNC, SSH) recebe ao conectar: mudou, só vale depois de reconectar.
    Nome, grupo, favorita e anotações ficam de fora."""
    d = c.to_dict()
    for k in ("name", "group", "favorite", "notes", "last_used", "use_count", "created", "id", "rdp_server_size",
              "scale", "monitor", "wol_mac", "wol_broadcast", "wol_port", "wol_auto", "ssh_open"):
        d.pop(k, None)
    return d


def share_space_text(folder):
    """" — 120 GB livres de 500 GB" para a pasta compartilhada (o mesmo que o Windows remoto recebe)."""
    from ..core import rdp
    from .sftp import human
    sp = rdp.share_space(folder)
    if not sp:
        return ""
    free, total = sp
    return f" — {human(free)} livres de {human(total)}"


def security_summary(c):
    if c.protocol == "RDP":
        sec = {"auto": "automática", "nla": "NLA", "ext": "NLA estendida", "tls": "TLS", "rdp": "RDP antiga"}.get(
            c.rdp_security, c.rdp_security)
        cert = "ignora certificado" if (c.rdp_ignore_cert or c.rdp_cert == "ignore") else \
            ("impressão digital fixa" if c.rdp_cert_fingerprint else
             {"tofu": "confia no 1º uso", "deny": "recusa não confiáveis"}.get(c.rdp_cert, ""))
        tls = f" · TLS ≥ {c.rdp_tls_min}" if c.rdp_tls_min else ""
        return f"{sec}{tls} · {cert}"
    if c.protocol == "VNC":
        enc = {"auto": "TLS se disponível", "require": "exige TLS", "none": "sem criptografia"}[c.vnc_encryption]
        return enc + (" · verifica certificado" if c.vnc_verify_cert else "")
    hk = {"ask": "pergunta chave nova", "accept-new": "aceita chaves novas", "yes": "estrita",
          "no": "não verifica chave"}[c.ssh_hostkey]
    return hk + (" · só chave" if c.ssh_key_only else "") + (f" · via {c.ssh_jump}" if c.ssh_jump else "")


def insecure(c):
    return (c.protocol == "RDP" and (c.rdp_ignore_cert or c.rdp_cert == "ignore" or c.rdp_security == "rdp")) or \
        (c.protocol == "VNC" and c.vnc_encryption == "none") or (c.protocol == "SSH" and c.ssh_hostkey == "no")


def tool(text, slot=None, tip=None, checkable=False, ico=None, text_beside=True):
    """Botão plano da barra de ferramentas, com ícone do tema do sistema (Breeze)."""
    b = QToolButton()
    b.setText(text)
    b.setAutoRaise(True)
    b.setCheckable(checkable)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.TabFocus)
    if ico:
        b.setIcon(icons.icon(ico))
    b.setIconSize(QSize(22, 22))
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text_beside and text else Qt.ToolButtonIconOnly)
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(slot)
    b.setFixedHeight(34)
    return b


class SidePanel(QWidget):
    """Painel de detalhes da conexão selecionada (lado direito)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("Side")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(320)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setFrameShape(QScrollArea.NoFrame)
        sa.viewport().setAutoFillBackground(False)
        inner = QWidget()
        inner.setAutoFillBackground(False)
        sa.setWidget(inner)
        outer.addWidget(sa)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)
        # prévia: última imagem da sessão (ou o ícone do protocolo, se ainda não houver)
        self.thumb = QLabel()
        self.thumb.setObjectName("Thumb")
        self.thumb.setFixedSize(290, 172)
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setToolTip("Última imagem da sessão")
        lay.addWidget(self.thumb)
        self.icon = self.thumb  # compatibilidade
        lay.addSpacing(2)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setObjectName("InfoTitle")
        lay.addWidget(self.title)
        self.sub = QLabel()
        self.sub.setObjectName("Muted")
        self.sub.setWordWrap(True)
        lay.addWidget(self.sub)
        self.status = QLabel()
        self.status.setTextFormat(Qt.RichText)
        lay.addWidget(self.status)
        lay.addSpacing(2)
        self.b_connect = btn("Conectar", None, page.connect_selected)
        self.b_connect.setObjectName("Connect")
        self.b_connect.setIcon(icons.icon("play"))
        self.b_connect.setMinimumHeight(36)
        lay.addWidget(self.b_connect)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(6)
        for col in range(3):
            self.grid.setColumnStretch(col, 1)
        grid = self.grid

        def act(text, ico, slot, tip=None):
            from PySide6.QtWidgets import QSizePolicy
            b = tool(text, slot, tip, ico=ico)
            # já nasce dentro do painel: sem dono, o botão aparecia por um instante como janelinha solta ao abrir
            b.setParent(inner)
            b.hide()
            # botão quadrado: ícone em cima, texto embaixo
            b.setObjectName("SideAct")
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(18, 18))
            b.setFixedHeight(52)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            return b
        self.b_edit = act("Editar", "edit", page.edit_selected)
        self.b_dup = act("Duplicar", "copy", page.duplicate_selected)
        self.b_fav = act("Favoritar", "star", page.toggle_fav)
        self.b_wake = act("Ligar", "power", page.wake_selected, "Ligar o computador pela rede (Wake-on-LAN)")
        self.b_files = act("Arquivos", "folder", page.files_selected, "Transferir arquivos (SFTP)")
        self.b_save = act("Salvar", "plus", page.save_recent, "Salvar na lista")
        # excluir fica no menu do botão direito e na tecla Delete
        self.actions = (self.b_edit, self.b_dup, self.b_fav, self.b_wake, self.b_files, self.b_save)
        lay.addLayout(grid)
        lay.addSpacing(6)
        # detalhes e notas dentro de um cartão
        self.card = QFrame()
        self.card.setObjectName("SideCard")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(6)
        sec = QLabel("Detalhes")
        sec.setObjectName("Section")
        cl.addWidget(sec)
        self.kv = KeyVal()
        cl.addWidget(self.kv)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setObjectName("Muted")
        cl.addWidget(self.notes)
        lay.addWidget(self.card)
        lay.addStretch(1)
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(10, 0, 10, 0)
        el.setSpacing(8)
        el.addStretch(1)
        ic = QLabel()
        ic.setPixmap(icons.icon("monitor", theme.MUTED, 64).pixmap(64, 64))
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet("background: transparent;")
        el.addWidget(ic)
        et = QLabel("Nenhuma conexão selecionada")
        et.setObjectName("PlaceholderTitle")
        et.setAlignment(Qt.AlignCenter)
        et.setWordWrap(True)
        el.addWidget(et)
        es = QLabel("Escolha uma na lista para ver a prévia, os detalhes e as ações.")
        es.setObjectName("Muted")
        es.setAlignment(Qt.AlignCenter)
        es.setWordWrap(True)
        el.addWidget(es)
        el.addStretch(1)
        lay.addWidget(self.empty, 50)  # vazio: a mensagem fica no meio do painel
        self._shown_id = None
        self.show_conn(None)

    def _placeholder(self, c):
        """Sem miniatura ainda: ícone do protocolo e uma frase, em vez de um quadro preto vazio."""
        from PySide6.QtGui import QPixmap
        w, h = self.thumb.width() - 2, self.thumb.height() - 2
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.Antialiasing)
        ic = proto_pixmap(c.protocol, 56)
        q.setOpacity(0.85)
        q.drawPixmap(int((w - 56) / 2), int(h / 2 - 46), ic)
        q.setOpacity(1)
        q.setPen(QColor(theme.MUTED))
        f = QFont(self.font())
        q.setFont(f)
        q.drawText(QRect(10, int(h / 2 + 18), w - 20, 40), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                   "A prévia aparece depois da primeira conexão")
        q.end()
        return pm

    def show_conn(self, c, saved=True, has_pw=False):
        cid = c.id if c is not None else None
        if cid != getattr(self, "_shown_id", None):
            from .motion import crossfade
            crossfade(self, 150)
            self._shown_id = cid
        widgets = (self.thumb, self.title, self.sub, self.b_connect, self.card, self.kv, self.notes,
                   self.status)
        for w in widgets:
            w.setVisible(c is not None)
        for w in (self.b_edit, self.b_dup, self.b_fav):
            w.setVisible(c is not None and saved)  # conexão rápida: só salvar
        self.b_wake.setVisible(bool(c and c.wol_mac and saved))
        self.b_files.setVisible(bool(c and c.protocol == "SSH"))
        if c and c.protocol == "SSH":
            term = getattr(c, "ssh_open", "terminal") == "files"  # o Conectar já abre os arquivos
            self.b_files.setText("Terminal" if term else "Arquivos")
            self.b_files.setToolTip("Abrir um terminal SSH" if term else "Transferir arquivos (SFTP)")
        self.b_save.setVisible(c is not None and not saved)
        self._relayout()
        self.show_status(c)
        pm = thumbs.pixmap(c.id, 296, 176) if c and self.page.settings["thumbnails"] else None
        self.empty.setVisible(c is None)
        if c is None:
            return
        self.thumb.setPixmap(pm if pm is not None else self._placeholder(c))
        self.title.setText(c.title())
        found = getattr(c, "_found", None)
        if found is not None:
            self.sub.setText(f"Encontrado na rede · {c.host}" + (f" · {found.software()}" if found.banner else ""))
        else:
            self.sub.setText(("★ Favorita · " if c.favorite else "") + (c.group or "Sem grupo") +
                             ("" if saved else " · conexão rápida (não salva)"))
        self.b_fav.setText("Desfavoritar" if c.favorite else "Favoritar")
        kv = self.kv
        kv.set("Protocolo", c.protocol, PROTO_COLOR[c.protocol])
        kv.set("Servidor", c.host)
        kv.set("Porta", str(c.real_port()))
        kv.set("Usuário", c.user_at() or "—")
        kv.set("Segurança", security_summary(c), theme.ERROR if insecure(c) else None)
        if c.protocol == "RDP":
            kv.set("Tela", "ajustada à aba" if c.resolution == "auto" else c.resolution.replace("x", " × "))
            kv.set("Som", {"local": "neste computador", "remote": "no remoto", "off": "desligado"}[c.rdp_sound])
            kv.hide_row("Qualidade")
            kv.hide_row("Chave")
        elif c.protocol == "VNC":
            kv.set("Qualidade", {"best": "melhor (sem perdas)", "good": "boa (JPEG)", "poor": "rápida"}[c.vnc_quality]
                   + (" · só visualizar" if c.vnc_view_only else ""))
            for k in ("Tela", "Som", "Chave"):
                kv.hide_row(k)
        else:
            kv.set("Chave", c.ssh_key or "padrão do ssh")
            for k in ("Tela", "Som", "Qualidade"):
                kv.hide_row(k)
        if c.protocol == "SSH":
            kv.hide_row("Senha")
        else:
            kv.set("Senha", "guardada no chaveiro" if has_pw else "perguntar ao conectar")
        kv.set("Última conexão", when(c.last_used) + (f" · {c.use_count}×" if c.use_count else ""))
        self.notes.setText(c.notes)
        self.notes.setVisible(bool(c.notes))


    def _relayout(self):
        """Botões visíveis em linhas de três, do mesmo tamanho."""
        while self.grid.count():
            self.grid.takeAt(0)
        vis = [b for b in self.actions if not b.isHidden()]
        for i, b in enumerate(vis):
            self.grid.addWidget(b, i // 3, i % 3)

    def show_status(self, c):
        if c is None:
            return
        st = _found_status(c) or (self.page.monitor.get(c.id) if c.monitor else None)
        if st is None:
            text, color, extra, tip = ("Não verificado" if not c.monitor else "Verificando…"), theme.MUTED, "", ""
        else:
            color = monitor.COLOR[st.state]
            text = monitor.LABEL[st.state]
            ms = st.last if st.state != monitor.OFFLINE else None
            extra = (f" · {monitor.fmt_ms(ms)}" if ms is not None else "") + (" · pelo túnel" if st.via_tunnel else "")
            tip = f"{len(st.hist)} testes recentes, {st.loss()} sem resposta" if st.hist else ""
        import html
        grp = ""
        self.status.setText(f"<span style='color:{color}'>●</span>&nbsp;<span style='color:{color}'>{text}</span>"
                            f"<span style='color:{theme.MUTED}'>{html.escape(extra)}{grp}</span>")
        self.status.setToolTip(tip)


class PlaceDelegate(QStyledItemDelegate):
    """Itens da coluna da esquerda: títulos de seção em azul e a contagem alinhada à direita."""

    def paint(self, p, opt, idx):
        if idx.data(Qt.UserRole + 2) == "section":
            p.save()
            f = QFont(opt.font)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.MUTED))
            p.drawText(opt.rect.adjusted(10, 8, -8, 0), Qt.AlignLeft | Qt.AlignVCenter, idx.data())
            p.restore()
            return
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        o.rect = opt.rect
        o.rect.setLeft(opt.rect.left())
        o.text = ""
        w = opt.widget
        w.style().drawPrimitive(QStyle.PE_PanelItemViewItem, o, p, w)
        p.save()
        x = opt.rect.left() + 10
        if not o.icon.isNull():
            o.icon.paint(p, QRect(x, opt.rect.center().y() - 9, 18, 18))
            x += 27
        p.setPen(QColor(theme.TITLE))
        p.drawText(QRect(x, opt.rect.top(), opt.rect.right() - x - 34, opt.rect.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, idx.data())
        n = idx.data(Qt.UserRole + 1)
        if n is not None:
            p.setPen(QColor(theme.MUTED))
            p.drawText(opt.rect.adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, str(n))
        p.restore()


def _found_status(c):
    """Conexão encontrada na rede: status "online" com o tempo de resposta medido na busca."""
    f = getattr(c, "_found", None)
    if f is None:
        return None
    from types import SimpleNamespace
    return SimpleNamespace(state=monitor.ONLINE, last=f.ms, hist=[], via_tunnel=False, loss=lambda: 0)


def _status_of(page, c):
    fs = _found_status(c)
    if fs is not None:
        return fs.state, fs
    if not c.monitor:
        return "off", None
    st = page.monitor.get(c.id)
    return (st.state if st else monitor.CHECKING), st


class GridDelegate(QStyledItemDelegate):
    """Cartão da vista em ícones: miniatura (ou ícone do protocolo), nome e status colorido."""
    W, H, PH = 196, 168, 110  # tamanho mínimo; os cartões crescem para ocupar a largura toda
    MAXW = 300

    def __init__(self, page, view):
        super().__init__(view)
        self.page = page
        self.w, self.h, self.ph = self.W, self.H, self.PH

    def sizeHint(self, opt, idx):
        return QSize(self.w, self.h)

    def fit(self, avail, gap=10):
        """Distribui os cartões pela largura disponível (sem sobra vazia à direita). Devolve True se mudou."""
        cols = max(1, (avail + gap) // (self.W + gap))
        w = min(self.MAXW, max(self.W, avail // cols - gap))
        ph = max(self.PH, int((w - 16) * 0.6))
        if (w, ph) == (self.w, self.ph):
            return False
        self.w, self.ph = w, ph
        self.h = self.H - self.PH + ph
        return True

    def paint(self, p, opt, idx):
        view = self.parent()
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        o.text = ""
        o.icon = QIcon()
        view.style().drawPrimitive(QStyle.PE_PanelItemViewItem, o, p, view)
        c = self.page.store.get(idx.data(Qt.UserRole))
        if c is None:
            return
        r = opt.rect.adjusted(8, 8, -8, -6)
        prev = QRect(r.x(), r.y(), r.width(), self.ph)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        pm = thumbs.pixmap(c.id, prev.width(), prev.height()) if self.page.settings["thumbnails"] else None
        p.setPen(QColor(theme.BORDER))
        p.setBrush(QColor(theme.mix(theme.BG, "#000000", 0.55)) if pm else QColor(theme.PANEL_ALT))
        p.drawRoundedRect(QRectF(prev).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        if pm is not None:
            x = prev.x() + (prev.width() - pm.width()) // 2
            y = prev.y() + (prev.height() - pm.height()) // 2
            p.drawPixmap(x, y, pm)
            badge = proto_pixmap(c.protocol, 22)
            p.drawPixmap(prev.right() - 26, prev.bottom() - 26, badge)
        else:
            big = proto_pixmap(c.protocol, 52)
            p.drawPixmap(prev.center().x() - 26, prev.center().y() - 26, big)
        # nome
        f = QFont(opt.font)
        if c.id in self.page.open_ids():
            f.setBold(True)
        p.setFont(f)
        p.setPen(opt.palette.color(QPalette.Text))
        fm = QFontMetrics(f)
        tr = QRect(r.x(), prev.bottom() + 6, r.width(), fm.height())
        star = 14 if c.favorite else 0
        name = fm.elidedText(c.title(), Qt.ElideRight, tr.width() - (star + 4 if star else 0))
        tw = fm.horizontalAdvance(name) + (star + 4 if star else 0)
        x0 = tr.x() + (tr.width() - tw) // 2
        p.drawText(QRect(x0, tr.y(), tw, tr.height()), Qt.AlignLeft | Qt.AlignVCenter, name)
        if star:
            _star_icon().paint(p, QRect(x0 + tw - star, tr.center().y() - star // 2, star, star))
        # status
        state, st = _status_of(self.page, c)
        label = "não verificado" if state == "off" else monitor.LABEL[state]
        if st and st.last is not None and state in ("online", "unstable"):
            label += " · " + monitor.fmt_ms(st.last)
        f2 = QFont(opt.font)
        f2.setPointSizeF(max(7.5, f2.pointSizeF() * 0.9))
        p.setFont(f2)
        fm2 = QFontMetrics(f2)
        color = QColor(monitor.COLOR.get(state, theme.MUTED))
        tw = fm2.horizontalAdvance(label) + 14
        sx = r.x() + (r.width() - tw) // 2
        sy = tr.bottom() + 4
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QRectF(sx, sy + fm2.height() / 2 - 3.5, 7, 7))
        p.setPen(color if state != "off" else QColor(theme.MUTED))
        p.drawText(QRect(sx + 12, sy, tw, fm2.height()), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.restore()


class HomeTab(QWidget):
    """Aba "Conexões remotas": grupos, lista e painel lateral."""

    def eventFilter(self, obj, ev):
        if obj is self.tree.viewport() and ev.type() == QEvent.Resize:
            self.fit_columns()
        if hasattr(self, "grid") and obj is self.grid.viewport() and ev.type() == QEvent.Resize:
            if self.grid_delegate.fit(ev.size().width() - 2 * self.grid.spacing() - 4):
                d = self.grid_delegate
                self.grid.setGridSize(QSize(d.w + 10, d.h + 10))
        return super().eventFilter(obj, ev)

    def __init__(self, page):
        super().__init__()
        self.page = page
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        left = QWidget()
        left.setObjectName("GroupPane")
        left.setAttribute(Qt.WA_StyledBackground, True)
        left.setFixedWidth(210)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(6, 4, 6, 6)
        ll.setSpacing(0)
        self.groups = QListWidget()
        self.groups.setObjectName("Groups")
        self.groups.setItemDelegate(PlaceDelegate(self.groups))
        self.groups.setIconSize(QSize(16, 16))
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.groups.setFocusPolicy(Qt.NoFocus)
        ll.addWidget(self.groups, 1)
        # ferramentas no pé do painel, como no Dolphin/Configurações do Sistema
        self.tools = QListWidget()
        self.tools.setObjectName("Tools")
        self.tools.setItemDelegate(PlaceDelegate(self.tools))
        self.tools.setIconSize(QSize(16, 16))
        self.tools.setFocusPolicy(Qt.NoFocus)
        self.tools.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tools.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for key, ico, text in (("diag", "diag", "Diagnóstico"), ("settings", "settings", "Configurações")):
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, ("page", key))
            it.setIcon(icons.icon(ico))
            it.setSizeHint(QSize(0, 30))
            self.tools.addItem(it)
        self.tools.setFixedHeight(64)
        ll.addWidget(self.tools)
        from .motion import SlidingHighlight
        self._glide = (SlidingHighlight(self.groups), SlidingHighlight(self.tools))
        self.left = left
        lay.addWidget(left)
        self.pages = {}

        mid = QWidget()
        ml = QVBoxLayout(mid)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        head = QWidget()
        head.setObjectName("ListHead")
        head.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(12, 6, 8, 6)
        hl.setSpacing(10)
        head.setMinimumHeight(44)  # mesma altura de quando havia o campo Filtrar
        self.heading = QLabel("Todas as conexões")
        self.heading.setObjectName("ListTitle")
        hl.addWidget(self.heading)
        self.count = QLabel()
        self.count.setObjectName("Muted")
        hl.addWidget(self.count, 0, Qt.AlignVCenter)
        hl.addStretch(1)
        # abas da lista: as salvas (padrão ao abrir) e as encontradas na rede, separadas para não poluir
        self.mode = "saved"
        self.b_rescan = tool("Procurar de novo", page.discover, "Procurar de novo na rede local", ico="refresh")
        self.b_rescan.setVisible(False)
        hl.addWidget(self.b_rescan)
        self.mode_box = QWidget()
        self.mode_box.setObjectName("ModeTabs")
        mb = QHBoxLayout(self.mode_box)
        mb.setContentsMargins(0, 0, 0, 0)
        mb.setSpacing(2)
        self.b_saved = tool("Salvas", lambda: self.set_mode("saved"), "Conexões salvas e recentes", True, ico="all")
        self.b_net = tool("Na rede", lambda: self.set_mode("net"),
                          "Computadores com SSH, RDP ou VNC encontrados na rede local", True, ico="network")
        self.b_saved.setChecked(True)
        mb.addWidget(self.b_saved)
        mb.addWidget(self.b_net)
        hl.addWidget(self.mode_box)
        self.mode_box.setVisible(page.settings["discovery"])
        ml.addWidget(head)
        from .motion import FadeStack
        self.stack = FadeStack(slide=0)
        self.tree = QTreeWidget()
        self.tree.setObjectName("ConnList")
        self.tree.setHeaderLabels(COLS)
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setIconSize(QSize(22, 22))
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        h = self.tree.header()
        # Colunas sempre cabem na lista (sem rolagem lateral) e todas são ajustáveis com o mouse: a borda
        # arrastada segue o mouse e as colunas à direita cedem o espaço; a última fica com a sobra. Ao mudar
        # o tamanho da janela, as larguras escolhidas são reescaladas na mesma proporção.
        h.setStretchLastSection(True)
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setSectionsMovable(False)  # arrastar perto da divisória trocava as colunas de lugar sem querer
        h.setMinimumSectionSize(COL_MIN)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._fitting = False
        saved = {int(k): int(v) for k, v in dict(page.settings["column_widths"]).items()
                 if str(k).isdigit() and 0 <= int(k) < len(COLS) and int(v) > 0}
        self._basis = saved or None  # larguras escolhidas pelo usuário (a proporção é mantida)
        for i, wdt in COL_DEFAULT.items():
            self.tree.setColumnWidth(i, wdt)
        self._cols_timer = QTimer(self)
        self._cols_timer.setSingleShot(True)
        self._cols_timer.setInterval(600)
        self._cols_timer.timeout.connect(self._save_cols)
        h.sectionResized.connect(self._col_resized)
        h.sectionHandleDoubleClicked.connect(lambda i: self.tree.resizeColumnToContents(i))
        self.tree.viewport().installEventFilter(self)
        # o protocolo já aparece no ícone do nome; dá para mostrar de volta pelo clique direito no cabeçalho
        h.setContextMenuPolicy(Qt.CustomContextMenu)
        h.customContextMenuRequested.connect(self._header_menu)
        for col in page.settings["hidden_columns"]:
            if 0 < col < len(COLS):
                self.tree.setColumnHidden(col, True)
        # as colunas são encaixadas na largura da lista; a rolagem só aparece se nem no mínimo couberem
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tree.setTextElideMode(Qt.ElideRight)
        self.badges = BadgeDelegate(self.tree)
        self.tree.setItemDelegateForColumn(C_STATUS, self.badges)
        self.names = NameDelegate(self.tree)
        self.tree.setItemDelegateForColumn(0, self.names)
        # Delete apaga a conexão selecionada (o botão saiu da barra)
        from PySide6.QtGui import QKeySequence, QShortcut
        for view in (self.tree, self.grid if hasattr(self, "grid") else None):
            if view is not None:
                QShortcut(QKeySequence.Delete, view, page.delete_selected, context=Qt.WidgetShortcut)
        self.colored = ColorDelegate(self.tree)
        for col in (C_RESP, C_PROTO):
            self.tree.setItemDelegateForColumn(col, self.colored)
        self.stack.addWidget(self.tree)
        # vista em cartões (miniatura da última imagem de cada computador)
        self.grid = QListWidget()
        self.grid.setObjectName("ConnGrid")
        from PySide6.QtWidgets import QListView
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setSpacing(6)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid_delegate = GridDelegate(page, self.grid)
        self.grid.setItemDelegate(self.grid_delegate)
        self.grid.setGridSize(QSize(GridDelegate.W + 10, GridDelegate.H + 10))
        self.grid.viewport().installEventFilter(self)
        self.grid_by_id = {}
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence.Delete, self.grid, page.delete_selected, context=Qt.WidgetShortcut)
        self.stack.addWidget(self.grid)
        self.net_empty = QWidget()
        nl = QVBoxLayout(self.net_empty)
        nl.addStretch(1)
        nic = QLabel()
        nic.setPixmap(icons.icon("network").pixmap(72, 72))
        nic.setAlignment(Qt.AlignCenter)
        nl.addWidget(nic)
        self.net_title = QLabel("Procurando na rede…")
        self.net_title.setObjectName("ListTitle")
        self.net_title.setAlignment(Qt.AlignCenter)
        nl.addWidget(self.net_title)
        self.net_sub = QLabel("")
        self.net_sub.setObjectName("Muted")
        self.net_sub.setAlignment(Qt.AlignCenter)
        self.net_sub.setWordWrap(True)
        nl.addWidget(self.net_sub)
        nl.addStretch(2)
        self.stack.addWidget(self.net_empty)
        self.view = page.settings["view_mode"] if page.settings["view_mode"] in ("icons", "details") else "details"
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch(1)
        ic = QLabel()
        ic.setPixmap(icons.icon("all").pixmap(96, 96))
        ic.setAlignment(Qt.AlignCenter)
        el.addWidget(ic)
        t = QLabel("Nenhuma conexão salva ainda")
        t.setObjectName("ListTitle")
        t.setAlignment(Qt.AlignCenter)
        el.addWidget(t)
        s = QLabel("Digite um endereço em “Conectar a” para conectar agora, crie uma conexão ou traga as do Remmina.")
        s.setObjectName("Muted")
        s.setAlignment(Qt.AlignCenter)
        s.setWordWrap(True)
        el.addWidget(s)
        row = QHBoxLayout()
        row.addStretch(1)
        b1 = btn("Nova conexão…", "primary", page.new_connection)
        b1.setIcon(icons.icon("plus"))
        b2 = btn("Importar do Remmina…", None, page.import_remmina)
        b2.setIcon(icons.icon("import"))
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        el.addSpacing(10)
        el.addLayout(row)
        el.addStretch(2)
        self.stack.addWidget(self.empty)
        ml.addWidget(self.stack)
        # o centro mostra a lista ou uma página (Diagnóstico, Configurações)
        from .motion import FadeStack
        self.center = FadeStack()
        self.center.addWidget(mid)
        self.listpage = mid
        lay.addWidget(self.center, 1)
        self.side = SidePanel(page)
        lay.addWidget(self.side)
        left.setVisible(page.settings["places_panel"])

        self.groups.currentRowChanged.connect(lambda _: self._place_changed())
        self.tools.itemClicked.connect(lambda it: self.show_page(it.data(Qt.UserRole)[1]))
        self.grid.currentItemChanged.connect(lambda cur, _p: self._grid_pick(cur))
        self.grid.itemDoubleClicked.connect(lambda *_: self.page.connect_selected())
        self.grid.customContextMenuRequested.connect(self.page.context_menu)
        self.groups.setContextMenuPolicy(Qt.CustomContextMenu)
        self.groups.customContextMenuRequested.connect(self.page.group_menu)
        self.groups.setToolTip("Clique com o botão direito para conectar o grupo inteiro")
        self.tree.currentItemChanged.connect(lambda *_: self.page.selection_changed())
        self.tree.itemDoubleClicked.connect(lambda *_: self.page.connect_selected())
        self.tree.customContextMenuRequested.connect(self.page.context_menu)

    # ---------------------------------------------------- páginas (Diagnóstico, Configurações) no centro
    page_shown = Signal(str)

    def add_page(self, key, widget):
        self.pages[key] = widget
        self.center.addWidget(widget)

    def show_page(self, key):
        if key in self.pages:
            self.center.setCurrentWidget(self.pages[key])
            self.side.setVisible(False)
            # Configurações em tela cheia: só o menu delas à esquerda (volta pelo "Voltar" da barra)
            self.left.setVisible(key != "settings" and self.page.settings["places_panel"])
            self.groups.blockSignals(True)
            self.groups.clearSelection()
            self.groups.setCurrentRow(-1)
            self.groups.blockSignals(False)
            for i in range(self.tools.count()):
                self.tools.item(i).setSelected(self.tools.item(i).data(Qt.UserRole)[1] == key)
            self.page_shown.emit(key)
        else:
            self.tools.clearSelection()
            self.left.setVisible(self.page.settings["places_panel"])
            self.center.setCurrentWidget(self.listpage)
            self.side.setVisible(self.page.settings["info_panel"])
            if self.groups.currentRow() < 0:
                self.select_place(getattr(self, "_list_key", ("all", None)))
            self.page_shown.emit("connections")

    def current_page(self):
        w = self.center.currentWidget()
        return next((k for k, v in self.pages.items() if v is w), "connections")

    def _place_changed(self):
        if self.groups.currentRow() < 0:
            return
        if self.center.currentWidget() is not self.listpage:
            self.show_page("connections")
        it = self.groups.currentItem()
        if it is not None and it.data(Qt.UserRole):
            self._list_key = it.data(Qt.UserRole)
        if self.mode != "saved":
            self.set_mode("saved")
            return
        self.refill()

    def set_mode(self, mode):
        """Aba da lista: "saved" (salvas, o padrão) ou "net" (encontradas na rede)."""
        if mode == "net" and not self.page.settings["discovery"]:
            mode = "saved"
        self.b_saved.setChecked(mode == "saved")
        self.b_net.setChecked(mode == "net")
        self.b_rescan.setVisible(mode == "net")
        if mode == self.mode:
            return
        self.mode = mode
        # na aba "Na rede" a lateral fica sem seleção (clicar num lugar volta para as salvas) e somem as
        # colunas que lá ficariam vazias (usuário, grupo, última conexão)
        for col in (5, 6, C_LAST):
            self.tree.setColumnHidden(col, mode == "net" or col in self.page.settings["hidden_columns"])
        self.groups.blockSignals(True)
        if mode == "net":
            self.groups.setCurrentRow(-1)
        else:
            self.select_place(getattr(self, "_list_key", ("all", None)))
        self.groups.blockSignals(False)
        if mode == "net":
            self.page.discover(stale_only=True)
        self.fit_columns()
        self.refill()

    def set_net_count(self, n, busy=False):
        self.b_net.setText(f"Na rede ({n})" if n else "Na rede")
        self.b_rescan.setEnabled(not busy)
        self.b_rescan.setText("Procurando…" if busy else "Procurar de novo")

    def set_problems(self, n):
        it = self.tools.item(0)
        it.setData(Qt.UserRole + 1, n or None)
        it.setIcon(QIcon.fromTheme("dialog-warning") if n else icons.icon("diag"))

    def toggle_places(self, on):
        self.left.setVisible(on and self.current_page() != "settings")

    def toggle_info(self, on):
        self.side.setVisible(on and self.center.currentWidget() is self.listpage)

    # ---------------------------------------------------- lista ou cartões
    def set_view(self, mode):
        self.view = mode
        st = self.page.settings
        if st["view_mode"] != mode:
            st["view_mode"] = mode
            st.save()
        self.page.v_icons.setChecked(mode == "icons")
        self.page.v_list.setChecked(mode == "details")
        self._show_list_widget()
        self._sync_grid_selection()

    def _show_list_widget(self):
        st = self.page.store
        if self.mode == "net":
            if not st.discovered:
                busy = self.page.discovering
                self.net_title.setText("Procurando na rede…" if busy else "Nenhum computador encontrado")
                nets = ", ".join(str(n) for _, _, n in getattr(self.page, "_nets", []))
                self.net_sub.setText(
                    ("Testando SSH, RDP e VNC nos computadores de " + nets if nets else
                     "Testando SSH, RDP e VNC nos computadores da rede local") + "." if busy else
                    "Nenhum computador da rede local" + (f" ({nets})" if nets else "") +
                    " respondeu em SSH (22), RDP (3389) ou VNC (5900/5901). Os que já estão salvos não aparecem aqui.")
                self.stack.setCurrentWidget(self.net_empty)
            else:
                self.stack.setCurrentWidget(self.grid if self.view == "icons" else self.tree)
            return
        if not st.items and not st.recent:
            self.stack.setCurrentWidget(self.empty)
        else:
            self.stack.setCurrentWidget(self.grid if self.view == "icons" else self.tree)

    def _grid_pick(self, it):
        if it is None:
            return
        t = getattr(self, "by_id", {}).get(it.data(Qt.UserRole))
        if t is not None and self.tree.currentItem() is not t:
            self.tree.setCurrentItem(t)

    def _sync_grid_selection(self):
        c = self.page.selected()
        g = self.grid_by_id.get(c.id) if c else None
        if g is not None and self.grid.currentItem() is not g:
            self.grid.blockSignals(True)
            self.grid.setCurrentItem(g)
            self.grid.blockSignals(False)

    def fill_groups(self):
        st = self.page.store
        cur = self.groups.currentItem().data(Qt.UserRole) if self.groups.currentItem() else ("all", None)
        self.groups.blockSignals(True)
        self.groups.clear()
        sections = [
            ("Conexões", [(("all", None), "Todas", len(st.items), icons.icon("all")),
                          (("fav", None), "Favoritas", sum(1 for c in st.items if c.favorite), icons.icon("star")),
                          (("recent", None), "Recentes", len(self._recent_list()), icons.icon("recent"))]),
            ("Grupos", [(("group", g), g, sum(1 for c in st.items if c.group == g), icons.icon("group"))
                        for g in st.groups()]),
            ("Protocolos", [(("proto", p), p, sum(1 for c in st.items if c.protocol == p), proto_icon(p))
                            for p in PROTOCOLS if any(c.protocol == p for c in st.items)]),
        ]
        sel = None
        for title, entries in sections:
            if not entries:
                continue
            h = QListWidgetItem(title)
            h.setFlags(Qt.NoItemFlags)
            h.setData(Qt.UserRole + 2, "section")
            h.setSizeHint(QSize(0, 32))
            self.groups.addItem(h)
            for key, text, n, ico in entries:
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, key)
                it.setData(Qt.UserRole + 1, n)
                it.setSizeHint(QSize(0, 30))
                if ico is not None:
                    it.setIcon(ico)
                self.groups.addItem(it)
                if key == cur or (sel is None and key == ("all", None)):
                    sel = it
        self.groups.setCurrentItem(sel)
        self.groups.blockSignals(False)

    def select_place(self, key):
        for i in range(self.groups.count()):
            if self.groups.item(i).data(Qt.UserRole) == key:
                self.groups.setCurrentRow(i)
                return

    def _header_menu(self, pos):
        m = QMenu(self)
        for i, name in enumerate(COLS):
            if i == 0:
                continue
            a = m.addAction(name.capitalize())
            a.setCheckable(True)
            a.setChecked(not self.tree.isColumnHidden(i))
            a.toggled.connect(lambda on, i=i: self._toggle_col(i, on))
        m.addSeparator()
        m.addAction(QIcon.fromTheme("view-refresh"), "Larguras automáticas das colunas", self.reset_columns)
        m.exec(self.tree.header().mapToGlobal(pos))

    def _toggle_col(self, i, on):
        self.tree.setColumnHidden(i, not on)
        st = self.page.settings
        st["hidden_columns"] = [c for c in range(1, len(COLS)) if self.tree.isColumnHidden(c)]
        st.save()
        if self._basis is not None and on and i not in self._basis:
            self._basis[i] = COL_DEFAULT[i]
        self.fit_columns()

    def _visible(self):
        return [i for i in range(len(COLS)) if not self.tree.isColumnHidden(i)]

    def _set_widths(self, widths):
        vis = self._visible()
        if vis:
            # a última coluna estica para ocupar a sobra, mas o Qt nunca a encolhe abaixo do tamanho que ela
            # já teve: fixa o mínimo dela para que ceda espaço quando as outras crescem
            widths = dict(widths)
            widths[vis[-1]] = col_min(vis[-1])
        self._fitting = True
        try:
            for i, w in widths.items():
                if self.tree.header().sectionSize(i) != w:
                    self.tree.setColumnWidth(i, w)
        finally:
            self._fitting = False

    @staticmethod
    def _squeeze(widths, order, need):
        """Tira `need` px das colunas na ordem dada, sem passar do mínimo de cada uma. Devolve o que faltou."""
        for c in order:
            if need <= 0:
                break
            cut = min(need, widths[c] - col_min(c))
            if cut > 0:
                widths[c] -= cut
                need -= cut
        return need

    def fit_columns(self):
        """Encaixa as colunas na largura da lista: com larguras escolhidas, reescala na mesma proporção;
        sem elas, o Nome fica com o espaço que sobra."""
        vis = self._visible()
        if len(vis) < 2:
            return
        cols, last = vis[:-1], vis[-1]
        avail = self.tree.viewport().width()
        if avail < 100:
            return
        h = self.tree.header()
        if self._basis:
            base = {c: self._basis.get(c, COL_DEFAULT[c]) for c in vis}
            f = avail / max(1, sum(base.values()))
            widths = {c: max(col_min(c), round(base[c] * f)) for c in cols}
        else:
            widths = {c: h.sectionSize(c) if c else 0 for c in cols}
            for c in cols[1:]:
                widths[c] = COL_DEFAULT[c]
            widths[0] = max(col_min(0), avail - sum(widths[c] for c in cols[1:]) - COL_DEFAULT[last])
        need = sum(widths.values()) + col_min(last) - avail
        if need > 0:  # janela estreita: aperta da direita para a esquerda, o Nome por último
            self._squeeze(widths, list(reversed(cols[1:])) + [0], need)
        self._set_widths(widths)

    def _col_resized(self, i, old, new):
        if self._fitting or not self.tree.isVisible() or not self.tree.header().underMouse():
            return
        vis = self._visible()
        if i not in vis or i == vis[-1]:
            return
        h = self.tree.header()
        cols, last = vis[:-1], vis[-1]
        widths = {c: h.sectionSize(c) for c in cols}
        need = sum(widths.values()) + col_min(last) - self.tree.viewport().width()
        if need > 0:
            # a borda segue o mouse: as colunas à direita cedem espaço; sem espaço, a coluna para de crescer
            left = self._squeeze(widths, list(reversed([c for c in cols if c > i])), need)
            if left > 0:
                widths[i] = max(col_min(i), widths[i] - left)
            self._set_widths(widths)
        self._basis = {**(self._basis or {}), **{c: h.sectionSize(c) for c in vis}}
        self._cols_timer.start()

    def _save_cols(self):
        st = self.page.settings
        st["column_widths"] = {str(c): w for c, w in (self._basis or {}).items()}
        st.save()

    def reset_columns(self):
        st = self.page.settings
        st["column_widths"] = {}
        st.save()
        self._basis = None
        self.fit_columns()

    def mark_open(self, cid, state):
        """Só atualiza o indicador de sessão aberta daquela linha."""
        it = getattr(self, "by_id", {}).get(cid)
        if it is not None:
            self._open_mark(it, state)

    @staticmethod
    def _open_mark(it, state):
        """Conexão aberta numa aba: nome em negrito (verde se conectada)."""
        f = it.font(0)
        active = state in ("connected", "connecting", "external")
        f.setBold(active)
        it.setFont(0, f)
        if active:
            it.setForeground(0, theme_color(theme.GREEN if state == "connected" else theme.WARN))
            it.setToolTip(0, "Aberta em uma aba")
        else:
            it.setData(0, Qt.ForegroundRole, None)

    def conns_for(self, key):
        st = self.page.store
        if key[0] == "recent":
            return self._recent_list()
        items = list(st.items)
        if key[0] == "fav":
            return [c for c in items if c.favorite]
        if key[0] == "proto":
            return [c for c in items if c.protocol == key[1]]
        if key[0] == "group":
            return [c for c in items if c.group == key[1]]
        return items

    def set_status(self, it, c):
        fs = _found_status(c)
        if fs is not None:
            it.setData(C_STATUS, Qt.UserRole, fs.state)
            it.setText(C_STATUS, "Na rede")
            it.setText(C_RESP, monitor.fmt_ms(fs.last))
            it.setForeground(C_RESP, theme_color(monitor.COLOR[fs.state]))
            it.keys[C_STATUS] = STATUS_RANK[fs.state]
            it.keys[C_RESP] = fs.last
            return
        if not c.monitor:
            it.setData(C_STATUS, Qt.UserRole, "off")
            it.setText(C_STATUS, "Não verificar")
            it.setText(C_RESP, "")
            it.keys[C_STATUS] = STATUS_RANK["off"]
            it.keys[C_RESP] = 1e9
            return
        st = self.page.monitor.get(c.id)
        state = st.state if st else monitor.CHECKING
        it.setData(C_STATUS, Qt.UserRole, state)
        it.setText(C_STATUS, monitor.LABEL[state])
        ms = st.last if st and st.state != monitor.OFFLINE else None
        it.setText(C_RESP, monitor.fmt_ms(ms) if ms is not None else "—")
        it.setForeground(C_RESP, theme_color(monitor.COLOR[state] if ms is not None else theme.MUTED))
        it.keys[C_STATUS] = STATUS_RANK[state]
        it.keys[C_RESP] = ms if ms is not None else 1e9
        if st and st.hist:
            tip = (f"{len(st.hist)} testes recentes · {st.loss()} sem resposta"
                   + (" · testado pelo servidor do túnel" if st.via_tunnel else ""))
            it.setToolTip(C_STATUS, tip)
            it.setToolTip(C_RESP, tip)

    def update_status(self, cid):
        """Atualiza só a linha que mudou (sem recriar a lista)."""
        g = self.grid_by_id.get(cid)
        if g is not None and self.grid.isVisible():
            self.grid.update(self.grid.indexFromItem(g))
        it = getattr(self, "by_id", {}).get(cid)
        c = self.page.store.get(cid)
        if it is None or c is None:
            return
        old = it.text(C_STATUS)
        self.set_status(it, c)
        if it.text(C_STATUS) != old and self.tree.sortColumn() in (C_STATUS, C_RESP):
            self.tree.sortItems(C_STATUS, self.tree.header().sortIndicatorOrder())

    def _recent_list(self):
        st = self.page.store
        saved = sorted([c for c in st.items if c.last_used], key=lambda c: -c.last_used)
        return sorted(saved + st.recent, key=lambda c: -c.last_used)[:20]

    def refill(self, select_id=None):
        st = self.page.store
        cur = self.page.selected()
        select_id = select_id or (cur.id if cur else None)
        key = (self.groups.currentItem().data(Qt.UserRole) if self.groups.currentItem() else None) or \
            getattr(self, "_list_key", ("all", None))  # na aba "Na rede" a lateral fica sem seleção
        net = self.mode == "net"
        if net:
            items = list(st.discovered)
        elif key[0] == "recent":
            items = self._recent_list()
        else:
            items = list(st.items)
            if key[0] == "fav":
                items = [c for c in items if c.favorite]
            elif key[0] == "proto":
                items = [c for c in items if c.protocol == key[1]]
            elif key[0] == "group":
                items = [c for c in items if c.group == key[1]]
        titles = {"all": "Todas as conexões", "fav": "Favoritas", "recent": "Recentes"}
        if net:
            self.heading.setText("Encontradas na rede")
            self.count.setText("procurando…" if self.page.discovering else
                               f"{len(items)} {'serviço' if len(items) == 1 else 'serviços'}")
        else:
            self.heading.setText(titles.get(key[0]) or
                                 (f"Grupo {key[1]}" if key[0] == "group" else f"Conexões {key[1]}"))
            self.count.setText(f"{len(items)} {'conexão' if len(items) == 1 else 'conexões'}")
        self.tree.setSortingEnabled(False)
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        self.by_id = {}
        open_ids = self.page.open_ids()
        saved_ids = {x.id for x in st.items}  # evita varrer a lista inteira para cada linha
        by_conn = {c.id: c for c in items}
        target = None
        rows = []
        for c in items:
            it = ConnItem([c.title(), "", "", c.protocol, c.address(),
                           c.user_at() or "—", c.group or "—", when(c.last_used)])
            it.fav = c.favorite
            it.setData(0, Qt.UserRole + 5, c.favorite)
            it.keys = [c.title().lower(), 9, 1e9, c.protocol, c.address().lower(), c.user_at().lower(),
                       (c.group or "").lower(), -c.last_used]
            it.setIcon(0, proto_icon(c.protocol))
            it.setData(0, Qt.UserRole, c.id)
            it.setForeground(C_PROTO, theme_color(PROTO_COLOR[c.protocol]))
            tip = thumbs.tooltip(c.id)
            found = getattr(c, "_found", None)
            if found is not None:
                it.setText(C_LAST, "—")
                tip = f"Encontrado na rede: {c.protocol} em {c.address()}" + (f"<br>{found.software()}" if found.banner else "")
            elif c.id not in saved_ids:
                it.setForeground(0, theme_color(theme.MUTED))
                tip = "Conexão rápida (não salva)" + (("<br>" + tip) if tip else "")
            if tip:
                it.setToolTip(0, tip)
            if c.id in open_ids:
                self._open_mark(it, open_ids[c.id])
            self.by_id[c.id] = it
            self.set_status(it, c)
            rows.append(it)
            if c.id == select_id:
                target = it
        self.tree.addTopLevelItems(rows)
        self.tree.setUpdatesEnabled(True)
        if key[0] == "recent" and not net:
            for i in range(self.tree.topLevelItemCount()):
                self.tree.topLevelItem(i).fav = False
            self.tree.setSortingEnabled(True)
            self.tree.sortItems(C_LAST, Qt.AscendingOrder)
        else:
            self.tree.setSortingEnabled(True)
        # cartões na mesma ordem da lista
        from PySide6.QtWidgets import QListWidgetItem as _LI
        self.grid.blockSignals(True)
        self.grid.clear()
        self.grid_by_id = {}
        for i in range(self.tree.topLevelItemCount()):
            cid = self.tree.topLevelItem(i).data(0, Qt.UserRole)
            cc = by_conn.get(cid)
            g = _LI()
            g.setData(Qt.UserRole, cid)
            g.setToolTip(f"{cc.protocol} · {cc.address()}" if cc else "")
            self.grid.addItem(g)
            self.grid_by_id[cid] = g
        self.grid.blockSignals(False)
        self._show_list_widget()
        if target is None and self.tree.topLevelItemCount():
            target = self.tree.topLevelItem(0)
        self.tree.setCurrentItem(target)
        self._sync_grid_selection()
        self.page.selection_changed()


class BadgeDelegate(QStyledItemDelegate):
    """Status como etiqueta colorida (verde/amarelo/vermelho), visível também na linha selecionada."""

    def paint(self, p, opt, idx):
        from PySide6.QtWidgets import QStyle
        from PySide6.QtWidgets import QStyleOptionViewItem
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        o.text = ""
        # fundo da linha (alternado, hover, seleção) como nas outras colunas
        self.parent().style().drawControl(QStyle.CE_ItemViewItem, o, p, self.parent())
        state = idx.data(Qt.UserRole) or "checking"
        text = idx.data(Qt.DisplayRole) or ""
        r = opt.rect.adjusted(6, 0, -4, 0)
        pm = self._badge(state, text, opt.font, min(22, r.height() - 6), p.device().devicePixelRatioF())
        dpr = pm.devicePixelRatioF()
        w, h = min(r.width(), pm.width() / dpr), pm.height() / dpr
        p.drawPixmap(QRectF(r.x(), r.y() + (r.height() - h) / 2, w, h), pm,
                     QRectF(0, 0, w * dpr, pm.height()))

    _cache = {}

    def _badge(self, state, text, font, h, dpr):
        """A etiqueta é desenhada uma vez e reaproveitada (redimensionar a janela repinta todas as linhas)."""
        from PySide6.QtGui import QColor, QFontMetrics, QPixmap
        color_hex = monitor.COLOR.get(state, theme.MUTED)
        key = (state, text, font.toString(), h, dpr, color_hex)
        pm = self._cache.get(key)
        if pm is not None:
            return pm
        if len(self._cache) > 200:
            self._cache.clear()
        f = QFont(font)
        f.setBold(True)
        f.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        w = QFontMetrics(f).horizontalAdvance(text) + 28
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(Qt.NoPen)
        color = QColor(color_hex)
        bg = QColor(color)
        bg.setAlphaF(0.16)
        box = QRectF(0, 0, w, h)
        q.setBrush(bg)
        q.drawRoundedRect(box, h / 2, h / 2)
        q.setBrush(color)
        q.drawEllipse(QRectF(8, h / 2 - 3.5, 7, 7))
        q.setFont(f)
        q.setPen(color)
        q.drawText(box.adjusted(20, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
        q.end()
        self._cache[key] = pm
        return pm


class NameDelegate(QStyledItemDelegate):
    """Nome com o ícone do protocolo e uma estrela amarela no fim quando é favorita (antes era um "★" no texto)."""

    def initStyleOption(self, opt, idx):
        super().initStyleOption(opt, idx)
        fg = idx.data(Qt.ForegroundRole)
        if fg is not None:
            from PySide6.QtGui import QPalette
            c = fg.color() if hasattr(fg, "color") else fg
            for role in (QPalette.Text, QPalette.HighlightedText):
                opt.palette.setColor(role, c)

    def paint(self, p, opt, idx):
        fav = bool(idx.data(Qt.UserRole + 5))
        if not fav:
            return super().paint(p, opt, idx)
        from PySide6.QtWidgets import QStyleOptionViewItem
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        star = 14
        style = o.widget.style() if o.widget else QApplication.style()
        from PySide6.QtWidgets import QStyle
        # a célula é pintada inteira (fundo da seleção sem falhas); só o texto encolhe para caber a estrela
        text_r = style.subElementRect(QStyle.SE_ItemViewItemText, o, o.widget)
        fm = QFontMetrics(o.font)
        room = max(0, text_r.width() - star - 10)
        o.text = fm.elidedText(o.text, Qt.ElideRight, room)
        style.drawControl(QStyle.CE_ItemViewItem, o, p, o.widget)
        w = fm.horizontalAdvance(o.text)
        x = text_r.left() + w + 6
        _star_icon().paint(p, QRect(x, opt.rect.center().y() - star // 2, star, star))


def _star_icon():
    global _STAR
    try:
        return _STAR
    except NameError:
        pass
    from PySide6.QtGui import QPixmap
    pm = QPixmap(28, 28)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.Antialiasing)
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF
    import math
    pts = [QPointF(7 + (6.4 if i % 2 == 0 else 2.7) * math.sin(i * math.pi / 5),
                   7.4 - (6.4 if i % 2 == 0 else 2.7) * math.cos(i * math.pi / 5)) for i in range(10)]
    q.setPen(Qt.NoPen)
    q.setBrush(QColor("#fdbc4b"))  # amarelo do Breeze
    q.drawPolygon(QPolygonF(pts))
    q.end()
    _STAR = QIcon(pm)
    return _STAR


class ColorDelegate(QStyledItemDelegate):
    """Mantém a cor do texto (protocolo, tempo de resposta) mesmo com a linha selecionada."""

    def initStyleOption(self, opt, idx):
        super().initStyleOption(opt, idx)
        fg = idx.data(Qt.ForegroundRole)
        if fg is not None:
            from PySide6.QtGui import QPalette
            c = fg.color() if hasattr(fg, "color") else fg
            for role in (QPalette.Text, QPalette.HighlightedText):
                opt.palette.setColor(role, c)

    def paint(self, p, opt, idx):
        from PySide6.QtWidgets import QStyleOptionViewItem
        o = QStyleOptionViewItem(opt)
        self.initStyleOption(o, idx)
        fg = idx.data(Qt.ForegroundRole)
        if fg is None:
            return super().paint(p, opt, idx)
        from PySide6.QtWidgets import QStyle
        view = self.parent()
        bg = QStyleOptionViewItem(o)
        bg.text = ""
        bg.icon = __import__("PySide6.QtGui", fromlist=["QIcon"]).QIcon()
        view.style().drawControl(QStyle.CE_ItemViewItem, bg, p, view)
        text_rect = o.rect.adjusted(8, 0, -4, 0)
        if not o.icon.isNull():
            ir = QRectF(o.rect.x() + 6, o.rect.center().y() - 8, 16, 16).toRect()
            o.icon.paint(p, ir)
            text_rect.setLeft(text_rect.left() + 20)
        p.save()
        p.setPen(fg.color() if hasattr(fg, "color") else fg)
        p.setFont(o.font)
        p.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft,
                   o.fontMetrics.elidedText(o.text, Qt.ElideRight, text_rect.width()))
        p.restore()


class ConnItem(QTreeWidgetItem):
    """Favoritas sempre no topo; ordena pelo texto sem a estrela e a última conexão pela data."""
    fav = False
    keys = ()

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        asc = (self.treeWidget().header().sortIndicatorOrder() == Qt.AscendingOrder) if self.treeWidget() else True
        if self.fav != other.fav:
            return self.fav if asc else other.fav
        try:
            return self.keys[col] < other.keys[col]
        except (IndexError, TypeError):
            return super().__lt__(other)


def theme_color(c):
    from PySide6.QtGui import QBrush, QColor
    return QBrush(QColor(c))


class FloatBar(QWidget):
    """Barrinha no topo da tela cheia (aparece ao levar o mouse até o topo): troca de sessão, monitor,
    latência e as ações da sessão."""

    def __init__(self, page):
        super().__init__(page.window())
        self.page = page
        self.setObjectName("FloatBar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        # janela X própria: sem isso a janela embutida do FreeRDP/xterm fica por cima da barra e "come" os cliques
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 8, 6)
        lay.setSpacing(2)
        win = page.window()
        # sessão atual: ícone + nome; o clique abre a lista para trocar de sessão
        self.b_sess = QToolButton()
        self.b_sess.setObjectName("FsSession")
        self.b_sess.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.b_sess.setIconSize(QSize(20, 20))
        self.b_sess.setPopupMode(QToolButton.InstantPopup)
        self.b_sess.setMenu(QMenu(win))
        self.b_sess.menu().aboutToShow.connect(self._fill_sessions)
        self.b_sess.setToolTip("Trocar de sessão sem sair da tela cheia")
        self.b_sess.setCursor(Qt.PointingHandCursor)
        lay.addWidget(self.b_sess)
        self.lat = QLabel()
        self.lat.setToolTip("Tempo de resposta do computador remoto")
        lay.addWidget(self.lat)
        # clicar, segurar e arrastar a barra (o fundo, o nome da sessão ou a latência) sai da tela cheia,
        # como arrastar a barra de título de uma janela maximizada no Windows
        self._press = None
        self.b_sess.installEventFilter(self)
        self.lat.installEventFilter(self)
        lay.addWidget(self._sep())

        def ib(ico, tip, slot=None, checkable=False, color=None):
            b = QToolButton()
            b.setObjectName("FsBtn")
            b.setIcon(icons.icon(ico, color, 16))
            b.setIconSize(QSize(16, 16))
            b.setFixedSize(34, 32)
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setCursor(Qt.PointingHandCursor)
            if slot:
                b.clicked.connect(slot)
            lay.addWidget(b)
            return b
        self.b_scale = ib("scale", "Escala: ajustar a imagem à tela", self._scale, True)
        self.b_res = ib("monitor", "Resolução da sessão RDP (reconecta)")
        self.b_res.clicked.connect(self._res_menu)
        self.b_grab = ib("keyboard", "Capturar o teclado (atalhos vão para o computador remoto)", self._grab, True)
        self.b_cad = ib("keys", "Enviar Ctrl+Alt+Del", page.send_cad)
        self.b_shot = ib("camera", "Salvar uma captura de tela", page.screenshot)
        self.b_mon = ib("grid", "Escolher em qual monitor fica a tela cheia")
        self.b_mon.setMenu(QMenu(win))  # menu precisa de uma janela de topo como pai
        self.b_mon.setPopupMode(QToolButton.InstantPopup)
        self.b_mon.menu().aboutToShow.connect(self._fill_monitors)
        lay.addWidget(self._sep())
        self.b_pin = ib("pin", "Fixar a barra (não esconder sozinha)", self._pin, True)
        self.b_min = ib("minimize", "Minimizar (a sessão continua conectada; volta em tela cheia)", self._minimize)
        self.b_exit = ib("fullscreen", "Sair da tela cheia (Ctrl+Alt+Enter)", page.toggle_fullscreen)
        self.b_disc = ib("eject", "Desconectar (encerrar a sessão)", page.disconnect_current, color=theme.ERROR)
        self.pinned = False
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.collapse)
        self.watch = QTimer(self)
        self.watch.setInterval(150)
        self.watch.timeout.connect(self._watch)
        self.expanded = True
        page.monitor.changed.connect(self._latency)

    # ------------------------------------------------------------ arrastar para sair da tela cheia
    def _drag_press(self, ev):
        if ev.button() == Qt.LeftButton:
            self._press = ev.globalPosition().toPoint()
            return True
        return False

    def _drag_move(self, ev):
        if self._press is None or not ev.buttons() & Qt.LeftButton:
            return False
        if (ev.globalPosition().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance() * 2:
            return True
        self._press = None
        self.drag_out(ev.globalPosition().toPoint())
        return True

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == ev.Type.MouseButtonPress:
            return self._drag_press(ev)
        if t == ev.Type.MouseMove:
            return self._drag_move(ev)
        if t == ev.Type.MouseButtonRelease and self._press is not None:
            self._press = None
            if obj is self.b_sess:  # clique sem arrastar: abre a lista de sessões
                self.b_sess.showMenu()
            return True
        return super().eventFilter(obj, ev)

    def mousePressEvent(self, ev):
        if not self._drag_press(ev):
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if not self._drag_move(ev):
            super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._press = None
        super().mouseReleaseEvent(ev)

    def drag_out(self, gpos):
        """Sai da tela cheia com a janela no tamanho normal, embaixo do mouse, e continua o arraste."""
        win = self.page.window()
        scr = win.geometry()
        rx = (gpos.x() - scr.x()) / max(1, scr.width())  # mesma proporção horizontal da barra
        win._was_max = False  # arrastar sempre volta ao tamanho normal (como no Windows)
        if self.page.fullscreen:
            self.page.toggle_fullscreen()

        def follow():
            from PySide6.QtGui import QCursor
            g = win.frameGeometry()
            cur = QCursor.pos()
            win.move(int(cur.x() - g.width() * rx), max(0, cur.y() - 12))
            h = win.windowHandle()
            if h is not None and QGuiApplication.mouseButtons() & Qt.LeftButton:
                h.startSystemMove()  # o gerenciador de janelas segue o mouse até soltar o botão
        QTimer.singleShot(80, follow)

    def place(self):
        w = self.parentWidget().width()
        self.adjustSize()
        self.move((w - self.width()) // 2, 0 if self.expanded else -self.height() + 4)
        self.raise_()
        h = self.windowHandle()
        if h is not None:
            h.raise_()  # acima das janelas nativas das sessões

    @staticmethod
    def _sep():
        f = QWidget()
        f.setFixedSize(1, 22)
        f.setStyleSheet(f"background:{theme.BORDER};")
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(6, 0, 6, 0)
        l.addWidget(f)
        return w

    def resizeEvent(self, ev):
        # cantos de baixo arredondados (a barra é uma janela nativa, então o recorte é feito com máscara)
        from PySide6.QtGui import QPainterPath, QRegion
        r = 9
        path = QPainterPath()
        w, h = self.width(), self.height()
        path.moveTo(0, 0)
        path.lineTo(w, 0)
        path.lineTo(w, h - r)
        path.quadTo(w, h, w - r, h)
        path.lineTo(r, h)
        path.quadTo(0, h, 0, h - r)
        path.closeSubpath()
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        super().resizeEvent(ev)

    def refresh(self):
        cur = self.page.current_session()
        if cur:
            self.b_sess.setIcon(proto_icon(cur.conn.protocol))
            name = cur.conn.title()
            self.b_sess.setText(" " + (name if len(name) <= 30 else name[:29] + "…") +
                                ("  ▾" if len(self.page.sessions) > 1 else ""))
            self.page.monitor.focus_id = cur.conn.id
            self._latency(cur.conn.id)
            live = cur.state == "connected"
            for b, feat in ((self.b_scale, "scale"), (self.b_grab, "grab"), (self.b_cad, "cad"),
                            (self.b_shot, "screenshot")):
                b.setEnabled(live and cur.supports(feat))
            self.b_scale.setChecked(bool(getattr(cur, "scale", False)))
            self.b_grab.setChecked(bool(getattr(cur, "grab", False)))
            self.b_res.setVisible(cur.proto == "RDP")
        from PySide6.QtGui import QGuiApplication
        self.b_mon.setVisible(len(QGuiApplication.screens()) > 1 or True)
        self.place()

    def _fill_sessions(self):
        m = self.b_sess.menu()
        m.clear()
        cur = self.page.current_session()
        for s in self.page.sessions:
            a = m.addAction(_tab_icon(s), _tab_title(s))
            if s is cur:
                f = a.font()
                f.setBold(True)
                a.setFont(f)
            a.triggered.connect(lambda _=False, s=s: self._pick(s))

    def _pick(self, s):
        self.page.show_session(s)
        self.refresh()
        QTimer.singleShot(200, s.focus_remote)

    def _scale(self):
        self.page.toggle_scale()
        self.refresh()

    def _grab(self):
        self.page.toggle_grab()
        self.refresh()

    def _pin(self, on):
        self.pinned = on
        self.b_pin.setToolTip("Barra fixa (clique para esconder sozinha)" if on else
                              "Fixar a barra (não esconder sozinha)")
        if not on:
            self.hide_timer.start(1500)

    def _minimize(self):
        """Minimiza a janela sem sair da tela cheia: ao restaurar, a sessão volta ocupando a tela toda."""
        win = self.page.window()
        self.expanded = False
        self.place()
        win._restore_full = True
        win.setWindowState(win.windowState() | Qt.WindowMinimized)

    def _res_menu(self):
        self.page._fill_res_menu()
        m = self.page.t_res.menu()
        if not m.isEmpty():
            m.popup(self.b_res.mapToGlobal(self.b_res.rect().bottomLeft()))

    def _latency(self, cid):
        cur = self.page.current_session()
        if not cur or cur.conn.id != cid or not self.isVisible():
            return
        st = self.page.monitor.get(cid)
        if not st:
            self.lat.setText(f"<span style='color:{theme.MUTED}'>&nbsp;● …&nbsp;</span>")
            return
        color = monitor.COLOR[st.state]
        txt = monitor.fmt_ms(st.last) if st.last is not None and st.state != "offline" else "sem resposta"
        import html
        self.lat.setText(f"<span style='color:{color}'>&nbsp;●</span> <b style='color:{color}'>{html.escape(txt)}</b>&nbsp;")

    def _fill_monitors(self):
        from PySide6.QtGui import QGuiApplication
        m = self.b_mon.menu()
        m.clear()
        win = self.page.window()
        cur = win.screen()
        for i, sc in enumerate(QGuiApplication.screens()):
            g = sc.geometry()
            a = m.addAction(f"{'● ' if sc is cur else '   '}Monitor {i + 1} — {sc.name()} ({g.width()}×{g.height()})")
            a.triggered.connect(lambda _=False, sc=sc: self.page.window().move_to_screen(sc))

    def start(self):
        self.expanded = True
        self.show()
        self.refresh()
        self.hide_timer.start(2500)
        self.watch.start()

    def stop(self):
        self.watch.stop()
        self.page.monitor.focus_id = None
        self.page._sync_indicator()  # fora da tela cheia, a aba atual continua sendo testada
        self.hide()

    def collapse(self):
        from PySide6.QtGui import QCursor
        menus = (self.b_sess.menu(), self.b_mon.menu(), self.page.t_res.menu())
        if self.pinned or self.geometry().contains(self.parentWidget().mapFromGlobal(QCursor.pos())) or \
                any(m is not None and m.isVisible() for m in menus):
            self.hide_timer.start(1500)
            return
        self.expanded = False
        self.place()

    def _watch(self):
        from PySide6.QtGui import QCursor
        p = self.parentWidget().mapFromGlobal(QCursor.pos())
        if not self.expanded and p.y() <= 3 and abs(p.x() - self.parentWidget().width() // 2) < self.width() // 2 + 60:
            self.expanded = True
            self.place()
            self.hide_timer.start(2500)


class MosaicTab(QWidget):
    """Várias sessões lado a lado. Cada bloco tem um cabeçalho com o nome, o status e botões."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.tiles = {}
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"MosaicTab {{ background: {theme.HEADER}; }}")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setSpacing(6)

    def tile_for(self, s):
        box = QWidget()
        box.setObjectName("Card")
        box.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QWidget()
        head.setObjectName("TileHead")
        head.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(head)
        h.setContentsMargins(8, 2, 4, 2)
        h.setSpacing(4)
        ic = QLabel()
        ic.setPixmap(_tab_icon(s).pixmap(16, 16))
        h.addWidget(ic)
        name = QLabel(s.conn.title())
        name.setStyleSheet(f"color:{theme.TITLE}; font-weight:600;")
        h.addWidget(name, 1)
        st = QLabel()
        h.addWidget(st)
        for ico, slot, tip in (("fullscreen", lambda: self.page.leave_mosaic(s), "Abrir esta sessão na aba dela"),
                               ("delete", lambda: self.page.close_session(s), "Desconectar e fechar")):
            b = btn("", "mini", slot, tip)
            b.setIcon(icons.icon(ico, size=14))
            b.setFixedSize(28, 24)
            h.addWidget(b)
        v.addWidget(head)
        v.addWidget(s, 1)
        box.status = st
        return box

    def set_sessions(self, sessions):
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().hide()
        self.tiles = {}
        n = len(sessions)
        cols = max(1, int(n ** 0.5 + 0.999)) if n > 2 else n
        for i, s in enumerate(sessions):
            t = self.tile_for(s)
            self.tiles[s] = t
            self.grid.addWidget(t, i // max(1, cols), i % max(1, cols))
            s.show()
            self.update_status(s)

    def take_back(self):
        """Devolve as sessões (para voltarem às abas) e limpa o mosaico."""
        out = []
        for s, t in list(self.tiles.items()):
            s.setParent(None)
            out.append(s)
            t.hide()
            t.deleteLater()
        self.tiles = {}
        return out

    def update_status(self, s):
        t = self.tiles.get(s)
        if t is None:
            return
        st = self.page.monitor.get(s.conn.id)
        txt = {"connected": "conectado", "connecting": "conectando…", "closed": "desconectado",
               "reconnecting": "reconectando…",
               "error": "erro", "external": "janela separada"}[s.state]
        if st and st.last is not None and s.state == "connected":
            txt += " · " + monitor.fmt_ms(st.last)
        t.status.setText(txt)
        t.status.setStyleSheet(f"color:{STATE_COLOR[s.state]}; font-size:9pt;")


class ConnectionsPage(QWidget):
    status_changed = Signal()
    log = Signal(str, str)
    session_failed = Signal(str, str)   # conexão, mensagem
    fullscreen_changed = Signal(bool)
    _discovered = Signal(object, object)  # [Found], redes testadas (vem da thread da busca)

    def __init__(self, store, settings, env):
        super().__init__()
        self.store, self.settings, self.env = store, settings, env
        self.sessions = []
        self.fullscreen = False
        self._pw_cache = {}
        self.mosaic = None
        self.mosaic_current = None
        self.monitor = monitor.Monitor(settings["monitor_interval"], settings["monitor_enabled"])
        self.monitor.changed.connect(self._monitor_changed)
        # descoberta na rede (aba "Na rede"): roda numa thread ao abrir o app e quando pedida
        self.discovering = False
        self._disc_at = 0.0
        self._nets = []
        self._disc_on = settings["discovery"]
        self._discovered.connect(self._on_discovered)
        if settings["discovery"]:
            QTimer.singleShot(2500, self.discover)
        self._copy = None
        self._copy_dlg = None
        self.copy_monitor = CopyMonitor(self._rdp_pids, self)
        self.copy_monitor.changed.connect(self._copy_changed)
        self.thumb_timer = QTimer(self)
        self.thumb_timer.setInterval(15000)
        self.thumb_timer.timeout.connect(self.capture_thumbs)
        self.thumb_timer.start()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._toolbar())
        self.tabs = SessionTabs()
        self.tabs.setObjectName("Sessions")
        self.tabs.tabBar().setObjectName("SessionTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setIconSize(QSize(16, 16))
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self._last_tab = None
        self.tabs.currentChanged.connect(self._tab_changed)
        # ao clicar em outra aba, guarda a imagem da sessão atual antes que ela fique escondida
        self.tabs.tabBar().tabBarClicked.connect(self._before_tab_switch)
        self.home = HomeTab(self)
        self.tabs.addTab(self.home, icons.icon("all"), "Conexões")
        self.tabs.setTabBarAutoHide(True)  # como no Dolphin: a barra de abas aparece quando há sessões
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.RightSide, None)
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.LeftSide, None)
        from .widgets import app_icon
        self.tabs.setTabIcon(0, app_icon())
        # a lista de conexões não aparece como aba: volta-se a ela pelo botão "Conexões" da barra de cima,
        # e embaixo ficam só as sessões abertas
        bar = self.tabs.tabBar()
        bar.setTabVisible(0, False)
        bar.setDrawBase(False)  # sem a linha da barra de abas (some atrás da aba selecionada); fica a da barra de cima
        bar.tabMoved.connect(self._keep_home_first)
        lay.addWidget(self.tabs, 1)
        self.floatbar = None
        # deixa pronto em segundo plano o que a primeira conexão precisaria descobrir na hora
        import threading
        from ..core import deps as _deps
        threading.Thread(target=_deps.system_keyboard, daemon=True).start()
        # o paramiko (túnel SSH e SFTP) é carregado depois que a janela abre, sem travar nada
        QTimer.singleShot(4000, lambda: threading.Thread(target=self._preload_ssh, daemon=True).start())
        self.reload()
        self._tab_changed(0)

    # ------------------------------------------------------------ montagem
    @staticmethod
    def _preload_ssh():
        try:
            from ..core import sshlib  # noqa: F401
        except Exception:  # noqa: BLE001
            pass

    def _toolbar(self):
        w = QWidget()
        w.setObjectName("Toolbar")
        w.setAttribute(Qt.WA_StyledBackground, True)
        self.toolbar_w = w
        l = QHBoxLayout(w)
        l.setContentsMargins(6, 4, 6, 4)
        l.setSpacing(2)
        self.t_new = tool("Nova", self.new_connection, "Criar uma conexão (Ctrl+N)", ico="plus")
        self.t_edit = tool("Editar", self.edit_selected, "Editar a conexão selecionada", ico="edit")
        self.t_dup = tool("Duplicar", self.duplicate_selected, ico="copy")
        self.t_dup.hide()
        self.t_del = tool("Excluir", self.delete_selected, "Excluir a conexão selecionada", ico="delete",
                          text_beside=False)
        self.t_imp = tool("Importar", None, "Importar do Remmina, arquivos .rdp ou backup; exportar as conexões",
                          ico="import", text_beside=False)
        self.t_imp.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(self.t_imp)
        m.addAction("Perfis do Remmina deste computador…", self.import_remmina)
        m.addAction("Arquivos .remmina ou .rdp…", self.import_files)
        m.addSeparator()
        m.addAction("Importar backup do RemoteScope (.rsbackup)…", lambda: self.window().import_backup())
        m.addAction("Exportar todas as conexões (backup)…", lambda: self.window().export_backup())
        self.t_imp.setMenu(m)
        # Voltar: aparece em Configurações e Diagnóstico (Esc, Alt+← e o botão "voltar" do mouse também servem)
        self.t_back = tool("Voltar", lambda: self.home.show_page("connections"),
                           "Voltar para as conexões (Esc)", ico="back")
        self.t_back.hide()
        l.addWidget(self.t_back)
        for b in (self.t_new, self.t_edit):
            l.addWidget(b)
        self.t_del.hide()
        self.t_imp.hide()  # importar/exportar ficam em Configurações → Importar e exportar
        self.sep_list = vsep(6)
        l.addWidget(self.sep_list)
        # conexão rápida logo depois das ferramentas da lista (como no KRDC)
        l.addWidget(self._quickbar(), 1)
        self.sep_sess = vsep(6)
        l.addWidget(self.sep_sess)
        self.t_home = tool("Conexões", self.go_home, "Voltar para a lista de conexões (as sessões continuam abertas)",
                           ico="all")
        l.insertWidget(0, self.t_home)
        self.sep_home = vsep(6)
        l.insertWidget(1, self.sep_home)
        self.t_full = tool("Tela cheia", self.toggle_fullscreen, "Tela cheia (Ctrl+Alt+Enter)", ico="fullscreen")
        self.t_scale = tool("Escalar", self.toggle_scale, "Ajustar a imagem ao tamanho da aba", True, ico="scale")
        self.t_view = tool("Só ver", self.toggle_view_only, "Não enviar mouse nem teclado (VNC)", True, ico="eye")
        self.t_grab = tool("Teclado", self.toggle_grab,
                           "Manda todas as teclas para o computador remoto, mesmo sem o mouse sobre a sessão", True,
                           ico="keyboard")
        self.t_res = tool("Resolução", None, "Trocar a resolução da sessão RDP (reconecta)", ico="monitor")
        self.t_res.setMenu(QMenu(self))
        self.t_res.setPopupMode(QToolButton.InstantPopup)
        self.t_res.menu().aboutToShow.connect(self._fill_res_menu)
        self.t_shot = tool("Captura", self.screenshot, "Salvar uma captura de tela da sessão", ico="camera")
        self.t_cad = tool("Ctrl+Alt+Del", self.send_cad, "Enviar Ctrl+Alt+Del", ico="keys")
        self.t_disc = tool("Desconectar", self.disconnect_current, "Encerrar a sessão desta aba", ico="eject")
        self.t_files = tool("Arquivos", self.files_current,
                            "SSH: transferir arquivos (SFTP). RDP: abrir a pasta compartilhada com a sessão",
                            ico="folder")
        self.t_mosaic = tool("Mosaico", self.toggle_mosaic, "Ver todas as sessões abertas lado a lado", True, ico="grid")
        self.session_tools = (self.t_full, self.t_scale, self.t_res, self.t_view, self.t_grab, self.t_shot,
                              self.t_cad, self.t_files, self.t_disc)
        self.t_disc.setObjectName("TDisc")  # vermelho, isolado na ponta direita
        # ferramentas da sessão em grupos: tela | entrada | arquivos
        self.sep_view, self.sep_input, self.sep_disc = vsep(6), vsep(6), vsep(6)
        for x in (self.t_full, self.t_scale, self.t_res, self.sep_view, self.t_view, self.t_grab, self.t_cad,
                  self.sep_input, self.t_shot, self.t_files):
            if isinstance(x, int):
                l.addSpacing(x)
            else:
                l.addWidget(x)
        self.sep_mosaic = vsep(6)
        l.addWidget(self.sep_mosaic)
        l.addWidget(self.t_mosaic)
        self.t_stretch = QWidget()
        from PySide6.QtWidgets import QSizePolicy
        self.t_stretch.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        l.addWidget(self.t_stretch)
        # direita: modo de exibição e o menu do aplicativo (☰), como no Dolphin
        self.view_w = QWidget()
        vl = QHBoxLayout(self.view_w)
        vl.setContentsMargins(8, 0, 0, 0)
        vl.setSpacing(0)
        self.v_icons = tool("Cartões", lambda: self.home.set_view("icons"), "Exibir como cartões", True,
                            ico="grid", text_beside=False)
        self.v_list = tool("Lista", lambda: self.home.set_view("details"), "Exibir como lista detalhada", True,
                           ico="list", text_beside=False)
        vl.addWidget(self.v_icons)
        vl.addWidget(self.v_list)
        l.addWidget(self.view_w)
        # aviso de cópia do Windows (área de transferência do RDP), sempre na ponta direita
        self.copy_pill = CopyPill()
        self.copy_pill.on_click = self.show_copy_details
        l.addSpacing(6)
        l.addWidget(self.copy_pill)
        # status da conexão da aba atual (barras de sinal e ping), na ponta direita
        self.conn_ind = ConnIndicator()
        l.addSpacing(6)
        l.addWidget(self.conn_ind)
        l.addWidget(self.sep_disc)
        l.addWidget(self.t_disc)
        return w

    def _quickbar(self):
        w = QWidget()
        w.setObjectName("QuickBar")
        w.setAttribute(Qt.WA_StyledBackground, True)
        self.quickbar_w = w
        l = QHBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(6)
        l.addStretch(1)
        lb = QLabel("Conectar a:")
        lb.setObjectName("QuickLbl")
        l.addWidget(lb)
        self.q_proto = QComboBox()
        for p in PROTOCOLS:
            self.q_proto.addItem(proto_icon(p), p, p)
        self.q_proto.setFixedWidth(104)
        self.q_proto.setCurrentIndex(max(0, PROTOCOLS.index(self.settings["default_protocol"])
                                         if self.settings["default_protocol"] in PROTOCOLS else 0))
        l.addWidget(self.q_proto)
        self.q_addr = QLineEdit()
        self.q_addr.setPlaceholderText("Endereço: 192.168.0.10, usuario@servidor, servidor:5901…")
        self.q_addr.setMinimumWidth(260)
        self.q_addr.setMaximumWidth(520)
        self.q_addr.setClearButtonEnabled(True)
        self.q_addr.returnPressed.connect(self.quick_connect)
        self.q_addr.textEdited.connect(self._quick_detect)
        l.addWidget(self.q_addr, 1)
        self.q_go = btn("Conectar", None, self.quick_connect)
        self.q_go.setObjectName("QuickGo")
        self.q_go.setIcon(icons.icon("play"))
        self.q_proto.setFixedWidth(100)
        for wdg in (self.q_proto, self.q_addr, self.q_go):
            wdg.setFixedHeight(30)  # mesma altura: combo, campo e botão alinhados
        l.addWidget(self.q_go)
        l.addStretch(1)  # endereço e botão centralizados na barra
        return w

    def _quick_detect(self, text):
        t = text.strip().lower()
        for p in PROTOCOLS:
            if t.startswith(p.lower() + "://") or (p == "SSH" and t.startswith("sftp://")):
                self.q_proto.setCurrentIndex(PROTOCOLS.index(p))

    def import_remmina(self):
        self.window().import_remmina()

    def import_files(self):
        self.window().import_files()

    # ------------------------------------------------------------ lista
    # ------------------------------------------------------------ descoberta na rede
    DISC_STALE = 300  # segundos: ao abrir a aba "Na rede", procura de novo se a última busca é mais antiga

    def discover(self, stale_only=False):
        if not self.settings["discovery"] or self.discovering:
            return
        if stale_only and self._disc_at and time.time() - self._disc_at < self.DISC_STALE:
            return
        import threading
        from ..core import discovery
        self.discovering = True
        self.home.set_net_count(len(self.store.discovered), busy=True)
        if self.home.mode == "net":
            self.home.refill()

        def run():
            nets, found = [], []
            try:
                nets = discovery.local_networks()
                found = discovery.scan(nets)
            except Exception as e:  # noqa: BLE001
                self.log.emit("warn", f"Busca na rede falhou: {e}")
            self._discovered.emit(found, nets)
        threading.Thread(target=run, daemon=True, name="descoberta").start()

    def _on_discovered(self, found, nets):
        self.discovering = False
        self._disc_at = time.time()
        self._nets = nets
        if not self.settings["discovery"]:  # desligada enquanto procurava
            self.store.discovered = []
            return
        self.store.discovered = self.discovered_connections(found)
        self.home.set_net_count(len(self.store.discovered))
        if self.home.mode == "net":
            self.home.refill()
        if found:
            self.log.emit("info", f"Busca na rede: {len(self.store.discovered)} serviço(s) novo(s) em "
                                  f"{', '.join(str(n) for _, _, n in nets)}")

    def discovered_connections(self, found):
        """Connection (não salva) para cada serviço encontrado, sem os que já estão salvos ou nos recentes.
        Reaproveita a conexão anterior do mesmo endereço (guarda o usuário digitado nela)."""
        from ..core.discovery import DEFAULT_PORT
        known = {(c.protocol, c.host.lower(), c.real_port()) for c in self.store.items + self.store.recent}
        old = {c.id: c for c in self.store.discovered}
        out = []
        for f in found:
            names = {f.host.lower(), f.name.lower()} - {""}
            if any((f.protocol, n, f.port) in known for n in names):
                continue
            cid = f"net-{f.host}-{f.port}"
            c = old.get(cid) or Connection(id=cid, protocol=f.protocol, host=f.host,
                                           port=0 if DEFAULT_PORT.get(f.protocol) == f.port else f.port)
            c.name = f.name or f.host
            c.monitor = False
            c._found = f
            out.append(c)
        return out

    def set_discovery(self, on):
        """Liga ou desliga a descoberta (Configurações)."""
        if on == self._disc_on:
            return
        self._disc_on = on
        self.home.mode_box.setVisible(on)
        if on:
            self.discover()
        else:
            self.store.discovered = []
            self.home.set_net_count(0)
            if self.home.mode == "net":
                self.home.set_mode("saved")

    def reload(self):
        self.home.set_net_count(len(self.store.discovered), busy=self.discovering)
        self.home.fill_groups()
        self.home.refill()
        self.monitor.set_connections(self.store.items + self.store.recent)

    def _monitor_changed(self, cid):
        self.home.update_status(cid)
        cur = self.current_session()
        if cur is not None and cur.conn.id == cid:
            self._sync_indicator()
        st = self.monitor.get(cid)
        if st and st.state in (monitor.ONLINE, monitor.UNSTABLE):
            for s in self.sessions:
                if s.conn.id == cid and s.state == "reconnecting":
                    s.reconnect_now()  # o computador voltou: não espera o contador
        c = self.selected()
        if c and c.id == cid:
            self.home.side.show_status(c)
        if self.mosaic:
            for s in self.mosaic.tiles:
                if s.conn.id == cid:
                    self.mosaic.update_status(s)
        self.status_changed.emit()

    def status_summary(self):
        n = {"online": 0, "unstable": 0, "offline": 0}
        for c in self.store.items:
            st = self.monitor.get(c.id) if c.monitor else None
            if st and st.state in n:
                n[st.state] += 1
        return n

    def selected(self):
        it = self.home.tree.currentItem()
        return self.store.get(it.data(0, Qt.UserRole)) if it else None

    def open_ids(self):
        return {s.conn.id: s.state for s in self.sessions}

    def selection_changed(self):
        c = self.selected()
        saved = bool(c and self.store.is_saved(c))
        has_pw = bool(c and c.id in self._pw_cache)
        if c and not has_pw and c.protocol != "SSH" and self.settings["remember_passwords"]:
            has_pw = bool(getattr(c, "_has_pw", False))
        self.home.side.show_conn(c, saved, has_pw)
        self._update_tools()

    def context_menu(self, pos):
        # o menu pode vir da lista ou dos cartões: seleciona o item sob o mouse e abre no lugar certo
        view = self.sender() if self.sender() in (self.home.tree, self.home.grid) else self.home.tree
        it = view.itemAt(pos)
        if it is None:
            return
        view.setCurrentItem(it)
        c = self.selected()
        if not c:
            return
        I = icons.icon
        m = QMenu(self)
        m.addAction(I("play"), "Conectar", self.connect_selected)
        m.addSeparator()
        if self.store.is_saved(c):
            m.addAction(I("edit"), "Editar…", self.edit_selected)
            m.addAction(I("copy"), "Duplicar", self.duplicate_selected)
            m.addAction(I("star"), "Desfavoritar" if c.favorite else "Favoritar", self.toggle_fav)
            m.addAction(QIcon.fromTheme("edit-copy"), "Copiar endereço",
                        lambda: QGuiApplication.clipboard().setText(c.address()))
            if c.username or self._has_password(c) or c.protocol == "SSH" or c.tunnel:
                m.addAction(QIcon.fromTheme("edit-clear-history"), "Esquecer usuário e senha…", self.forget_password)
            if c.wol_mac:
                m.addAction(QIcon.fromTheme("system-shutdown"), "Ligar (Wake-on-LAN)", self.wake_selected)
            if c.protocol == "SSH":
                if getattr(c, "ssh_open", "terminal") == "files":
                    m.addAction(QIcon.fromTheme("utilities-terminal"), "Terminal SSH", self.terminal_selected)
                else:
                    m.addAction(QIcon.fromTheme("folder-remote"), "Arquivos (SFTP)", self.files_selected)
            m.addAction(QIcon.fromTheme("view-refresh"), "Verificar status agora", lambda: self.monitor.refresh(c.id))
        else:
            m.addAction(I("plus"), "Salvar na lista…", self.save_recent)
        m.addSeparator()
        m.addAction(I("delete"), "Excluir", self.delete_selected)
        m.exec(view.viewport().mapToGlobal(pos))

    def new_connection(self, preset=None):
        d = ConnectionDialog(self.window(), preset, self.store.groups(), new=True)
        if d.exec():
            c, pw, save = d.result_values()
            self.store.add(c)
            self._store_password(c, pw, save)
            self.home.fill_groups()
            self.home.refill(c.id)
            self.log.emit("info", f"Conexão criada: {c.title()} ({c.protocol} {c.address()})")
            return c
        return None

    def edit_selected(self, conn=None):
        c = conn or self.selected()
        if not c or not self.store.is_saved(c):
            return
        d = ConnectionDialog(self.window(), c, self.store.groups(), has_password=self._has_password(c))
        if d.exec():
            nc, pw, save = d.result_values()
            self.store.update(nc)
            self._store_password(nc, pw, save)
            stale = []
            for s in self.sessions:
                if s.conn.id == nc.id:
                    if s.is_active() and engine_opts(s.conn) != engine_opts(nc):
                        stale.append(s)
                    s.conn = nc
            if stale and ask(self.window(), "Aplicar as alterações",
                             "A sessão aberta continua com as opções antigas (área de transferência, impressoras, "
                             "pastas, som…) até reconectar. Reconectar agora?", "Reconectar", "Depois", kind="info"):
                for s in stale:
                    s._start_engine()
            self.home.fill_groups()
            self.home.refill(nc.id)

    def edit_session(self, session):
        c = self.store.get(session.conn.id)
        if c and self.store.is_saved(c):
            self.edit_selected(c)
            session.conn = self.store.get(c.id)
        else:
            nc = self.new_connection(session.conn)
            if nc:
                session.conn = nc

    def duplicate_selected(self):
        c = self.selected()
        if c and self.store.is_saved(c):
            d = self.store.duplicate(c)
            self.home.fill_groups()
            self.home.refill(d.id)

    def toggle_fav(self):
        c = self.selected()
        if c and self.store.is_saved(c):
            c.favorite = not c.favorite
            self.store.update(c)
            self.home.fill_groups()
            self.home.refill(c.id)

    def save_recent(self):
        c = self.selected()
        if c and not self.store.is_saved(c):
            d = ConnectionDialog(self.window(), c, self.store.groups(), new=True)
            if d.exec():
                nc, pw, save = d.result_values()
                self.store.add(nc)
                # salva a partir da aba "Na rede": sai de lá (agora está nas salvas)
                self.store.discovered = [x for x in self.store.discovered if x.id != c.id]
                self.home.set_net_count(len(self.store.discovered))
                self._store_password(nc, pw, save)
                self.home.fill_groups()
                if self.home.mode == "net":
                    self.home.mode = "saved"
                    self.home.set_mode("saved")
                self.home.refill(nc.id)

    def delete_selected(self):
        c = self.selected()
        if not c:
            return
        saved = self.store.is_saved(c)
        if not ask(self.window(), "Excluir conexão",
                   f"Excluir \"{c.title()}\" ({c.protocol} {c.address()})?",
                   details="A senha guardada no chaveiro também será apagada." if saved else
                   "Ela sai da lista da rede até a próxima busca." if getattr(c, "_found", None) else
                   "Ela sai da lista de recentes.",
                   yes="Excluir", yes_kind="danger", kind="error"):
            return
        self.store.remove(c)
        secrets.clear_all(c.id)
        self._pw_cache.pop(c.id, None)
        self.home.set_net_count(len(self.store.discovered), busy=self.discovering)
        self.home.fill_groups()
        self.home.refill()
        self.log.emit("info", f"Conexão excluída: {c.title()}")

    def forget_password(self):
        """Botão direito → Esquecer usuário e senha: pergunta se apaga só a senha ou também o usuário."""
        c = self.selected()
        if not c:
            return
        from PySide6.QtWidgets import QMessageBox
        m = QMessageBox(self.window())
        m.setWindowTitle("Esquecer usuário e senha")
        m.setIcon(QMessageBox.Question)
        m.setText(f"O que esquecer de \"{c.title()}\"?")
        m.setInformativeText(
            (f"Usuário salvo: {c.username}\n" if c.username else "") +
            "A senha sai do chaveiro do sistema e da memória do app; na próxima conexão ela é pedida de novo.")
        b_pw = m.addButton("Só a senha", QMessageBox.AcceptRole)
        b_pw.setIcon(QIcon.fromTheme("edit-clear-history"))
        b_all = m.addButton("Usuário e senha", QMessageBox.AcceptRole) if c.username else None
        if b_all:
            b_all.setIcon(QIcon.fromTheme("edit-delete"))
        m.addButton("Cancelar", QMessageBox.RejectRole)
        m.setDefaultButton(b_pw)
        m.exec()
        if m.clickedButton() in (b_pw, b_all):
            self.forget_credentials(c, user=m.clickedButton() is b_all)

    def forget_credentials(self, c, user=False):
        """Apaga as senhas guardadas da conexão (conexão, SSH e túnel) e, se pedido, o usuário salvo nela."""
        secrets.clear_all(c.id)
        self._pw_cache.pop(c.id, None)
        c._has_pw = False
        what = "senha"
        if user and c.username:
            c.username = ""
            what = "usuário e senha"
            if self.store.is_saved(c):
                self.store.update(c)
            self.home.refill(c.id)
        self.log.emit("info", f"{what.capitalize()} esquecidos: {c.title()}" if user else f"Senha esquecida: {c.title()}")
        self.selection_changed()
        return what

    # ------------------------------------------------------------ senhas
    def _has_password(self, c):
        if c.id in self._pw_cache:
            return True
        return bool(getattr(c, "_has_pw", False))

    def _store_password(self, c, pw, save):
        if pw is None:
            return
        if pw == "":
            secrets.clear(c.id)
            self._pw_cache.pop(c.id, None)
            c._has_pw = False
            return
        self._pw_cache[c.id] = pw
        if save and self.settings["remember_passwords"]:
            ok, err = secrets.store(c.id, c.title(), pw)
            c._has_pw = ok
            if not ok:
                self.log.emit("warn", f"Não foi possível guardar a senha no chaveiro: {err or 'erro desconhecido'}")

    @staticmethod
    def _ssh_config_user(c):
        """Usuário que o ~/.ssh/config define para este servidor (Host … User …), se houver."""
        try:
            from ..core import sshlib
            return sshlib.ssh_config(c.host, c.real_port(), "", "", "")[2]
        except Exception:  # noqa: BLE001
            return ""

    def _password_for(self, c):
        if c.id in self._pw_cache:
            return self._pw_cache[c.id]
        if self.settings["remember_passwords"] and self.store.is_saved(c) and c.protocol != "SSH":
            pw = secrets.lookup(c.id)
            if pw is not None:
                c._has_pw = True
                self._pw_cache[c.id] = pw
                return pw
        return ""

    def probe_saved_passwords(self):
        """Lê o chaveiro em segundo plano (o secret-tool pode demorar ou pedir para destravar o KWallet)
        e guarda as senhas em memória, para conectar sem esperar."""
        if not secrets.available() or not self.settings["remember_passwords"]:
            return
        import threading
        ids = [c.id for c in self.store.items if c.protocol != "SSH" and c.id not in self._pw_cache]
        if not ids:
            return
        from .sshflow import invoker
        inv = invoker()

        def work():
            found = {}
            for cid in ids:
                pw = secrets.lookup(cid)
                if pw is not None:
                    found[cid] = pw
            inv.call(lambda: self._passwords_loaded(found, ids))
        threading.Thread(target=work, name="chaveiro", daemon=True).start()

    def _passwords_loaded(self, found, ids):
        for cid in ids:
            c = self.store.get(cid)
            if c is not None:
                c._has_pw = cid in found
        self._pw_cache.update(found)
        self.selection_changed()

    # ------------------------------------------------------------ conectar
    def quick_connect(self):
        text = self.q_addr.text().strip()
        if not text:
            self.q_addr.setFocus()
            return
        proto, host, port, user = parse_address(text, self.q_proto.currentData())
        if not host:
            return
        files = True if text.lower().startswith("sftp://") else None  # sftp:// abre o gerenciador de arquivos
        # reaproveita uma conexão salva ou recente com o mesmo endereço
        for c in self.store.items + self.store.recent:
            if c.protocol == proto and c.host == host and (c.real_port() == (port or c.real_port())) \
                    and (not user or c.username == user):
                self.open(c, files)
                return
        c = Connection(protocol=proto, host=host, port=port, username=user, name="")
        c.rdp_cert = "ignore" if self.settings["rdp_ignore_cert"] else "tofu"
        c.scale = bool(self.settings["scale_default"])
        self.open(c, files)

    def connect_selected(self):
        c = self.selected()
        if c:
            self.open(c)

    def open(self, c, files=None):
        """Abre a sessão. files: True = gerenciador de arquivos (SFTP), False = terminal/tela;
        None = o que a conexão pede (SSH pode estar configurado para abrir os arquivos)."""
        if files is None:
            files = c.protocol == "SSH" and getattr(c, "ssh_open", "terminal") == "files"
        kind = "SFTP" if files else c.protocol
        for s in self.sessions:
            if s.conn.id == c.id and s.proto == kind and s.is_active():
                self.show_session(s)
                return s
        need = {"RDP": self.env.freerdp, "SSH": self.env.ssh}.get(c.protocol, True)
        if not need and not files:
            name = "FreeRDP" if c.protocol == "RDP" else "OpenSSH"
            if ask(self.window(), "Falta o motor", f"Para conectar por {c.protocol} é preciso o {name}, "
                   "que não está instalado.", yes="Abrir diagnóstico", kind="warn"):
                self.window().go("diag")
            return None
        if c.protocol == "SSH" and not c.username.strip() and not self._ssh_config_user(c):
            # sem usuário o ssh entra com o nome deste computador e o servidor recusa toda senha
            from .dialogs import ask_ssh_user
            user = ask_ssh_user(self.window(), c)
            if not user:
                return None
            c.username = user
            if self.store.is_saved(c):
                self.store.update(c)
            else:
                self.store.save()
            self.reload()
        pw, remember = "", False
        if not files:
            pw = self._password_for(c)
        if files:
            from .sftp import SFTPSession
            s = SFTPSession(c, "", self.settings, self.env)
        else:
            s = make_session(c, pw, self.settings, self.env)
        s.remember_request = remember
        if c.protocol == "RDP" and not files and not pw:
            # a senha é pedida só depois de confirmar que o computador está online (Session.start)
            s.ask_pw = lambda: ask_password(self.window(), c)
        st = self.monitor.get(c.id)
        if not files and c.wol_mac and c.wol_auto and (st is None or st.state == monitor.OFFLINE):
            s.wake_first = True
        s.state_changed.connect(self._session_state)
        s.log.connect(self.log)
        s.failed.connect(lambda ss, msg: self.session_failed.emit(ss.conn.title(), msg))
        s.close_requested.connect(self.close_session)
        s.edit_requested.connect(self.edit_session)
        s.auth_failed.connect(self._auth_failed)
        s.cert_prompt.connect(self._cert_prompt)
        s.hovered.connect(self._hovered)
        i = self.tabs.addTab(s, _tab_icon(s), _tab_title(s))
        self.tabs.setTabToolTip(i, f"{s.proto} · {c.address()}")
        self.sessions.append(s)
        self.tabs.setCurrentIndex(i)
        # conectar primeiro; salvar "última conexão" e redesenhar a lista só depois, sem atrasar a sessão
        QTimer.singleShot(0, s.start)
        if not files:
            QTimer.singleShot(600, lambda: (self.store.touch(c), self.reload()))
        return s

    def open_files(self, c):
        return self.open(c, files=True)

    def files_selected(self):
        """Botão Arquivos/Terminal do painel: abre o que o Conectar não abre."""
        c = self.selected()
        if c and c.protocol == "SSH":
            if getattr(c, "ssh_open", "terminal") == "files":
                self.open(c, files=False)
            else:
                self.open_files(c)

    def terminal_selected(self):
        c = self.selected()
        if c and c.protocol == "SSH":
            self.open(c, files=False)

    def files_current(self):
        """SSH: gerenciador de arquivos (SFTP). RDP: abre aqui a pasta compartilhada da conexão."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        s = self.current_session()
        if not s:
            return
        c = s.conn
        if c.protocol == "SSH":
            self.open_files(c)
            return
        if c.protocol != "RDP" or not c.rdp_share_folder:
            return
        from ..core import rdp
        folder = rdp.share_path(c.rdp_share_folder)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        self.window().flash(f"Pasta compartilhada: {folder} (no remoto: \"Compartilhada\")" + share_space_text(folder))

    def wake_selected(self, c=None):
        from ..core import wol
        c = c or self.selected()
        if not c or not c.wol_mac:
            return
        try:
            sent = wol.send(c.wol_mac, c.wol_broadcast, c.wol_port, c.host)
        except (OSError, ValueError) as e:
            message(self.window(), "Wake-on-LAN", str(e), "error")
            return
        self.log.emit("ok", f"Wake-on-LAN: pacote enviado para {c.wol_mac} ({', '.join(sent)})")
        self.window().flash(f"Pedido para ligar \"{c.title()}\" enviado. Pode levar até 1 minuto.")
        for ms in (8000, 20000, 40000, 70000):
            QTimer.singleShot(ms, lambda cid=c.id: self.monitor.refresh(cid))

    def group_menu(self, pos):
        it = self.home.groups.itemAt(pos)
        if not it:
            return
        key = it.data(Qt.UserRole)
        conns = self.home.conns_for(key)
        m = QMenu(self)
        n = len(conns)
        a1 = m.addAction(f"▶  Conectar todas ({n})", lambda: self.connect_many(conns))
        a2 = m.addAction(f"▦  Conectar todas em mosaico ({n})", lambda: self.connect_many(conns, mosaic=True))
        wakeable = [c for c in conns if c.wol_mac]
        m.addSeparator()
        a3 = m.addAction(f"⏻  Ligar todas ({len(wakeable)})", lambda: [self.wake_selected(c) for c in wakeable])
        m.addAction(QIcon.fromTheme("view-refresh"), "Verificar status agora", lambda: [self.monitor.refresh(c.id) for c in conns])
        a1.setEnabled(n > 0)
        a2.setEnabled(n > 1)
        a3.setEnabled(bool(wakeable))
        m.exec(self.home.groups.viewport().mapToGlobal(pos))

    def connect_many(self, conns, mosaic=False):
        if len(conns) > 8 and not ask(self.window(), "Conectar várias", f"Abrir {len(conns)} conexões de uma vez?",
                                      yes="Conectar", kind="warn"):
            return
        opened = [s for s in (self.open(c) for c in conns) if s is not None]
        if mosaic and len([s for s in self.sessions if s.proto != "SFTP"]) > 1:
            if self.mosaic:
                self.leave_mosaic()
            self.enter_mosaic()
        return opened

    def _auth_failed(self, s):
        self._pw_cache.pop(s.conn.id, None)
        res = ask_password(self.window(), s.conn, "Usuário ou senha incorretos. Tente de novo.")
        if res is None:
            return
        s.password, s.remember_request = res
        if self.store.is_saved(s.conn):
            self.store.update(s.conn)
        s.start()

    def _cert_prompt(self, s, fp, info):
        from .dialogs import CertDialog
        c = s.conn
        d = CertDialog(self.window(), c, fp, info)
        if not d.exec():
            return
        c.rdp_cert_fingerprint = "sha256:" + fp.lower()
        if c.rdp_cert == "ignore":
            c.rdp_cert = "tofu"
        if self.store.is_saved(c):
            self.store.update(c)
        self.log.emit("ok", f"RDP: certificado de {c.address()} marcado como confiável (SHA-256 {fp[:23]}…)")
        s.start()

    def _session_state(self, s):
        if getattr(s, "server_size_learned", False):
            s.server_size_learned = False
            if self.store.is_saved(s.conn):
                self.store.update(s.conn)  # na próxima vez já conecta escalado, sem reconectar
        if self.mosaic is not None:
            self.mosaic.update_status(s)
        if s.state == "connected" and s.proto != "SFTP":
            QTimer.singleShot(4000, lambda: s in self.sessions and self.capture_thumb(s))
        i = self.tabs.indexOf(s)
        if i >= 0:
            self.tabs.setTabIcon(i, _tab_icon(s))
            self.tabs.setTabText(i, _tab_title(s))
        if s.state in ("connected", "external") and s.password:
            if s.remember_request and self.store.is_saved(s.conn):
                self._store_password(s.conn, s.password, True)
                s.remember_request = False
            else:
                self._pw_cache[s.conn.id] = s.password
        if s.state in ("closed", "error") and self.fullscreen and self.current_session() is s:
            self.toggle_fullscreen()
        self.home.mark_open(s.conn.id, s.state)
        self._update_tools()
        self.status_changed.emit()

    def current_session(self):
        w = self.tabs.currentWidget()
        if self.mosaic is not None and w is self.mosaic:
            if self.mosaic_current in self.mosaic.tiles:
                return self.mosaic_current
            return next(iter(self.mosaic.tiles), None)
        return w if w in self.sessions else None

    def show_session(self, s):
        if self.mosaic is not None and s in self.mosaic.tiles:
            self.mosaic_current = s
            self.tabs.setCurrentWidget(self.mosaic)
        else:
            self.tabs.setCurrentWidget(s)

    def _hovered(self, s):
        if self.mosaic is not None and s in self.mosaic.tiles and self.mosaic_current is not s:
            self.mosaic_current = s
            self._update_tools()
            self.status_changed.emit()

    def _tab_changed(self, i):
        prev = self._last_tab
        if prev in self.sessions and prev.state == "connected":
            self.capture_thumb(prev)
        s = self.current_session()
        self._last_tab = self.tabs.currentWidget()
        self._update_tools()
        if s and s.state == "connected":
            s.focus_remote()
        if self.fullscreen and self.floatbar:
            self.floatbar.refresh()
        self.status_changed.emit()

    # ------------------------------------------------------------ miniaturas
    def capture_thumb(self, s):
        if not self.settings["thumbnails"] or s.proto == "SFTP" or s.state != "connected":
            return
        if s.proto != "VNC" and not s.isVisible():
            return  # janela embutida escondida não tem imagem
        if time.monotonic() - getattr(s, "_last_resize", 0) < 2:
            return  # janela sendo redimensionada: a imagem estaria fora de escala e a captura pesa
        img = s.screenshot()
        cid = s.conn.id

        def done(ok):
            c = self.selected()
            if ok and c and c.id == cid:
                self.home.side.show_conn(c, self.store.is_saved(c), self._has_password(c))
        thumbs.save_async(cid, img, done)

    def _before_tab_switch(self, i):
        s = self.current_session()
        if s is not None and self.tabs.widget(i) is not s and s.state == "connected":
            self.capture_thumb(s)

    def capture_thumbs(self):
        for s in self.sessions:
            if s.state == "connected" and (s.proto == "VNC" or s.isVisible()):
                self.capture_thumb(s)

    # ------------------------------------------------------------ mosaico
    def toggle_mosaic(self):
        if self.mosaic is not None:
            self.leave_mosaic()
        else:
            self.enter_mosaic()

    def enter_mosaic(self):
        ss = [s for s in self.sessions if s.proto != "SFTP"]
        if len(ss) < 2:
            message(self.window(), "Mosaico", "Abra pelo menos duas sessões para ver em mosaico.", "info")
            self._update_tools()
            return
        for s in ss:
            i = self.tabs.indexOf(s)
            if i >= 0:
                self.tabs.removeTab(i)
        self.mosaic = MosaicTab(self)
        self.mosaic.set_sessions(ss)
        self.mosaic_current = ss[0]
        i = self.tabs.insertTab(1, self.mosaic, f"  Mosaico ({len(ss)})")
        self.tabs.setTabIcon(i, dot_icon(theme.ACCENT))
        self.tabs.setCurrentIndex(i)
        self.log.emit("info", f"Mosaico com {len(ss)} sessões")
        self._update_tools()

    def leave_mosaic(self, focus=None):
        if self.mosaic is None:
            return
        mos, self.mosaic = self.mosaic, None
        ss = mos.take_back()
        self.tabs.removeTab(self.tabs.indexOf(mos))
        mos.deleteLater()
        for s in ss:
            i = self.tabs.addTab(s, _tab_icon(s), _tab_title(s))
            self.tabs.setTabToolTip(i, f"{s.proto} · {s.conn.address()}")
        if focus in ss:
            self.tabs.setCurrentWidget(focus)
            QTimer.singleShot(150, focus.focus_remote)
        self._update_tools()

    def _update_tools(self):
        s = self.current_session()
        home = s is None
        # barra enxuta: ferramentas da lista na aba de conexões, ferramentas da sessão nas abas de sessão
        for b in (self.t_new, self.t_edit, self.sep_list, self.quickbar_w, self.view_w):
            b.setVisible(home)
        self.t_stretch.setVisible(not home)
        page = self.home.current_page()
        for b in (self.t_edit, self.view_w):
            b.setVisible(home and page == "connections")
        self.t_back.setVisible(home and page != "connections")
        files_tab = bool(s and s.proto == "SFTP")
        for b in self.session_tools:
            b.setVisible(not home and (not files_tab or b is self.t_disc))
        if s is not None and not files_tab:
            # só os botões que servem para este tipo de sessão (ex.: SSH não tem escala, resolução nem Ctrl+Alt+Del)
            for b, feat in ((self.t_scale, "scale"), (self.t_view, "view_only"), (self.t_grab, "grab"),
                            (self.t_shot, "screenshot"), (self.t_cad, "cad"), (self.t_full, "fullscreen")):
                b.setVisible(s.supports(feat))
            self.t_res.setVisible(s.proto == "RDP")
            self.t_files.setVisible(files_useful(s))
        self.sep_sess.setVisible(False)
        self.t_home.setVisible(not home)
        self.sep_home.setVisible(not home)
        # separadores entre grupos só aparecem quando há botões dos dois lados
        groups = ((self.t_full, self.t_scale, self.t_res), (self.t_view, self.t_grab, self.t_cad),
                  (self.t_shot, self.t_files))
        shown = [any(not b.isHidden() for b in g) for g in groups]
        self.sep_view.setVisible(shown[0] and any(shown[1:]))
        self.sep_input.setVisible(shown[1] and shown[2])
        self.sep_disc.setVisible(not home)
        c = self.selected()
        self.t_edit.setEnabled(home and bool(c) and self.store.is_saved(c))
        self.t_dup.setEnabled(home and bool(c) and self.store.is_saved(c))
        self.t_del.setEnabled(home and bool(c))
        live = bool(s and s.state == "connected")
        for b, feat in ((self.t_full, "fullscreen"), (self.t_scale, "scale"), (self.t_view, "view_only"),
                        (self.t_grab, "grab"), (self.t_shot, "screenshot"), (self.t_cad, "cad")):
            b.setEnabled(live and s.supports(feat))
        self.t_disc.setEnabled(bool(s and s.is_active()))
        self.t_res.setEnabled(bool(s and s.proto == "RDP" and s.state in ("connected", "error", "closed")))
        self.t_files.setEnabled(files_useful(s))
        if s and s.proto == "RDP" and s.conn.rdp_share_folder:
            self.t_files.setToolTip("Abrir neste computador a pasta compartilhada com o Windows (lá ela aparece "
                                    "como \"Compartilhada\")" + share_space_text(s.conn.rdp_share_folder))
        else:
            self.t_files.setToolTip("Transferir arquivos (SFTP)")
        multi = len([x for x in self.sessions if x.proto != "SFTP"]) >= 2
        self.t_mosaic.setEnabled(multi or self.mosaic is not None)
        self.t_mosaic.setVisible(multi or self.mosaic is not None)
        self.sep_mosaic.setVisible((multi or self.mosaic is not None) and not home)
        self.t_mosaic.blockSignals(True)
        self.t_mosaic.setChecked(self.mosaic is not None)
        self.t_mosaic.blockSignals(False)
        for b, val in ((self.t_scale, s.scale if s else False), (self.t_view, s.view_only if s else False),
                       (self.t_grab, s.grab if s else False)):
            b.blockSignals(True)
            b.setChecked(bool(val) and b.isEnabled())
            b.blockSignals(False)
        self._sync_indicator()

    def _sync_indicator(self):
        """Indicador da conexão: visível nas abas de sessão; a conexão da aba atual é testada a cada 2 s."""
        s = self.current_session()
        if s is None or s.proto == "SFTP" or self.mosaic is not None and self.tabs.currentWidget() is self.mosaic:
            self.conn_ind.hide()
            if not self.fullscreen:
                self.monitor.focus_id = None
            return
        if s.is_active():
            self.monitor.focus_id = s.conn.id
        self.conn_ind.update_from(s, self.monitor.get(s.conn.id))
        self.conn_ind.show()

    def _keep_home_first(self, *_):
        """A aba (escondida) da lista fica sempre na posição 0, mesmo arrastando as abas das sessões."""
        i = self.tabs.indexOf(self.home)
        if i > 0:
            self.tabs.tabBar().blockSignals(True)
            self.tabs.tabBar().moveTab(i, 0)
            self.tabs.tabBar().blockSignals(False)

    def go_home(self):
        self.tabs.setCurrentWidget(self.home)

    def _close_tab(self, i):
        if i <= 0:
            return
        w = self.tabs.widget(i)
        if w is self.mosaic:
            self.leave_mosaic()
            return
        self.close_session(w)

    def close_session(self, s):
        if s not in self.sessions:
            return
        if s.is_active() and s.state == "connected" and self.settings["confirm_disconnect"] and s.proto != "SFTP":
            if not ask(self.window(), "Fechar sessão", f"Desconectar de \"{s.conn.title()}\"?",
                       yes="Desconectar", yes_kind="danger", kind="warn"):
                return
        if self.fullscreen and s is self.current_session() and (self.mosaic is None or len(self.mosaic.tiles) <= 1):
            self.toggle_fullscreen()
        self.capture_thumb(s)
        if self.mosaic is not None and s in self.mosaic.tiles:
            rest = [x for x in self.mosaic.tiles if x is not s]
            self.mosaic.take_back()
            if len(rest) >= 2:
                self.mosaic.set_sessions(rest)
                self.tabs.setTabText(self.tabs.indexOf(self.mosaic), f"  Mosaico ({len(rest)})")
            else:
                mos, self.mosaic = self.mosaic, None
                self.tabs.removeTab(self.tabs.indexOf(mos))
                mos.deleteLater()
                for x in rest:
                    self.tabs.addTab(x, _tab_icon(x), _tab_title(x))
        s.hangup(silent=True)
        i = self.tabs.indexOf(s)
        if i >= 0:
            self.tabs.removeTab(i)
        self.sessions.remove(s)
        s.setParent(None)
        s.deleteLater()
        self.reload()
        self._update_tools()
        self.status_changed.emit()

    # ------------------------------------------------------------ cópia do Windows
    def _rdp_pids(self):
        """{pid do FreeRDP: nome da sessão} das sessões RDP com o programa rodando."""
        out = {}
        for s in self.sessions:
            p = getattr(s, "proc", None)
            if s.proto == "RDP" and p is not None:
                pid = int(p.processId() or 0)
                if pid:
                    out[pid] = s.conn.title()
        return out

    def _copy_changed(self, t):
        """Só aparece enquanto copia; ao terminar (de qualquer jeito) some sem dizer nada."""
        copying = t is not None and t.state == "copy"
        self._copy = t if copying else None
        if copying:
            self.copy_pill.set_transfer(t)
            self.copy_pill.show()
            if self._copy_dlg is not None and self._copy_dlg.isVisible():
                self._copy_dlg.update_transfer(t)
        else:
            self.copy_pill.hide()
            if self._copy_dlg is not None and self._copy_dlg.isVisible():
                self._copy_dlg.close()

    def show_copy_details(self):
        t = self._copy
        if t is None:
            return
        if self._copy_dlg is None or not self._copy_dlg.isVisible():
            self._copy_dlg = CopyDialog(self.window(), t)
            self._copy_dlg.show()
        self._copy_dlg.raise_()
        self._copy_dlg.activateWindow()

    def close_all(self):
        # pede a todos os motores para encerrar ao mesmo tempo e só depois espera cada um (antes eram até
        # 2,5 s por sessão, um depois do outro)
        for s in list(self.sessions):
            p = getattr(s, "proc", None)
            if p is not None and p.state() != QProcess.NotRunning:
                p.terminate()
        for s in list(self.sessions):
            s.hangup(silent=True)

    def active_count(self):
        return sum(1 for s in self.sessions if s.state in ("connected", "external", "connecting", "reconnecting"))

    # ------------------------------------------------------------ ações de sessão
    def toggle_scale(self):
        s = self.current_session()
        if s:
            s.set_scale(not s.scale)
            self._update_tools()

    def _fill_res_menu(self):
        from .dialogs import CUSTOM, resolution_items
        m = self.t_res.menu()
        m.clear()
        s = self.current_session()
        if not s or s.proto != "RDP":
            return
        cur = s.conn.resolution or "auto"
        for text, val in resolution_items(cur):
            if val is None:
                if text.strip("─ "):
                    m.addSection(text.strip("─ "))
                else:
                    m.addSeparator()
                continue
            if val == CUSTOM:
                m.addAction(text, self._custom_resolution)
                continue
            if val == "auto" and cur == "auto":
                # já está em automática: clicar de novo força um novo ajuste ao tamanho da aba
                text += "  (reajustar agora)"
            a = m.addAction(text, lambda v=val: self.set_resolution(v))
            a.setCheckable(True)
            a.setChecked(val == cur)
        m.addSeparator()
        r = m.addAction(QIcon.fromTheme("view-refresh", icons.icon("refresh")), "Redesenhar a tela  (se ficou branca)",
                        s.refresh_screen)
        r.setToolTip("Pede ao computador remoto a imagem inteira de novo, sem reconectar")

    def _custom_resolution(self):
        from .dialogs import ask_custom_resolution
        s = self.current_session()
        if not s:
            return
        cur = s.conn.resolution if s.conn.resolution != "auto" else ""
        v = ask_custom_resolution(self.window(), cur)
        if v:
            self.set_resolution(v)

    def set_resolution(self, val):
        """Troca a resolução da sessão RDP (reconecta). Escolher "automática" de novo, quando já está nela, força um
        novo ajuste: às vezes a tela não acompanha o tamanho da aba e antes era preciso trocar e destrocar."""
        s = self.current_session()
        if not s or s.proto != "RDP" or (s.conn.resolution == val and val != "auto"):
            return
        if s.conn.resolution == val:
            s.conn.rdp_server_size = ""
            s.fallback_size = None
            s.frozen = None
            if self.store.is_saved(s.conn):
                self.store.update(s.conn)
            self.log.emit("info", f"RDP {s.conn.title()}: reajustando a tela ao tamanho da aba")
            self.window().flash("Reajustando a tela ao tamanho da aba…")
            s._start_engine()
            return
        s.conn.resolution = val
        s.conn.rdp_server_size = ""
        s.fallback_size = None
        s.frozen = None
        if self.store.is_saved(s.conn):
            self.store.update(s.conn)
        self.log.emit("info", f"RDP {s.conn.title()}: resolução {val.replace('x', '×') if val != 'auto' else 'automática'}")
        s._start_engine()

    def toggle_view_only(self):
        s = self.current_session()
        if s:
            s.set_view_only(not s.view_only)
            self._update_tools()

    def toggle_grab(self):
        s = self.current_session()
        if s:
            s.set_grab(not s.grab)
            self._update_tools()

    def send_cad(self):
        s = self.current_session()
        if s:
            s.send_cad()

    def disconnect_current(self):
        s = self.current_session()
        if s:
            if self.fullscreen:
                self.toggle_fullscreen()
            s.hangup()

    def screenshot(self):
        from .sessions import save_screenshot
        s = self.current_session()
        if not s:
            return
        img = s.screenshot()
        if img is None:
            message(self.window(), "Captura de tela", "Não foi possível capturar esta sessão.", "warn")
            return
        path = save_screenshot(img, self.settings.screenshot_dir(), s.conn)
        self.log.emit("ok", f"Captura salva em {path}")
        self.window().flash(f"Captura salva em {path}")

    def toggle_fullscreen(self):
        s = self.current_session()
        if not self.fullscreen and (not s or s.state != "connected"):
            return
        self.fullscreen = not self.fullscreen
        self.toolbar_w.setVisible(not self.fullscreen)
        self.tabs.tabBar().setVisible(not self.fullscreen)
        self.fullscreen_changed.emit(self.fullscreen)
        if self.floatbar is None:
            self.floatbar = FloatBar(self)
        if self.fullscreen:
            QTimer.singleShot(250, self.floatbar.start)
        else:
            self.floatbar.stop()
        if s:
            QTimer.singleShot(300, s.focus_remote)

    def fullscreen_lost(self):
        """A janela saiu da tela cheia sem passar pelo app: volta a interface normal sem mexer na janela."""
        if not self.fullscreen:
            return
        self.fullscreen = False
        self.toolbar_w.setVisible(True)
        self.tabs.tabBar().setVisible(True)
        if self.floatbar:
            self.floatbar.stop()
        self._update_tools()
        s = self.current_session()
        if s:
            QTimer.singleShot(300, s.focus_remote)

    def reposition_floatbar(self):
        if self.floatbar and self.fullscreen:
            self.floatbar.place()
