"""Sessões abertas nas abas: VNC (motor próprio), RDP (FreeRDP embutido) e SSH (xterm embutido)."""
import os
import re
import threading
import time

from PySide6.QtCore import QEvent, QObject, QProcess, QProcessEnvironment, QRect, QRectF, QSize, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import theme
from .kit import btn

from ..core import deps, keys, paths, rdp, ssh, vnc, x11
from .widgets import proto_pixmap

STATE_COLOR = {"reconnecting": theme.WARN, "connecting": theme.WARN, "connected": theme.GREEN, "closed": theme.MUTED, "error": theme.ERROR,
               "external": theme.ACCENT}
STATE_TEXT = {"reconnecting": "Reconectando…", "connecting": "Conectando…", "connected": "Conectado", "closed": "Desconectado",
              "error": "Erro", "external": "Em janela separada"}


def fmt_duration(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


STEPS = ("Procurando o computador", "Conectando", "Entrando", "Abrindo a área de trabalho")
# mensagens do FreeRDP que mostram em que etapa a conexão está
RDP_STEP = ((3, re.compile(r"Loading Dynamic Virtual Channel|rdpgfx|\bdisp\b|cliprdr|rdpsnd|drdynvc", re.I)),
            (2, re.compile(r"nla|credssp|ntlm|kerberos|sspi|tls|logon|certificate", re.I)))


class _ProbeSignal(QObject):
    reached = Signal(int)  # geração da tentativa


class LiveConnecting(QWidget):
    """Conectando / reconectando: animação grande no centro da aba, título, etapas e tempo."""

    def __init__(self, session):
        super().__init__()
        from .connanim import ConnectAnim
        self.session = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(1)
        self.anim = ConnectAnim(session.conn.protocol)
        lay.addWidget(self.anim, 0, Qt.AlignHCenter)
        lay.addSpacing(8)
        self.title = QLabel()
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setWordWrap(True)
        self.title.setStyleSheet(f"color:{theme.TITLE}; font-size:18pt; font-weight:600;")
        lay.addWidget(self.title)
        self.sub = QLabel()
        self.sub.setAlignment(Qt.AlignCenter)
        self.sub.setObjectName("Muted")
        self.sub.setStyleSheet("font-size:11pt;")
        lay.addWidget(self.sub)
        lay.addSpacing(14)
        self.steps = QLabel()
        self.steps.setAlignment(Qt.AlignCenter)
        self.steps.setTextFormat(Qt.RichText)
        lay.addWidget(self.steps)
        self.detail = QLabel()
        self.detail.setAlignment(Qt.AlignCenter)
        self.detail.setWordWrap(True)
        self.detail.setObjectName("Muted")
        lay.addWidget(self.detail)
        lay.addSpacing(16)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_now = btn("Reconectar agora", "green", session.reconnect)
        self.b_cancel = btn("Cancelar", "cancel", lambda: (session._rc_timer.stop(), session.hangup()))
        for b in (self.b_now, self.b_cancel):
            b.setMinimumWidth(130)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(2)
        self.step = 0
        self.t0 = time.time()
        self.step_at = time.time()
        self.mode = "connecting"
        self._gen = 0
        self._probe_sig = _ProbeSignal(self)
        self._probe_sig.reached.connect(self._probe_ok)
        self.tick = QTimer(self)
        self.tick.setInterval(500)
        self.tick.timeout.connect(self._refresh)

    def begin(self, mode):
        """Começa (ou recomeça) a contar: etapas do zero e o teste de rede em segundo plano."""
        self.mode = mode
        c = self.session.conn
        self.title.setText(("Reconectando a " if mode == "reconnecting" else "Conectando a ") + c.title())
        self.sub.setText(f"{c.protocol}  ·  {c.address()}")
        self.anim.set_mode(mode)
        self.b_now.setVisible(mode == "reconnecting")
        self.b_cancel.show()
        if not self.tick.isActive():
            self.t0 = time.time()
            self.step = 0
            self.step_at = time.time()
            self.tick.start()
            if mode == "connecting":
                self._probe()
        self._refresh()

    def stop(self):
        self.tick.stop()
        self._gen += 1

    def done(self):
        self.stop()
        self.step = len(STEPS)
        self.anim.set_mode("done")
        self.b_cancel.hide()
        self.b_now.hide()
        self.title.setText("Conectado a " + self.session.conn.title())
        self._refresh()

    def reach(self, n):
        if self.tick.isActive() and n > self.step:
            self.step = n
            self.step_at = time.time()
            self._refresh()

    def _probe(self):
        """Testa a porta do computador (ou do túnel) até responder: aí a etapa 1 está feita."""
        import threading
        from ..core import monitor
        self._gen += 1
        gen = self._gen
        host, port, _ = monitor.target_of(self.session.conn)

        def run():
            while gen == self._gen:
                if monitor.probe(host, port, 2) is not None:
                    self._probe_sig.reached.emit(gen)
                    return
                time.sleep(2)
        threading.Thread(target=run, name="connect-probe", daemon=True).start()

    def _probe_ok(self, gen):
        if gen == self._gen:
            self.reach(1)

    def _refresh(self):
        if self.tick.isActive() and self.step in (1, 2) and time.time() - self.step_at > (1.5 if self.step == 1 else 6):
            self.reach(self.step + 1)  # sem notícia do programa: avança devagar para não parecer travado
        parts = []
        for i, n in enumerate(STEPS):
            if i < self.step:
                parts.append(f"<span style='color:{theme.GREEN}'>✓ {n}</span>")
            elif i == self.step:
                parts.append(f"<b style='color:{theme.ACCENT}'>● {n}…</b>")
            else:
                parts.append(f"<span style='color:{theme.MUTED}'>○ {n}</span>")
        secs = int(time.time() - self.t0)
        self.steps.setText("&nbsp;&nbsp;&nbsp;".join(parts) +
                           (f"<br><span style='color:{theme.MUTED}; font-size:9pt'>{secs} s</span>"
                            if self.tick.isActive() else ""))
        msg = self.session.status_page.msg.text() if self.mode == "reconnecting" or self.step == 0 else ""
        if msg.startswith("Abrindo ") or msg == "Preparando…":
            msg = ""
        self.detail.setText(msg)
        self.detail.setVisible(bool(msg))


class StatusPage(QWidget):
    """Tela mostrada enquanto conecta, depois de desconectar ou em caso de erro."""

    def __init__(self, session):
        super().__init__()
        self.setObjectName("StatusPage")
        self.setAttribute(Qt.WA_StyledBackground, True)
        # só o fundo desta página: sem seletor o estilo vazaria para o cartão e os botões
        self.setStyleSheet(f"QWidget#StatusPage {{ background:{theme.BG}; }}")
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        box = QWidget()
        box.setObjectName("Card")
        box.setAttribute(Qt.WA_StyledBackground, True)
        box.setFixedWidth(540)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(12)
        from PySide6.QtWidgets import QLayout
        lay.setSizeConstraint(QLayout.SetMinimumSize)  # o cartão cresce com o texto, sem cortar
        top = QHBoxLayout()
        top.setSpacing(16)
        self.icon = QLabel()
        self.icon.setPixmap(proto_pixmap(session.conn.protocol, 54))
        top.addWidget(self.icon, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel(session.conn.title())
        self.title.setStyleSheet(f"color:{theme.TITLE}; font-size:15pt;")
        col.addWidget(self.title)
        self.sub = QLabel(f"{session.conn.protocol} · {session.conn.address()}")
        self.sub.setObjectName("Muted")
        col.addWidget(self.sub)
        top.addLayout(col, 1)
        lay.addLayout(top)
        self.state = QLabel()
        self.state.setStyleSheet("font-size:11pt; font-weight:700;")
        lay.addWidget(self.state)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.msg)
        from PySide6.QtWidgets import QProgressBar
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)  # animação contínua enquanto conecta
        lay.addWidget(self.busy)
        self.elapsed = QLabel()
        self.elapsed.setObjectName("Muted")
        lay.addWidget(self.elapsed)
        self._t0 = 0.0
        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(lambda: self.elapsed.setText(f"{time.time() - self._t0:.0f} s"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.b_retry = btn("⟳  RECONECTAR", "green", session.reconnect)
        self.b_edit = btn("✎  EDITAR CONEXÃO", None, lambda: session.edit_requested.emit(session))
        self.b_close = btn("Fechar aba", "cancel", lambda: session.close_requested.emit(session))
        self.b_stop = btn("⏏  ENCERRAR", "danger", lambda: (session._rc_timer.stop(), session.hangup()))
        for b in (self.b_retry, self.b_edit, self.b_stop, self.b_close):
            b.setMinimumWidth(120)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        outer.addWidget(box, 0, Qt.AlignHCenter)
        outer.addStretch(2)
        self.box = box
        # conectando: a animação grande ocupa a aba no lugar do cartão
        self.live = LiveConnecting(session)
        outer.insertWidget(0, self.live, 100)
        self.live.hide()

    def show_state(self, state, msg=""):
        busy = state in ("connecting", "reconnecting")
        self.box.setVisible(not busy)
        self.live.setVisible(busy)
        if busy:
            self.live.begin(state)
        else:
            self.live.stop()
        self.state.setText(("●  " if state != "connecting" else "◌  ") + STATE_TEXT[state])
        self.state.setStyleSheet(f"font-size:11pt; font-weight:700; color:{STATE_COLOR[state]};")
        self.msg.setText(msg)
        self.msg.setStyleSheet(f"color:{theme.ERROR if state == 'error' else theme.TEXT};")
        self.msg.setVisible(bool(msg))
        connecting = state == "connecting"
        if connecting and not self._tick.isActive():
            self._t0 = time.time()
            self.elapsed.setText("0 s")
            self._tick.start()
        elif not connecting:
            self._tick.stop()
        self.busy.setVisible(state in ("connecting", "reconnecting"))
        self.elapsed.setVisible(state in ("connecting", "reconnecting"))
        self.b_retry.setText("Reconectar agora" if state == "reconnecting" else "Reconectar")
        self.b_retry.setVisible(state in ("closed", "error", "reconnecting"))
        self.b_edit.setVisible(state == "error")
        self.b_close.setVisible(state in ("closed", "error"))
        self.b_stop.setText("Cancelar" if state == "reconnecting" else "⏏  ENCERRAR")
        self.b_stop.setVisible(state in ("connecting", "external", "reconnecting"))


class Session(QWidget):
    state_changed = Signal(object)
    log = Signal(str, str)              # nível, texto
    failed = Signal(object, str)        # sessão, mensagem (vai para o Diagnóstico)
    close_requested = Signal(object)
    edit_requested = Signal(object)
    auth_failed = Signal(object)        # pede a senha de novo
    cert_prompt = Signal(object, str, str)  # sessão, impressão digital, detalhes
    hovered = Signal(object)

    proto = ""
    _asking = False  # uma janela de senha por vez entre as sessões

    def __init__(self, conn, password="", settings=None, env=None):
        super().__init__()
        self.conn, self.password, self.settings, self.env = conn, password, settings, env
        self.state = "connecting"
        self.message = ""
        self.started = None
        self.connected_at = None
        self.scale = conn.scale
        self.view_only = getattr(conn, "vnc_view_only", False)
        self.grab = bool(settings and settings["keyboard_grab_default"])
        self.resolution = ""
        self.stack = QStackedWidget()
        self.status_page = StatusPage(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)
        self.view = self._make_view()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.status_page)
        self.floatbar = None
        self.tunnel = None
        self.wake_first = False
        self.ask_pw = None          # pede a senha depois de ver que o computador responde: () -> (senha, lembrar)
        self.remember_request = False
        self.ever_connected = False
        self.reconnects = 0
        self._rc_left = 0
        self._rc_timer = QTimer(self)
        self._rc_timer.setInterval(1000)
        self._rc_timer.timeout.connect(self._rc_tick)
        from .sshflow import invoker
        invoker()

    # a implementar nas subclasses
    def _make_view(self):
        return QWidget()

    def _start_engine(self):
        pass

    def hangup(self, silent=False, keep_tunnel=False):
        self._rc_timer.stop()
        pass

    # ---------------------------------------------------------------- preparo: Wake-on-LAN e túnel SSH
    def start(self):
        """Liga o computador (Wake-on-LAN) e abre o túnel SSH se preciso, numa thread; depois inicia o motor."""
        self.hangup(silent=True)
        need_wake = getattr(self, "wake_first", False) and bool(self.conn.wol_mac)
        need_tunnel = bool(self.conn.tunnel) and self.proto in ("RDP", "VNC")
        # senha que só é pedida depois de ver que o computador responde (não adianta digitar para um desligado)
        need_check = self.ask_pw is not None and not self.password
        if not need_wake and not need_tunnel and not need_check:
            self._start_engine()
            return
        self.started = time.time()
        self.set_state("connecting", "Verificando se o computador está online…" if need_check and not
                       (need_wake or need_tunnel) else "Preparando…")
        self._prep_id = getattr(self, "_prep_id", 0) + 1
        threading.Thread(target=self._prepare, args=(self._prep_id, need_wake, need_tunnel, need_check),
                         daemon=True).start()

    def _reachable(self, timeout=4.0):
        """O destino aceita conexão? Pelo túnel, testa o destino a partir do servidor SSH."""
        from ..core import monitor
        t = getattr(self, "tunnel", None)
        if t is not None:
            try:
                ch = t.client.get_transport().open_channel("direct-tcpip", t.dest, ("127.0.0.1", 0),
                                                           timeout=timeout)
                ch.close()
                return True
            except Exception:  # noqa: BLE001
                return False
        host, port = self.conn.host, self.conn.real_port()
        return any(monitor.probe(host, port, timeout / 2) is not None for _ in range(2))

    def _ask_then_start(self, pid):
        """Já se sabe que o computador responde: agora pede a senha e conecta."""
        if pid != self._prep_id or self.state != "connecting":
            return
        if Session._asking:  # outra sessão está com a janela de senha aberta: espera a vez (Conectar todas)
            QTimer.singleShot(300, lambda: self._ask_then_start(pid))
            return
        Session._asking = True
        try:
            res = self.ask_pw()
        finally:
            Session._asking = False
        if pid != self._prep_id or self.state != "connecting":
            return  # fechada ou cancelada enquanto a janela estava aberta
        if res is None:
            self.close_tunnel()
            self.set_state("closed", "Conexão cancelada.")
            if not self.ever_connected:
                self.close_requested.emit(self)  # como antes: cancelar a senha não deixa uma aba aberta
            return
        self.password, self.remember_request = res
        self._start_engine()

    def _prepare(self, pid, need_wake, need_tunnel, need_check=False):
        from ..core import monitor, sshlib, wol
        from . import sshflow
        inv = sshflow.invoker()
        say = lambda m: inv.call(lambda: pid == self._prep_id and self.status_page.msg.setText(m))  # noqa: E731
        try:
            if need_wake:
                self.wake_first = False
                host, port, _ = monitor.target_of(self.conn)
                if monitor.probe(host, port, 1.5) is None:
                    sent = wol.send(self.conn.wol_mac, self.conn.wol_broadcast, self.conn.wol_port, self.conn.host)
                    inv.call(lambda: self.log.emit("info", f"Wake-on-LAN enviado para {self.conn.wol_mac} ({', '.join(sent)})"))
                    t0 = time.time()
                    while time.time() - t0 < 120:
                        if pid != self._prep_id:
                            return
                        say(f"Ligando o computador (Wake-on-LAN)… aguardando ele responder "
                            f"({int(time.time() - t0)} s de até 120 s).")
                        if monitor.probe(host, port, 2) is not None:
                            break
                        time.sleep(2)
                    else:
                        raise OSError("O computador não respondeu 2 minutos depois do Wake-on-LAN. Confira se o "
                                      "Wake-on-LAN está ativado na BIOS/placa de rede e se o MAC está certo.")
                    if not need_tunnel:
                        time.sleep(8)  # o serviço remoto costuma subir alguns segundos depois da rede
            if need_tunnel:
                h, p, u = sshflow.tunnel_params(self.conn)
                say(f"Abrindo túnel SSH por {h}…")
                c, jc, _ = sshflow.connect_interactive(
                    lambda: self.window(), self.conn.id, f"Túnel SSH {h}", h, p, u or self.conn.username,
                    key=self.conn.tunnel_key, hostkey="ask", secret_suffix=":tunnel",
                    cache=self.__dict__.setdefault("_tunnel_cache", {}))
                t = sshlib.Tunnel(c, self.conn.host, self.conn.real_port(), sshlib.stable_port(self.conn.id), jc)
                if pid != self._prep_id:
                    t.close()
                    return
                self.tunnel = t
                inv.call(lambda: self.log.emit("ok", f"Túnel SSH aberto: 127.0.0.1:{t.port} → {self.conn.host}:"
                                                     f"{self.conn.real_port()} via {h}"))
            if need_check:
                say("Verificando se o computador está online…")
                if not self._reachable():
                    raise OSError(f"{self.conn.address()} não respondeu. Confira se o computador está ligado, "
                                  "o endereço, a porta e o firewall.")
                if pid != self._prep_id:
                    return
                inv.call(lambda: self._ask_then_start(pid))
                return
        except sshflow.Cancelled:
            inv.call(lambda: pid == self._prep_id and self.set_state("closed", "Conexão cancelada."))
            return
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            inv.call(lambda: pid == self._prep_id and (self.log.emit("error", f"{self.conn.title()}: {msg}"),
                                                      self.fail(msg, True)))
            return
        inv.call(lambda: pid == self._prep_id and self._start_engine())

    def target(self):
        t = getattr(self, "tunnel", None)
        if t is not None:
            return "127.0.0.1", t.port
        return self.conn.host, self.conn.real_port()

    def close_tunnel(self):
        self._prep_id = getattr(self, "_prep_id", 0) + 1  # cancela um preparo em andamento
        t = getattr(self, "tunnel", None)
        self.tunnel = None
        if t is not None:
            t.close()

    def supports(self, feature):
        return feature in ("screenshot", "fullscreen")

    def screenshot(self):
        return None

    def set_scale(self, on):
        self.scale = on

    def set_view_only(self, on):
        self.view_only = on

    def set_grab(self, on):
        self.grab = on

    def send_cad(self):
        pass

    def focus_remote(self):
        pass

    # comum
    def reconnect(self):
        self._rc_timer.stop()
        if self.state == "reconnecting":
            self.start()
            return
        self.hangup(silent=True)
        QTimer.singleShot(0, self.start)

    def set_state(self, state, msg=""):
        prev = self.state
        self.state, self.message = state, msg
        if state == "connected":
            self.connected_at = time.time()
            live = self.status_page.live
            if prev in ("connecting", "reconnecting") and live.isVisible() and self.stack.currentWidget() is self.status_page:
                # meio segundo de "conectado" (animação verde) antes de mostrar a área de trabalho
                live.done()
                QTimer.singleShot(550, self._show_view)
            else:
                self.stack.setCurrentWidget(self.view)
        else:
            if state != "connected":
                self.connected_at = None if state != "external" else time.time()
            self.status_page.show_state(state, msg)
            self.stack.setCurrentWidget(self.status_page)
        if state == "connected":
            self.ever_connected = True
            self.reconnects = 0
            self._rc_timer.stop()
        if state == "error":
            self.failed.emit(self, msg)
        self.state_changed.emit(self)

    def _show_view(self):
        if self.state == "connected":
            self.stack.setCurrentWidget(self.view)
            self.focus_remote()

    # ---------------------------------------------------------------- reconexão automática
    RC_DELAYS = (3, 5, 10, 15, 30)
    RC_MAX = 40

    def lost(self, msg):
        """A conexão caiu depois de ter funcionado: tenta de novo sozinha, com intervalos crescentes.
        Se o monitor vir o computador voltar antes, reconecta na hora (reconnect_now)."""
        on = bool(self.settings is None or self.settings["auto_reconnect"])
        if not on or not getattr(self, "ever_connected", False) or self.reconnects >= self.RC_MAX:
            self.set_state("error", msg)
            return
        self.reconnects += 1
        self._rc_left = self.RC_DELAYS[min(self.reconnects - 1, len(self.RC_DELAYS) - 1)]
        self.set_state("reconnecting", msg)
        self.status_page.elapsed.setText(self._rc_text())
        self.log.emit("warn", f"{self.proto} {self.conn.address()}: conexão perdida; tentativa {self.reconnects} "
                              f"em {self._rc_left} s")
        self._rc_timer.start()

    def _rc_text(self):
        return (f"Nova tentativa em {self._rc_left} s  ·  tentativa {self.reconnects} de {self.RC_MAX}  ·  "
                "reconecta na hora se o computador voltar")

    def _rc_tick(self):
        if self.state != "reconnecting":
            self._rc_timer.stop()
            return
        self._rc_left -= 1
        if self._rc_left <= 0:
            self._rc_timer.stop()
            self.start()
        else:
            self.status_page.elapsed.setText(self._rc_text())

    def reconnect_now(self):
        if self.state == "reconnecting":
            self._rc_timer.stop()
            self.start()

    def fail(self, msg, recoverable):
        """Erro durante uma tentativa: se for de rede e a sessão já funcionou, continua tentando."""
        if recoverable and (self.reconnects > 0 or self.state == "connected"):
            self.lost(msg)
        else:
            self.set_state("error", msg)

    def info(self):
        """Texto curto para a barra de status."""
        parts = [self.conn.protocol, self.conn.address()]
        if self.resolution:
            parts.append(self.resolution)
        if self.connected_at:
            parts.append("conectado há " + fmt_duration(time.time() - self.connected_at))
        else:
            parts.append(STATE_TEXT[self.state].lower())
        return "    ·    ".join(parts)

    def is_active(self):
        return self.state in ("connecting", "connected", "external", "reconnecting")

    def enterEvent(self, ev):
        self.hovered.emit(self)
        super().enterEvent(ev)


# ====================================================================== VNC

class _Bridge(QObject):
    connected = Signal()
    resized = Signal(int, int)
    updated = Signal(object)
    cursor = Signal(int, int, int, int, bytes)
    clip = Signal(str)
    closed = Signal(object)
    ask_pw = Signal()


class VNCView(QWidget):
    """Desenha o framebuffer e envia mouse/teclado. Em modo escala, mantém a proporção."""

    def __init__(self, session):
        super().__init__()
        self.s = session
        self.img = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.buttons = 0
        self.setCursor(Qt.BlankCursor)
        self._last_move = 0.0
        self._down = []          # teclas que o remoto acha que estão apertadas (para soltar todas ao sair)
        self._held = []          # Alt/Windows apertados "sozinhos", ainda não enviados
        self._tap = QTimer(self)  # toque de Alt/Windows sozinho: só vai se o foco não sair logo em seguida
        self._tap.setSingleShot(True)
        self._tap.setInterval(250)
        self._tap.timeout.connect(self._send_tap)
        self._tap_keys = []
        # enquanto a janela é arrastada, escala rápido; quando para, redesenha com suavização
        self._resizing = False
        self._smooth = QTimer(self)
        self._smooth.setSingleShot(True)
        self._smooth.setInterval(160)
        self._smooth.timeout.connect(self._end_resize)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._resizing = True
        self._smooth.start()

    def _end_resize(self):
        self._resizing = False
        self.update()

    def set_image(self, client):
        self.img = QImage(client.fb, client.width, client.height, client.width * 4, QImage.Format_RGB32)
        self._fb_ref = client.fb
        if not self.s.scale:
            self.setFixedSize(client.width, client.height)
        self.update()

    def update_rects(self, rects):
        """Redesenha só o que mudou na tela remota (bem mais leve que a janela inteira)."""
        if self.img is None or not self.isVisible():
            return
        t = self.target()
        if len(rects) > 24 or t.width() == 0:
            self.update()
            return
        kx, ky = t.width() / self.img.width(), t.height() / self.img.height()
        for x, y, w, h in rects:
            self.update(int(t.x() + x * kx) - 1, int(t.y() + y * ky) - 1, int(w * kx) + 3, int(h * ky) + 3)

    def target(self):
        if self.img is None:
            return QRect()
        iw, ih = self.img.width(), self.img.height()
        if not self.s.scale:
            return QRect(0, 0, iw, ih)
        W, H = self.width(), self.height()
        k = min(W / iw, H / ih)
        w, h = int(iw * k), int(ih * k)
        return QRect((W - w) // 2, (H - h) // 2, w, h)

    def paintEvent(self, ev):
        p = QPainter(self)
        r = ev.rect()
        if self.img is None:
            p.fillRect(r, QColor("#000000"))
            p.end()
            return
        t = self.target()
        if not t.contains(r):
            p.fillRect(r, QColor("#000000"))
        part = r.intersected(t)
        if not part.isEmpty():
            kx, ky = self.img.width() / t.width(), self.img.height() / t.height()
            src = QRectF((part.x() - t.x()) * kx, (part.y() - t.y()) * ky, part.width() * kx, part.height() * ky)
            if self.s.scale and kx > 1.0 and not self._resizing:
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawImage(QRectF(part), self.img, src)  # só o pedaço que mudou
        p.end()

    def _remote(self, pos):
        t = self.target()
        if self.img is None or t.width() == 0:
            return 0, 0
        x = (pos.x() - t.x()) * self.img.width() / t.width()
        y = (pos.y() - t.y()) * self.img.height() / t.height()
        return x, y

    def _send_pointer(self, pos, mask):
        if self.s.view_only or not self.s.client:
            return
        x, y = self._remote(pos)
        self.s.client.pointer(x, y, mask)

    def mouseMoveEvent(self, ev):
        now = time.monotonic()
        if now - self._last_move < 0.012 and not ev.buttons():
            return  # ~80 eventos/s bastam
        self._last_move = now
        self._send_pointer(ev.position(), keys.mouse_mask(ev.buttons()))

    def mousePressEvent(self, ev):
        self.setFocus()
        self._send_pointer(ev.position(), keys.mouse_mask(ev.buttons()))

    def mouseReleaseEvent(self, ev):
        self._send_pointer(ev.position(), keys.mouse_mask(ev.buttons()))

    def wheelEvent(self, ev):
        d = ev.angleDelta()
        base = keys.mouse_mask(ev.buttons())
        steps = []
        if d.y():
            steps += [8 if d.y() > 0 else 16] * max(1, abs(d.y()) // 120)
        if d.x():
            steps += [32 if d.x() > 0 else 64] * max(1, abs(d.x()) // 120)
        for b in steps:
            self._send_pointer(ev.position(), base | b)
            self._send_pointer(ev.position(), base)

    def event(self, ev):
        # Tab e Shift+Tab vão para o computador remoto, não para o foco do Qt
        if ev.type() == ev.Type.KeyPress and ev.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.keyPressEvent(ev)
            return True
        if ev.type() == ev.Type.ShortcutOverride:
            ev.accept()  # atalhos do app não roubam teclas da sessão
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        self._key(ev, True)

    def keyReleaseEvent(self, ev):
        self._key(ev, False)

    # Alt esquerdo e Windows só vão ao remoto quando outra tecla vem junto (Alt+F4, Win+E). Apertados e soltos
    # sozinhos, vão um instante depois — se o foco não sair antes. Assim o Alt+Tab e a tecla Meta do KDE (que
    # tiram o foco do app) não ativam o menu do programa remoto nem abrem o Menu Iniciar do Windows.
    DEFER = (0xFFE9, 0xFFEB, 0xFFEC)

    def _send(self, k, down):
        self.s.client.key(k, down)
        if down and k not in self._down:
            self._down.append(k)
        elif not down and k in self._down:
            self._down.remove(k)

    def _key(self, ev, down):
        if self.s.view_only or not self.s.client:
            return
        k = keys.keysym(ev)
        if not k:
            return
        if k in self.DEFER and k not in self._down:
            if down:
                if k not in self._held and not ev.isAutoRepeat():
                    self._held.append(k)
            elif k in self._held:
                self._held.remove(k)  # toque sozinho: manda daqui a pouco, se o foco continuar aqui
                self._tap_keys.append(k)
                self._tap.start()
            return
        if down:
            self._send_tap()
            for h in self._held:  # virou combinação: agora o Alt/Windows vai antes da tecla
                self._send(h, True)
            self._held.clear()
        self._send(k, down)

    def _send_tap(self):
        self._tap.stop()
        ks, self._tap_keys = self._tap_keys, []
        if self.s.client and not self.s.view_only:
            for k in ks:
                self.s.client.key(k, True)
                self.s.client.key(k, False)

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.s._local_clip()

    def focusOutEvent(self, ev):
        # saiu da sessão: Alt/Windows que ainda não foram não vão mais (eram atalho do Linux, como Alt+Tab),
        # e tudo que o remoto acha que está apertado é solto, para nenhuma tecla ficar "presa" lá
        self._tap.stop()
        self._tap_keys.clear()
        self._held.clear()
        if self.s.client and not self.s.view_only:
            for k in list(self._down):
                self.s.client.key(k, False)
            self._down.clear()
            for k in (0xFFE1, 0xFFE2, 0xFFE3, 0xFFE4, 0xFFE9, 0xFFEA, 0xFE03, 0xFFEB, 0xFFEC):
                self.s.client.key(k, False)
        super().focusOutEvent(ev)

    def enterEvent(self, ev):
        # com o mouse sobre a sessão, o teclado vai para ela (como nas sessões RDP/SSH)
        if self.s.state == "connected" and self.window().isActiveWindow() and not QApplication.activePopupWidget():
            self.setFocus()
        super().enterEvent(ev)


class VNCSession(Session):
    proto = "VNC"

    def __init__(self, *a, **kw):
        self.client = None
        self.bridge = _Bridge()
        super().__init__(*a, **kw)
        b = self.bridge
        b.connected.connect(self._on_connected)
        b.resized.connect(self._on_resized)
        b.updated.connect(self.vv.update_rects)
        b.cursor.connect(self._on_cursor)
        b.clip.connect(self._on_clip)
        b.closed.connect(self._on_closed)
        b.ask_pw.connect(self._ask_pw)
        self._pw_event = threading.Event()
        self._pw_value = None
        self._last_clip = None
        self._clip_dirty = False
        # só marca: ler a área de transferência na hora trava o app enquanto o dono dela responde (ex.: uma
        # cópia feita na sessão RDP, que o FreeRDP busca no Windows). O texto vai para o VNC quando o foco entra.
        QGuiApplication.clipboard().dataChanged.connect(self._clip_changed)

    def _make_view(self):
        self.vv = VNCView(self)
        self.area = QScrollArea()
        self.area.setWidget(self.vv)
        self.area.setWidgetResizable(self.conn.scale)
        self.area.setAlignment(Qt.AlignCenter)
        self.area.setStyleSheet("QScrollArea { background:#000; border:none; }")
        self.area.viewport().setObjectName("VncViewport")
        self.area.viewport().setStyleSheet("QWidget#VncViewport { background:#000; }")
        return self.area

    def supports(self, feature):
        return feature in ("screenshot", "fullscreen", "scale", "view_only", "grab", "cad")

    def _start_engine(self):
        self.hangup(silent=True, keep_tunnel=True)
        self.set_state("connecting", f"Abrindo {self.conn.address()}…")
        self.started = time.time()
        self.view_only = self.conn.vnc_view_only if self.view_only is None else self.view_only
        host, port = self.target()
        c = vnc.Client(host, port, password=self.password,
                       username=self.conn.username, quality=self.conn.vnc_quality, shared=self.conn.vnc_shared,
                       encryption=self.conn.vnc_encryption, tls_min=self.conn.vnc_tls_min,
                       verify_cert=self.conn.vnc_verify_cert, ca_file=self.conn.vnc_ca_file)
        b = self.bridge
        c.on_connected = b.connected.emit
        c.on_resize = b.resized.emit
        c.on_update = b.updated.emit
        c.on_cursor = b.cursor.emit
        c.on_clipboard = b.clip.emit
        c.on_closed = b.closed.emit
        c.need_password = self._need_password_thread
        self.client = c
        self.log.emit("info", f"VNC: conectando a {host}:{port}" + (" (túnel SSH)" if self.tunnel else ""))
        c.start()

    def _need_password_thread(self):
        self._pw_event.clear()
        self.bridge.ask_pw.emit()
        self._pw_event.wait()
        return self._pw_value

    def _ask_pw(self):
        from .dialogs import ask_password
        res = ask_password(self.window(), self.conn, "O servidor VNC pediu uma senha.")
        self._pw_value = res[0] if res else None
        if res:
            self.password = res[0]
            self.remember_request = res[1]
        self._pw_event.set()

    def _on_connected(self):
        c = self.client
        self.resolution = f"{c.width}×{c.height}"
        self.vv.set_image(c)
        self.log.emit("ok", f"VNC: conectado a {c.name or self.conn.host} ({c.protocol}, segurança: {c.security})")
        self.set_state("connected")
        self.vv.setFocus()

    def _on_resized(self, w, h):
        self.resolution = f"{w}×{h}"
        self.vv.set_image(self.client)
        self.state_changed.emit(self)

    def _on_cursor(self, w, h, hx, hy, argb):
        if w == 0 or h == 0:
            self.vv.setCursor(Qt.BlankCursor)
            return
        img = QImage(argb, w, h, w * 4, QImage.Format_ARGB32).copy()
        self.vv.setCursor(QCursor(QPixmap.fromImage(img), hx, hy))

    def _on_clip(self, text):
        self._last_clip = text
        QGuiApplication.clipboard().setText(text)

    def _clip_changed(self):
        self._clip_dirty = True
        if self.vv.hasFocus():  # já está na sessão VNC: manda agora
            self._local_clip()

    def _local_clip(self):
        """Envia o texto copiado neste computador para o VNC (só quando a sessão recebe o foco)."""
        if not self._clip_dirty or not self.client or self.state != "connected" or self.view_only:
            return
        cb = QGuiApplication.clipboard()
        if cb.ownsClipboard():  # foi o próprio VNC que escreveu
            self._clip_dirty = False
            return
        self._clip_dirty = False
        md = cb.mimeData()
        if md is None or not md.hasText():  # só texto: imagens e arquivos não vão pelo VNC
            return
        t = md.text()
        if t and t != self._last_clip:
            self._last_clip = t
            self.client.clipboard(t)

    def _on_closed(self, err):
        self.client_ref = self.client
        if self.state == "closed":
            return
        was_live = self.state == "connected"
        if err is None:
            self.log.emit("info", f"VNC: {self.conn.address()} desconectado")
            if was_live or self.reconnects:
                self.lost("O servidor VNC fechou a conexão.")
            else:
                self.set_state("closed", "A conexão foi encerrada.")
        elif err.kind == "cancel":
            self.set_state("closed", "Conexão cancelada.")
        else:
            self.log.emit("error", f"VNC {self.conn.address()}: {err}")
            if err.kind == "auth":
                self.password = ""
            self.fail(str(err), err.kind in ("net", "closed", "proto"))
            if err.kind == "auth":
                self.auth_failed.emit(self)

    def hangup(self, silent=False, keep_tunnel=False):
        self._rc_timer.stop()
        if not keep_tunnel:
            self.close_tunnel()
        if self.client:
            c, self.client = self.client, None
            for cb in ("on_closed", "on_update", "on_resize", "on_cursor", "on_clipboard", "on_connected",
                       "on_bell"):
                setattr(c, cb, None)
            c.need_password = None
            self._pw_value = None
            self._pw_event.set()
            c.stop()
            if c.thread is not None:
                c.thread.join(1.5)
            if not silent:
                self.log.emit("info", f"VNC: {self.conn.address()} desconectado pelo usuário")
        if not silent and self.state != "closed":
            self.set_state("closed", "Você encerrou a conexão.")

    def screenshot(self):
        if self.vv.img is None:
            return None
        return self.vv.img.copy()

    def set_scale(self, on):
        self.scale = on
        self.area.setWidgetResizable(on)
        if on:
            self.vv.setMinimumSize(0, 0)
            self.vv.setMaximumSize(16777215, 16777215)
        elif self.vv.img is not None:
            self.vv.setFixedSize(self.vv.img.size())
        self.vv.update()

    def set_view_only(self, on):
        self.view_only = on
        self.vv.setCursor(Qt.ArrowCursor if on else Qt.BlankCursor)

    def set_grab(self, on):
        self.grab = on
        if on:
            self.vv.setFocus()

    def send_cad(self):
        if self.client and not self.view_only:
            self.client.ctrl_alt_del()

    def focus_remote(self):
        self.vv.setFocus()


# ====================================================================== RDP / SSH embutidos

class EmbedHost(QWidget):
    """Janela X11 nativa que recebe o FreeRDP (/parent-window) ou o xterm (-into)."""

    resized = Signal()

    def __init__(self, bg="#000000"):
        super().__init__()
        self.bg = bg
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"background:{bg};")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 200)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.bg))
        p.end()

    def wid(self):
        return int(self.winId())

    def phys_size(self):
        r = self.devicePixelRatioF()
        return max(320, int(self.width() * r)), max(200, int(self.height() * r))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.resized.emit()

    def sizeHint(self):
        return QSize(1280, 800)


