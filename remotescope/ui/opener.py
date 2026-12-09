"""Abrir arquivos .rdp/.remmina e endereços rdp:// vindos de fora (duplo clique no gerenciador de arquivos).

Um RemoteScope só: se ele já está aberto, a segunda chamada entrega o arquivo para a janela aberta e sai.
Um arquivo .rdp pode ter vindo de qualquer lugar (e-mail, download): antes de conectar, mostra o servidor e o
que o arquivo pede para compartilhar, como o Windows faz."""
import html
import os

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket

NAME = f"remotescope-{os.getuid() if hasattr(os, 'getuid') else 0}.instance"  # (a pasta remotescope-<uid> já é o cache)


def wanted(args):
    """Os argumentos que são endereços ou arquivos de conexão."""
    return [a for a in args if a.startswith(("rdp://", "vnc://", "ssh://"))
            or a.lower().endswith((".rdp", ".remmina"))]


def forward(args, timeout=800):
    """Entrega os argumentos ao RemoteScope que já está aberto. False se não há nenhum aberto."""
    s = QLocalSocket()
    s.connectToServer(NAME)
    if not s.waitForConnected(timeout):
        return False
    files = [os.path.abspath(a) if not a.startswith(("rdp://", "vnc://", "ssh://")) else a for a in args]
    s.write(("\n".join(files) + "\n").encode("utf-8"))
    s.waitForBytesWritten(timeout)
    s.disconnectFromServer()
    return True


class Listener(QObject):
    """Recebe o que outra chamada do RemoteScope entregou e abre aqui."""

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.server = QLocalServer(self)
        QLocalServer.removeServer(NAME)  # sobra de um RemoteScope que fechou sem limpar
        self.server.setSocketOptions(QLocalServer.UserAccessOption)  # só o próprio usuário fala com ele
        self.server.listen(NAME)
        self.server.newConnection.connect(self._accept)

    def _accept(self):
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            buf = []
            s.readyRead.connect(lambda s=s, buf=buf: buf.append(bytes(s.readAll())))
            s.disconnected.connect(lambda s=s, buf=buf: self._done(s, buf))

    def _done(self, s, buf):
        buf.append(bytes(s.readAll()))
        s.deleteLater()
        args = [a for a in b"".join(buf).decode("utf-8", "replace").splitlines() if a.strip()]
        # abre fora deste sinal: as perguntas (confirmação, senha) rodam o próprio laço de eventos, e o socket
        # já está sendo apagado
        QTimer.singleShot(0, lambda: self._open(args))

    def _open(self, args):
        w = self.w
        if w.isMinimized():
            w.showNormal()
        w.show()
        w.raise_()
        w.activateWindow()
        open_args(w, args)


def describe(c):
    """O que a conexão vai compartilhar com o computador remoto (para a confirmação)."""
    out = []
    if c.protocol != "RDP":
        return out
    if c.rdp_clipboard:
        out.append("área de transferência")
    if c.rdp_printers:
        out.append("impressoras")
    if c.rdp_share_folder:
        out.append(f"a pasta {c.rdp_share_folder}")
    if c.rdp_home:
        out.append("a sua pasta pessoal")
    if c.rdp_removable:
        out.append("pendrives e HDs externos")
    if c.rdp_smartcard:
        out.append("leitores de cartão (certificado digital)")
    if c.rdp_microphone:
        out.append("microfone")
    return out


def open_args(w, args):
    from ..core import profiles
    from .kit import ask, message
    for a in args:
        if a.startswith(("rdp://", "vnc://", "ssh://")):
            w.go("connections")
            w.p_conn.q_addr.setText(a)
            w.p_conn.quick_connect()
            continue
        low = a.lower()
        if not low.endswith((".rdp", ".remmina")):
            continue
        name = os.path.basename(a)
        try:
            c = profiles.parse_rdp_file(a) if low.endswith(".rdp") else profiles.parse_remmina(a)
        except (OSError, ValueError):
            c = None
        if not c:
            message(w, "Abrir conexão", f"Não foi possível ler o arquivo \"{name}\".", "warn",
                    "Ele não existe mais, não é um arquivo de conexão ou está corrompido.")
            continue
        c.rdp_home = False  # arquivo de fora: a pasta pessoal só com o usuário marcando na conexão
        shares = describe(c)
        what = (f"{c.protocol} · {c.address()}" + (f" · usuário {c.username}" if c.username else "") +
                (f" · programa {c.rdp_remoteapp}" if c.protocol == "RDP" and c.rdp_remoteapp else ""))
        text = (f"Conectar usando o arquivo <b>{html.escape(name)}</b>?<br><br>{html.escape(what)}<br><br>" +
                ("Este arquivo compartilha com o computador remoto: <b>" + html.escape(", ".join(shares)) + "</b>."
                 if shares else "Este arquivo não compartilha nada deste computador.") +
                "<br><br>Só conecte se você confia em quem mandou o arquivo.")
        if not ask(w, "Abrir arquivo de conexão", text, "Conectar", "Cancelar", kind="warn"):
            continue
        w.go("connections")
        w.p_conn.open(c)
