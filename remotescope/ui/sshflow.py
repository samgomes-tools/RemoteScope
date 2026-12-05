"""Ponte entre threads e a interface: abrir SSH (túnel/SFTP) pedindo senha e confirmando chave na tela."""
import threading

from PySide6.QtCore import QObject, Qt, Signal

from ..core import secrets


class _LazySSH:
    """O paramiko demora para carregar (~0,1–0,5 s); só é importado quando um túnel/SFTP é usado de fato."""

    def __getattr__(self, name):
        from ..core import sshlib as m
        return getattr(m, name)


sshlib = _LazySSH()
from ..core.profiles import Connection, parse_address


class Cancelled(Exception):
    pass


class Invoker(QObject):
    """Executa uma função na thread da interface e devolve o resultado para a thread que pediu."""

    sig = Signal(object)

    def __init__(self):
        super().__init__()
        self.sig.connect(self._run, Qt.QueuedConnection)

    def _run(self, job):
        fn, box, ev = job
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        ev.set()

    def call(self, fn):
        box, ev = {}, threading.Event()
        self.sig.emit((fn, box, ev))
        ev.wait()
        if "e" in box:
            raise box["e"]
        return box.get("r")


_INV = None


def invoker():
    """Criado na thread da interface na primeira chamada (as sessões chamam no __init__)."""
    global _INV
    if _INV is None:
        _INV = Invoker()
    return _INV


def connect_interactive(parent, conn_id, title, host, port, user, key="", hostkey="ask", jump="", secret_suffix="",
                        cache=None):
    """Roda numa thread. Tenta chave/agente; se precisar, pede a senha (e lembra no chaveiro se o usuário quiser);
    servidor novo: mostra a impressão digital e pergunta. Retorna (cliente, cliente_do_intermediário, usuário)."""
    from .dialogs import HostKeyDialog, ask_password
    inv = invoker()
    cache = cache if cache is not None else {}
    key_id = conn_id + secret_suffix
    pw = cache.get("pw")
    if pw is None:
        pw = secrets.lookup(key_id) or ""
    trusted = set()
    reason = ""
    for _ in range(8):
        try:
            c, jc = sshlib.connect(host, port, user, key, pw, hostkey, jump, trusted)
            cache["pw"] = pw
            return c, jc, user
        except sshlib.UnknownHostKey as e:
            if e.changed:
                raise OSError(f"A chave do servidor SSH {e.host} MUDOU desde a última conexão ({e.fingerprint}). "
                              f"Se a troca foi esperada, rode no terminal: ssh-keygen -R {e.host} "
                              "e conecte de novo. Se não foi, alguém pode estar se passando pelo servidor.") from e
            ok = inv.call(lambda e=e: HostKeyDialog(parent(), title, e).exec() == 1)
            if not ok:
                raise Cancelled() from e
            trusted.add(e.key.get_base64())
        except (sshlib.NeedPassword, sshlib.AuthFailed) as e:
            fake = Connection(name=title, protocol="SSH", host=host, port=port, username=user)
            if isinstance(e, sshlib.AuthFailed):
                reason = "Usuário ou senha incorretos. Tente de novo."
                secrets.clear(key_id)
            res = inv.call(lambda f=fake, r=reason: ask_password(parent(), f, r or "O servidor SSH pediu a senha."))
            if res is None:
                raise Cancelled() from e
            pw, remember = res
            user = fake.username
            if remember:
                secrets.store(key_id, title, pw)
    raise OSError("Não foi possível entrar no servidor SSH.")


def tunnel_params(conn):
    """(host, porta, usuário) do servidor do túnel."""
    _, h, p, u = parse_address(conn.tunnel, "SSH")
    return h, p or 22, u