class ProcessSession(Session):
    """Base das sessões que rodam um programa externo dentro da aba."""
    BG = "#000000"  # fundo em volta da janela embutida

    def __init__(self, *a, **kw):
        self.proc = None
        self.child = None
        self.output = ""
        self.embedded = False
        self._focused_child = False
        super().__init__(*a, **kw)
        self.poll = QTimer(self)
        self.poll.setInterval(40)  # procura a janela do motor com frequência só enquanto conecta
        self.poll.timeout.connect(self._poll)
        self.hover = QTimer(self)
        self.hover.setInterval(150)
        self.hover.timeout.connect(self._hover_focus)
        QApplication.instance().focusChanged.connect(self._app_focus_changed)
        QApplication.instance().applicationStateChanged.connect(self._app_state)
        # a janela do FreeRDP acompanha a aba; o pedido de resolução ao Windows sai depois que o arraste para
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self._fit)
        self.host.resized.connect(self._schedule_fit)
        self._expose = QTimer(self)
        self._expose.setSingleShot(True)
        self._expose.setInterval(250)
        self._expose.timeout.connect(lambda: self.child and x11.expose(self.child))
        self.host.resized.connect(self._expose.start)
        # depois de a janela mudar de tamanho, o Windows troca de resolução e às vezes não manda a imagem nova
        # inteira (a sessão fica branca até algo mudar na tela): pede a tela de novo quando tudo assenta
        self._refresh_t = QTimer(self)
        self._refresh_t.setSingleShot(True)
        self._refresh_t.timeout.connect(self._refresh_step)
        self._refresh_left = 0

    def schedule_refresh(self, first=1500):
        """Pede ao servidor a tela inteira de novo daqui a pouco (e mais uma vez depois, por garantia)."""
        if self.proto != "RDP":
            return
        self._refresh_left = 2
        self._refresh_t.start(first)

    def refresh_screen(self):
        """Redesenha a sessão com a imagem atual do computador remoto (sem reconectar)."""
        if not self.child or self.state != "connected":
            return
        had = x11.input_focus() in x11.descendants(self.child)
        from .keyguard import KeyGuard
        t = KeyGuard.get().track_of(self)
        if t:  # o foco sai e volta por um instante: não é Alt+Tab
            t.held.clear()
            t.last_tap = None
        x11.remap(self.child, self.host.wid(), refocus=had)

    def _refresh_step(self):
        self.refresh_screen()
        self._refresh_left -= 1
        if self._refresh_left > 0:
            self._refresh_t.start(2500)

    def _schedule_fit(self):
        """Ajuste depois que o arraste para. Quando a mudança vai para o servidor (resolução automática do RDP),
        espera mais: cada troca de resolução no Windows leva um tempo e pisca a tela, então trocar várias vezes
        durante o arraste é o que dá as travadas. Quando é só escala local, ajusta quase na hora."""
        self._last_resize = time.monotonic()
        self._fit_timer.setInterval(450 if self._server_resizes() else 40)
        self._fit_timer.start()

    def _server_resizes(self):
        return False

    def _make_view(self):
        self.host = EmbedHost(self.BG)
        self.area = QScrollArea()
        self.area.setWidget(self.host)
        self.area.setWidgetResizable(True)
        self.area.setAlignment(Qt.AlignCenter)
        self.area.setObjectName("EmbedArea")
        self.area.setStyleSheet(f"QScrollArea#EmbedArea {{ background:{self.BG}; border:none; }}")
        self.area.viewport().setObjectName("EmbedViewport")
        self.area.viewport().setStyleSheet(f"QWidget#EmbedViewport {{ background:{self.BG}; }}")
        return self.area

    def can_embed(self):
        return bool(self.settings is None or self.settings["embed_sessions"]) and \
            QGuiApplication.platformName() == "xcb" and x11.available()

    def argv(self):
        """(argv, stdin, embutido)"""
        raise NotImplementedError

    def _start_engine(self):
        self.hangup(silent=True, keep_tunnel=True)
        self.output = ""
        self.child = None
        self.was_connected = False
        self.set_state("connecting", f"Abrindo {self.conn.address()}…")
        self.started = time.time()
        try:
            argv, stdin, embedded = self.argv()
        except RuntimeError as e:
            self.set_state("error", str(e))
            return
        self.embedded = embedded
        p = QProcess(self)
        env = QProcessEnvironment()
        for k, v in paths.clean_env().items():
            env.insert(k, v)
        p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._proc_error)
        self.proc = p
        shown = [a if not a.startswith("/p:") else "/p:****" for a in argv]
        self.log.emit("info", f"{self.proto}: {' '.join(shown)}")
        self._engine = argv[0]
        run = paths.die_with_parent(argv)
        p.start(run[0], run[1:])
        if stdin:
            p.write(stdin.encode())
        p.closeWriteChannel()
        if embedded:
            self.poll.start()
        else:
            QTimer.singleShot(2500, self._external_alive)

    def _external_alive(self):
        if self.proc and self.proc.state() == QProcess.Running and self.state == "connecting":
            self.set_state("external", f"A sessão foi aberta em uma janela separada ({self.external_why()}). "
                                       "Feche aquela janela ou clique em Encerrar.")

    def external_why(self):
        return "sem X11/XWayland não dá para embutir na aba"

    def _read(self):
        if not self.proc:
            return
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.output = (self.output + data)[-60000:]
        if self.state == "connecting" and self.proto == "RDP":
            for n, rx in RDP_STEP:
                if rx.search(data):
                    self.status_page.live.reach(n)
                    break
        self.on_output(data)

    def on_output(self, data):
        pass

    def _poll(self):
        if not self.proc:
            self.poll.stop()
            return
        kids = x11.foreign_children(self.host.wid())  # sem as janelas auxiliares do próprio Qt
        if kids:
            if self.child != kids[-1]:
                self.child = kids[-1]
                self.child_initial = x11.geometry(self.child)  # tamanho que o programa escolheu (área remota)
            self._fit()
            if self.state == "connecting":
                self.on_child_ready()
            if self.state == "connected":
                self.poll.stop()
                self.hover.start()
        elif self.state == "connecting":
            # o FreeRDP às vezes fica parado depois de um erro fatal em vez de sair: encerra e explica
            age = time.time() - (self.started or 0)
            if self.proto == "RDP" and re.search(r"\(Y/T/N\)|trust the above certificate", self.output):
                # o FreeRDP parou perguntando se confia no certificado: quem decide é o usuário, numa janela
                m = re.findall(r"remote host is ([0-9a-fA-F:]{20,})", self.output)
                fp = m[-1] if m else ""
                info = "\n".join(ln.strip() for ln in self.output.splitlines()
                                 if re.match(r"\s*(Common Name|Subject|Issuer|Valid)", ln))
                self.poll.stop()
                p, self.proc = self.proc, None
                try:
                    p.finished.disconnect(self._finished)
                except (RuntimeError, TypeError):
                    pass
                p.kill()
                p.waitForFinished(1500)
                self.child = None
                self.set_state("error", "O certificado do servidor não é confiável ou não confere com o esperado.")
                if fp:
                    self.cert_prompt.emit(self, fp, info)
                return
            fatal = re.search(r"ERRCONNECT_\w+", self.output)
            if (fatal and age > 2.5) or age > 45:
                self.poll.stop()
                p, self.proc = self.proc, None
                try:
                    p.finished.disconnect(self._finished)
                except (RuntimeError, TypeError):
                    pass
                p.kill()
                p.waitForFinished(1500)
                self.proc = p
                self._finished(-1 if fatal else -2, None)

    def on_child_ready(self):
        self.was_connected = True
        self.set_state("connected")
        if self.proto == "RDP":
            self._guard(True)
        self.focus_remote()

    def _fit(self):
        if self.child and self.embedded:
            w, h = self.host.phys_size()
            x11.fit(self.child, w, h)

    def watch(self):
        """Chamado a cada ~1 s com a sessão conectada."""

    def _hover_focus(self):
        """Foco acompanha o mouse: com o ponteiro sobre a sessão, o teclado vai para ela."""
        if not self.child or self.state != "connected":
            return
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self._ticks % 4 == 0:
            self.watch()
        if not self.isVisible():
            return
        # onde o teclado está, sem depender do Qt: no XWayland (KDE em Wayland) o Qt não se vê como ativo enquanto
        # o teclado está na janela do FreeRDP, então "saiu do app" nem sempre é avisado. Lembrar aqui que o
        # teclado estava na sessão é o que faz ele voltar para ela quando o usuário volta ao app.
        cur0 = x11.input_focus()
        tree = getattr(self, "_child_tree", None)
        if tree is None or self.child not in tree or (cur0 and cur0 not in tree and self._ticks % 8 == 0):
            tree = self._child_tree = x11.descendants(self.child)
        if cur0 in tree:
            self.kbd_home = True
        win = self.window()
        # "o app está com o teclado": pelo Qt ou pelo próprio X (no XWayland o Qt se acha inativo enquanto o
        # teclado está na janela do FreeRDP, e este acompanhamento parava; clicar num campo do app não tirava o
        # teclado da sessão)
        has_kbd = win.isActiveWindow() or cur0 in tree or (cur0 > 1 and x11.inside(cur0, int(win.winId())))
        if not has_kbd or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            self._focused_child = False
            return
        inside = self.host.rect().contains(self.host.mapFromGlobal(QCursor.pos()))
        if inside:
            self.hovered.emit(self)
        if inside or self.grab:
            # confere o foco de verdade: um clique na barra, num menu ou a troca de janela (Alt+Tab) devolvem o
            # teclado para o app e a sessão "para de digitar". Se o foco não está na sessão, devolve.
            cur = x11.input_focus()
            kids = getattr(self, "_child_tree", None)
            if kids is None or self.child not in kids or (cur and cur not in kids and self._ticks % 8 == 0):
                kids = self._child_tree = x11.descendants(self.child)
            # só devolve o teclado se ele ainda está dentro do RemoteScope (ex.: depois de clicar na barra).
            # Se o foco foi para outro programa, não mexe: senão o app "puxa" a janela de volta.
            ours = cur in kids or x11.inside(cur, int(self.window().winId()))
            if ours and (not self._focused_child or cur not in kids):
                x11.focus(self.child)
                self._focused_child = True
        elif self._focused_child:
            # o mouse saiu da sessão. Só devolve o teclado para o resto do app se o ponteiro continua sobre a
            # janela do RemoteScope (barra, lista…). Se foi para outro programa, não ativa nada: antes o app
            # chamava activateWindow() aqui e "puxava" a janela de volta ao clicar fora.
            self._focused_child = False
            if win.frameGeometry().contains(QCursor.pos()) and x11.input_focus() in (getattr(self, "_child_tree", None) or ()):
                x11.focus(int(win.winId()))
                if not self._typing_widget(QApplication.focusWidget()):
                    self.host.setFocus()  # sem roubar o foco de um campo que o usuário acabou de clicar
                self.kbd_home = False  # o teclado foi para o resto do app (barra, lista): fica lá ao voltar

    def _park_focus(self):
        """Antes de fechar a janela do motor (encerrar, reconectar, reajustar a resolução): se o teclado está nela,
        passa para a aba. Senão o X manda o foco para a raiz da tela quando a janela some, o gerenciador de janelas
        tira o foco do app e o teclado não volta para a sessão nova."""
        if self.child and self.embedded and x11.input_focus() in x11.descendants(self.child):
            x11.focus(self.host.wid())

    kbd_home = False  # o teclado estava na sessão (e não em outra parte do app) da última vez que esteve no app

    def _app_focus_changed(self, old, new):
        """Clicar num campo de texto ou numa lista do app tira o teclado da sessão de propósito: ao voltar para o
        app, ele fica onde o usuário deixou. Botões não contam (clicar neles não é "ir digitar ali"), nem a troca
        que o Qt faz ao reativar a janela."""
        if new is None or new is self.host or new.window() is not self.window():
            return
        recent = old is None or time.monotonic() - getattr(self, "_activated_at", 0) < 0.6
        if recent and not new.rect().contains(new.mapFromGlobal(QCursor.pos())):
            return  # o Qt devolvendo o foco ao reativar a janela, não um clique do usuário
        if self._typing_widget(new):
            self.kbd_home = False

    def focus_remote(self):
        if self.child:
            self.kbd_home = True
            self._focused_child = False
            QTimer.singleShot(60, lambda: self.child and x11.focus(self.child))

    def changeEvent(self, ev):
        if ev.type() == ev.Type.ActivationChange:
            self._activation(self.window().isActiveWindow())
        super().changeEvent(ev)

    def _app_state(self, state):
        # o aviso de "janela ativada" do Qt nem sempre chega ao widget da sessão (a janela do FreeRDP embutida
        # confunde o Qt, principalmente no XWayland). O estado do aplicativo e o aviso na janela principal chegam;
        # o do aplicativo vem um instante antes de a janela constar como ativa, então confere logo depois.
        if state == Qt.ApplicationActive:
            QTimer.singleShot(30, lambda: self._activation(self.window().isActiveWindow()))
        else:
            self._activation(False)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.ActivationChange and obj is getattr(self, "_watched_win", None):
            self._activation(obj.isActiveWindow())
        return super().eventFilter(obj, ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        win = self.window()
        if win is not self and win is not getattr(self, "_watched_win", None):
            if getattr(self, "_watched_win", None) is not None:
                self._watched_win.removeEventFilter(self)
            self._watched_win = win
            win.installEventFilter(self)

    def _activation(self, active):
        """Saiu do app ou voltou para ele (Alt+Tab, clique na barra de tarefas ou na janela)."""
        if active == getattr(self, "_was_active", None):
            return
        self._was_active = active
        if self.state != "connected" or not self.child:
            return
        from .keyguard import KeyGuard
        if not active:
            # saiu do app: lembra se o teclado estava na sessão, para devolvê-lo ao voltar
            g = KeyGuard.get()
            if (g.kbd_was_in(self) if g.track_of(self) else self._focused_child):
                self.kbd_home = True
        elif self.isVisible():
            self._activated_at = time.monotonic()
            # decide um instante depois, quando o clique que trouxe a janela (se foi um clique) já chegou ao app
            QTimer.singleShot(80, self._return_keyboard)

    @staticmethod
    def _typing_widget(w):
        """O widget (ou o pai próximo dele) é um lugar onde se digita? (campo, caixa de seleção editável, lista)"""
        from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit,
                                       QTextEdit)
        kinds = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QAbstractItemView, QComboBox)
        for _ in range(3):
            if w is None:
                return False
            if isinstance(w, kinds) and not (isinstance(w, QComboBox) and not w.isEditable()):
                return True
            w = w.parentWidget()
        return False

    def _return_keyboard(self):
        """Voltou ao app: o teclado volta para a sessão se estava nela, se o mouse está sobre ela ou no modo Teclado
        — mesmo com o mouse na barra de tarefas ou na barra de título. Se a volta foi um clique num campo do app
        (o endereço, a busca), o teclado fica no campo."""
        if not self._was_active or self.state != "connected" or not self.child:
            return
        if self._typing_widget(QApplication.widgetAt(QCursor.pos())):
            self.kbd_home = False
            return
        inside = self.host.rect().contains(self.host.mapFromGlobal(QCursor.pos()))
        if inside or self.grab or self.kbd_home:
            self.focus_remote()

    def _guard(self, on):
        """Liga/desliga o vigia do teclado (ver keyguard.py). Só no RDP."""
        from .keyguard import KeyGuard
        g = KeyGuard.get()
        if on and self.child and g.ok():
            g.attach(self, x11.descendants(self.child), getattr(self, "defer_alt", False))
        else:
            g.detach(self)

    def _proc_error(self, err):
        if err == QProcess.FailedToStart:
            self.set_state("error", f"Não foi possível iniciar {getattr(self, '_engine', '') or self.proc.program()}. "
                                    "Veja o Diagnóstico.")
            self.proc = None

    def _finished(self, code, status):
        if self.proc:
            self._read()
        self._guard(False)
        self.poll.stop()
        self.hover.stop()
        self.child = None
        out = self.output
        self.proc = None
        if self.state == "closed":
            return
        res = self.explain(out, code)
        if res is None and code == -2:
            res = ("net", "O servidor não respondeu a tempo (45 s). Confira o endereço, a porta e o firewall.")
        tail = "\n".join(out.strip().splitlines()[-12:])
        live = self.state == "connected"
        if res is None:
            self.log.emit("info", f"{self.proto}: {self.conn.address()} encerrado (código {code})")
            self.set_state("closed", "A sessão foi encerrada.")
        elif res[0] == "retry":
            return
        else:
            cat, msg = res
            self.log.emit("error", f"{self.proto} {self.conn.address()}: {msg}\n{tail}")
            if cat == "auth":
                self.password = ""
            if live and cat in ("net", "other", "lost"):
                self.lost("A conexão caiu: " + msg[0].lower() + msg[1:])
            else:
                self.fail(msg, cat in ("net", "lost"))
            if cat == "auth":
                self.auth_failed.emit(self)

    def explain(self, out, code):
        return None

    def hangup(self, silent=False, keep_tunnel=False):
        self._guard(False)
        self._rc_timer.stop()
        if not keep_tunnel:
            self.close_tunnel()
        self.poll.stop()
        self.hover.stop()
        self._park_focus()
        if self.proc:
            p, self.proc = self.proc, None
            try:
                p.finished.disconnect(self._finished)
            except (RuntimeError, TypeError):
                pass
            p.terminate()
            if not p.waitForFinished(2500):
                p.kill()
                p.waitForFinished(1000)
            if not silent:
                self.log.emit("info", f"{self.proto}: {self.conn.address()} encerrado pelo usuário")
        self.child = None
        if not silent and self.state != "closed":
            self.set_state("closed", "Você encerrou a conexão.")

    def screenshot(self):
        if not self.embedded or self.state != "connected":
            return None
        scr = self.host.screen() or QGuiApplication.primaryScreen()
        # a janela do programa (sem as faixas pretas de quando a imagem é escalada)
        pm = scr.grabWindow(self.child or self.host.wid())
        img = pm.toImage() if not pm.isNull() else None
        from . import thumbs
        if (img is None or thumbs.is_blank(img)) and self.isVisible():
            # com alguns compositores (Cinnamon/Muffin, KWin) a janela embutida volta preta: copia a área da tela
            r = self.host.rect()
            top_left = self.host.mapToGlobal(r.topLeft()) - scr.geometry().topLeft()
            pm2 = scr.grabWindow(0, top_left.x(), top_left.y(), r.width(), r.height())
            if not pm2.isNull():
                img2 = pm2.toImage()
                if not thumbs.is_blank(img2):
                    img = img2
        return img


class RDPSession(ProcessSession):
    proto = "RDP"

    def supports(self, feature):
        return feature in ("screenshot", "fullscreen", "grab", "cad", "scale")

    def external_why(self):
        if rdp.remoteapp(self.conn):
            return f"RemoteApp: só o programa {rdp.remoteapp(self.conn)[0]}, sem a área de trabalho"
        if self.conn.rdp_multimon:
            return "tela cheia em todos os monitores; Ctrl+Alt+Enter sai da tela cheia"
        return super().external_why()

    def argv(self):
        fr = self.env.freerdp if self.env else None
        if not fr:
            raise RuntimeError("O FreeRDP não está instalado. Abra o Diagnóstico e clique em Instalar.")
        sep = rdp.separate_window(self.conn)
        embed = self.can_embed() and fr["x11"] and not sep
        if self.can_embed() and not fr["x11"] and not sep:
            x = next((f for f in fr["all"] if f["x11"]), None)
            if x:
                fr, embed = x, True
        if not embed and not sep:
            # fora do X11: prefere o cliente SDL/Wayland, que abre a própria janela
            fr = next((f for f in fr["all"] if not f["x11"]), fr)
        size = self.host.phys_size() if embed else None
        auto = self.conn.resolution in ("", "auto")
        if auto and embed and self.conn.rdp_server_size == "nodisp@2" and not getattr(self, "fallback_size", None):
            # servidor que não muda de resolução com a sessão aberta: abre no tamanho da aba e escala ao redimensionar
            self.fallback_size = size
            self.scale = True
        self.launch_size = size
        self.disp_ok = False
        self._resized = False
        argv, stdin = rdp.build(self.conn, fr, self.password, size=size, parent=self.host.wid() if embed else None,
                                settings=self.settings, scale=self.scale,
                                smart_fallback=self.server_fixed() is not None,
                                no_audio=getattr(self, "no_audio", False) or not deps.audio_available(),
                                target=self.target(),
                                grab_keyboard=self.grab,
                                system_layout=deps.system_keyboard(),
                                watch_display=auto and embed and self.server_fixed() is None)
        self.defer_alt = "+defer-alt" in (stdin or "") or "+defer-alt" in argv
        return argv, stdin, embed

    DISP_RE = re.compile(r"DisplayControlCapsPdu|ChannelName=Microsoft::Windows::RDS::DisplayControl|"
                         r"process_create_request.*DisplayControl", re.I)

    def on_output(self, data):
        if not self.disp_ok and self.DISP_RE.search(data):
            self.disp_ok = True  # o servidor abriu o canal de resolução dinâmica: a área remota acompanha a aba

    def server_fixed(self):
        """Tamanho fixo do servidor, se ele não muda de resolução (detectado agora ou numa conexão anterior)."""
        if getattr(self, "fallback_size", None):
            return self.fallback_size
        # "@2": aprendido pela detecção atual (valores antigos eram gravados até durante o redimensionamento
        # da janela e travavam a resolução automática; são ignorados)
        m = re.match(r"^(\d+)x(\d+)@2$", self.conn.rdp_server_size or "")
        if m and self.conn.resolution in ("", "auto"):
            return int(m.group(1)), int(m.group(2))
        return None

    def remote_fixed(self):
        """Tamanho da área remota quando ela não acompanha a janela (resolução fixa ou servidor fixo)."""
        m = re.match(r"^(\d+)x(\d+)$", self.conn.resolution or "")
        if m:
            return int(m.group(1)), int(m.group(2))
        return self.server_fixed()


    def on_child_ready(self):
        rf = self.remote_fixed()
        g0, ls = getattr(self, "child_initial", None), getattr(self, "launch_size", None)
        if not rf and g0 and ls and min(g0) >= 200 and (abs(g0[0] - ls[0]) > 8 or abs(g0[1] - ls[1]) > 8):
            # o FreeRDP abriu a janela no tamanho do servidor, não no pedido: o servidor tem tamanho fixo.
            # Ajustar a janela à aba cortaria a imagem (some a barra de tarefas); escala para caber inteira.
            super().on_child_ready()
            self._fallback(f"{g0[0]}x{g0[1]}@2", g0[:2], f"o servidor abriu em {g0[0]}×{g0[1]}, não no tamanho da aba")
            return
        self.resolution = "{}×{}".format(*(rf or self.host.phys_size()))
        super().on_child_ready()
        self._fit()
        # registro para o Diagnóstico: ajuda a entender problemas de tamanho/escala
        r = self.host.devicePixelRatioF() or 1.0
        self.log.emit("info", f"RDP: conectado · pedido {ls[0]}×{ls[1]} · janela do FreeRDP {g0[0]}×{g0[1]} · "
                              f"aba {self.host.width()}×{self.host.height()} (escala da tela {r:g}) · "
                              f"{'imagem escalada' if self.scale else 'tamanho real'}"
                      if ls and g0 else "RDP: conectado")

    def _geom(self):
        """(x, y, largura, altura) que a janela do FreeRDP deve ter agora, em pixels físicos."""
        rf = self.remote_fixed()
        if not self.scale and (rf or getattr(self, "frozen", None)):
            size = rf or self.frozen
            return 0, 0, size[0], size[1]
        W, H = self.host.phys_size()
        if rf:  # escala mantendo a proporção, centralizada (faixas pretas nas sobras)
            k = min(W / rf[0], H / rf[1])
            w, h = int(rf[0] * k), int(rf[1] * k)
            return (W - w) // 2, (H - h) // 2, w, h
        return 0, 0, W, H

    def _fit(self):
        if not self.child or not self.embedded:
            return
        r = self.host.devicePixelRatioF() or 1.0
        one_to_one = not self.scale and bool(self.remote_fixed() or getattr(self, "frozen", None))
        if one_to_one:
            # tamanho real (1:1) de uma resolução fixa: barras de rolagem se não couber
            x, y, w, h = self._geom()
            if self.area.widgetResizable():
                self.area.setWidgetResizable(False)
            want = (int(w / r), int(h / r))
            if (self.host.width(), self.host.height()) != want:
                self.host.setFixedSize(*want)
        elif not self.area.widgetResizable():
            self.host.setMinimumSize(320, 200)
            self.host.setMaximumSize(16777215, 16777215)
            self.area.setWidgetResizable(True)
        x, y, w, h = self._geom()
        ls = getattr(self, "launch_size", None)
        if ls and (abs(ls[0] - w) > 8 or abs(ls[1] - h) > 8):
            self._resized = True
        changed = getattr(self, "_expected", None) not in (None, (w, h))
        self._expected = (w, h)
        x11.fit(self.child, w, h, x, y)
        if changed:
            self.schedule_refresh()
        if not self.remote_fixed():
            self.resolution = f"{w}×{h}"

    def _server_resizes(self):
        return not self.scale and not self.remote_fixed() and not getattr(self, "frozen", None)

    def watch(self):
        """Confere a janela do FreeRDP (a cada ~0,6 s).
        Resolução automática: o FreeRDP pede ao Windows a nova resolução a cada redimensionamento da janela.
        - Se o servidor nem aceitou o tamanho pedido ao conectar (tamanho fixo), escala a imagem para caber.
        - Se o servidor não tem o canal de resolução dinâmica e a janela mudou de tamanho, escala também
          (senão a parte de baixo, com a barra de tarefas, ficaria cortada).
        Resolução fixa: mantém a resolução e só ajusta a imagem à janela."""
        if not self.child or self._fit_timer.isActive():
            return  # janela sendo redimensionada: confere depois do ajuste
        if self.remote_fixed():
            g = x11.geometry(self.child)
            exp = getattr(self, "_expected", None)
            if g and exp and (abs(g[0] - exp[0]) > 8 or abs(g[1] - exp[1]) > 8):
                self._fit()
            return
        g = x11.geometry(self.child)
        exp = getattr(self, "_expected", None)
        mismatch = bool(g and exp and (abs(g[0] - exp[0]) > 8 or abs(g[1] - exp[1]) > 8))
        age = time.time() - (self.connected_at or time.time())
        if mismatch and not self._resized and not self.disp_ok:
            # sem ninguém ter mexido no tamanho, o servidor trocou a área remota para outro tamanho:
            # ele não aceita a resolução pedida
            return self._fallback(f"{g[0]}x{g[1]}@2", g, f"o servidor ficou em {g[0]}×{g[1]}")
        if mismatch:
            # o Windows escolheu um tamanho um pouco diferente do pedido: pede de novo só uma vez por tamanho
            # (pedir sem parar faz a resolução trocar o tempo todo e a barra de tarefas some e volta)
            if getattr(self, "_last_req", None) != exp:
                self._last_req = exp
                self._fit()
            return
        if self.disp_ok or age < 4:
            return
        ls, now = getattr(self, "launch_size", None), self.host.phys_size()
        if ls and (abs(ls[0] - now[0]) > 8 or abs(ls[1] - now[1]) > 8):
            # a janela mudou de tamanho e o servidor não tem resolução dinâmica: escala a imagem para caber
            self._fallback("nodisp@2", ls, "o servidor não muda de resolução com a sessão aberta")

    def _fallback(self, learned, size, why):
        self.scale = True
        # servidor sem resolução dinâmica: a próxima conexão usa o tamanho atual da aba (e é esse o tamanho remoto);
        # servidor de tamanho fixo: o tamanho é o dele
        self.fallback_size = None if learned == "nodisp@2" else tuple(size)
        self.conn.rdp_server_size = learned
        self.server_size_learned = True
        self.log.emit("warn", f"RDP: {why}; reconectando com a imagem escalada para caber na aba")
        self.resolution = "{}×{}".format(*(self.fallback_size or self.host.phys_size()))
        QTimer.singleShot(0, self._start_engine)

    def explain(self, out, code):
        if not getattr(self, "was_connected", False) and not getattr(self, "no_audio", False) and \
                re.search(r"Unable to load (sound|audio|microphone)|rdpsnd.*error|audin.*error", out, re.I) and \
                "POST_CONNECT_FAILED" in out:
            # sem servidor de som disponível: tenta de novo sem áudio em vez de falhar a conexão
            self.no_audio = True
            self.log.emit("warn", "RDP: o som deste computador não está disponível; conectando sem áudio")
            QTimer.singleShot(0, self._start_engine)
            return ("retry", "")
        if self.conn.rdp_cert == "deny" and "ERRCONNECT_TLS_CONNECT_FAILED" in out \
                and not getattr(self, "was_connected", False):
            return ("cert", "O certificado do servidor não é confiável e a política de certificado é \"Recusar\". "
                            "Use \"Confiar no primeiro uso\" ou informe a impressão digital em Editar → Segurança.")
        return rdp.explain(out, code, connected=getattr(self, "was_connected", False))

    def set_scale(self, on):
        """Ligado: a imagem cabe na janela. Desligado: tamanho real (1:1), com barras de rolagem se precisar.
        Não reconecta: o FreeRDP acompanha o tamanho da janela dele."""
        if on == self.scale:
            return
        if not on and not self.remote_fixed() and self.child:
            self.frozen = x11.geometry(self.child) or self.host.phys_size()  # mantém a resolução atual
        self.scale = on
        self._fit()
        QTimer.singleShot(200, lambda: self.child and x11.expose(self.child))

    def set_grab(self, on):
        self.grab = on
        if on:
            self.focus_remote()

    def send_cad(self):
        # no RDP, Ctrl+Alt+End equivale a Ctrl+Alt+Del dentro da sessão
        if self.child:
            x11.send_combo(self.child, [0xFFE3, 0xFFE9, 0xFF57])


class SSHSession(ProcessSession):
    proto = "SSH"
    BG = ssh.TERM_BG  # o fundo da aba some atrás do terminal (mesma cor)

    def supports(self, feature):
        return feature in ("screenshot", "fullscreen", "grab")

    def argv(self):
        s = self.env.ssh if self.env else None
        if not s:
            raise RuntimeError("O cliente OpenSSH não está instalado. Abra o Diagnóstico e clique em Instalar.")
        if self.can_embed() and self.env.xterm:
            return ssh.xterm_argv(self.env.xterm, self.conn, s["path"], parent=self.host.wid(),
                                  title=self.conn.title()), "", True
        name, term = self.env.term_name, self.env.term_argv
        if self.settings and self.settings["terminal"] != "auto":
            from ..core import deps
            name, term = deps.terminal(self.settings["terminal"])
        if not term:
            raise RuntimeError("Nenhum terminal encontrado para abrir o SSH. Instale o xterm (Diagnóstico).")
        return ssh.external_argv(term, self.conn, s["path"]), "", False

    def explain(self, out, code):
        if code in (0, 130, 143, 15) or code is None:
            return None
        if code == 255 and self.connected_at and time.time() - self.connected_at > 30:
            return "lost", "A conexão SSH caiu."
        return "other", f"O terminal SSH terminou com código {code}."


def make_session(conn, password, settings, env):
    cls = {"VNC": VNCSession, "RDP": RDPSession, "SSH": SSHSession}[conn.protocol]
    s = cls(conn, password, settings, env)
    s.remember_request = False
    return s


def save_screenshot(img, folder, conn):
    os.makedirs(folder, exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in conn.title())[:60]
    path = os.path.join(folder, f"{safe}-{time.strftime('%Y-%m-%d_%H-%M-%S')}.png")
    img.save(path, "PNG")
    return path
