"""SSH embutido (paramiko): túnel para RDP/VNC e SFTP.

Usa o ~/.ssh/known_hosts do usuário, as chaves padrão (~/.ssh/id_*), o ssh-agent e, se preciso, senha.
A política de chave do servidor segue a da conexão (perguntar, aceitar novas, estrita, não verificar).
"""
import base64
import hashlib
import os
import select
import socket
import stat
import threading
import zlib

import paramiko

from .profiles import parse_address


class NeedPassword(Exception):
    """A autenticação por chave/agente falhou e não há senha."""


class AuthFailed(Exception):
    pass


class UnknownHostKey(Exception):
    def __init__(self, host, port, key, changed=False):
        self.host, self.port, self.key, self.changed = host, port, key, changed
        fp = hashlib.sha256(key.asbytes()).digest()
        self.fingerprint = "SHA256:" + base64.b64encode(fp).decode().rstrip("=")
        super().__init__(("A chave do servidor MUDOU: " if changed else "Servidor SSH desconhecido: ")
                         + f"{host}:{port} ({key.get_name()} {self.fingerprint})")


def known_hosts_path():
    return os.path.expanduser("~/.ssh/known_hosts")


def _host_entry(host, port):
    return host if port == 22 else f"[{host}]:{port}"


def add_known_host(host, port, key):
    """Acrescenta a chave no known_hosts (sem reescrever o arquivo)."""
    path = known_hosts_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "a", encoding="ascii") as f:
        f.write(f"{_host_entry(host, port)} {key.get_name()} {key.get_base64()}\n")


class _Policy(paramiko.MissingHostKeyPolicy):
    def __init__(self, mode, port, trusted=None):
        self.mode, self.port, self.trusted = mode, port, trusted or set()

    def missing_host_key(self, client, hostname, key):
        h = hostname
        if self.mode == "no":
            return
        if key.get_base64() in self.trusted:
            add_known_host(_strip(h), self.port, key)
            return
        if self.mode == "accept-new":
            add_known_host(_strip(h), self.port, key)
            return
        raise UnknownHostKey(_strip(h), self.port, key)


def _strip(h):
    if h.startswith("["):
        return h[1:].split("]")[0]
    return h


def _client(host, port, user, key_file, password, hostkey_mode, trusted, sock=None, timeout=12):
    c = paramiko.SSHClient()
    if hostkey_mode != "no":
        try:
            c.load_host_keys(known_hosts_path())
        except (OSError, paramiko.SSHException):
            pass
    c.set_missing_host_key_policy(_Policy(hostkey_mode, port, trusted))
    kw = dict(hostname=host, port=port, username=user or os.environ.get("USER") or None, timeout=timeout,
              banner_timeout=timeout, auth_timeout=timeout, sock=sock, allow_agent=True, look_for_keys=True)
    if isinstance(key_file, list):
        kw["key_filename"] = key_file  # IdentityFile do ~/.ssh/config (já conferidos)
    elif key_file:
        kf = os.path.expanduser(key_file)
        if not os.path.isfile(kf):
            raise OSError(f"Chave privada não encontrada: {kf}. Confira o caminho em Editar.")
        kw["key_filename"] = kf
    if password:
        kw["password"] = password
    try:
        c.connect(**kw)
    except paramiko.BadHostKeyException as e:
        c.close()
        raise UnknownHostKey(host, port, e.key, changed=True) from e
    except paramiko.AuthenticationException as e:
        c.close()
        if not password:
            raise NeedPassword(str(e)) from e
        raise AuthFailed("Usuário ou senha do SSH incorretos.") from e
    except UnknownHostKey:
        c.close()
        raise
    except (socket.gaierror,) as e:
        c.close()
        raise OSError(f"O endereço {host} não foi encontrado (DNS).") from e
    except paramiko.SSHException as e:
        c.close()
        if not password and "authentication methods" in str(e).lower():
            # sem chave, sem agente e sem senha guardada o paramiko nem tenta: falta só pedir a senha
            raise NeedPassword(str(e)) from e
        raise OSError(f"Sem conexão SSH com {host}:{port} ({e}).") from e
    except OSError as e:
        c.close()
        raise OSError(f"Sem conexão SSH com {host}:{port} ({e}).") from e
    return c


def ssh_config(host, port=22, user="", key_file="", jump=""):
    """Aplica o ~/.ssh/config (o mesmo que o terminal SSH usa): apelido do servidor (HostName), Port, User,
    IdentityFile e ProxyJump. O que foi preenchido na conexão vale mais. Devolve (host, porta, usuário, chave, salto)."""
    path = os.path.expanduser("~/.ssh/config")
    if not os.path.isfile(path):
        return host, port, user, key_file, jump
    try:
        o = paramiko.SSHConfig.from_path(path).lookup(host)
    except Exception:  # noqa: BLE001 — arquivo com sintaxe que o paramiko não entende: segue sem ele
        return host, port, user, key_file, jump
    if (not port or port == 22) and str(o.get("port", "")).isdigit():
        port = int(o["port"])
    user = user or o.get("user", "")
    if not key_file:
        keys = [k for k in (os.path.expanduser(k) for k in o.get("identityfile", [])) if os.path.isfile(k)]
        key_file = keys or ""
    pj = o.get("proxyjump", "")
    if not jump and pj and pj.lower() != "none":
        jump = pj.split(",")[0].strip()
    return o.get("hostname", host) or host, port, user, key_file, jump


def connect(host, port, user, key_file="", password="", hostkey_mode="ask", jump="", trusted=None):
    """Abre um SSHClient (passando pelo servidor intermediário, se houver). Retorna (cliente, jump_cliente)."""
    jc = None
    sock = None
    host, port, user, key_file, jump = ssh_config(host, port, user, key_file, jump)
    if jump:
        _, jh, jp, ju = parse_address(jump, "SSH")
        jh, jp, ju, jk, _ = ssh_config(jh, jp or 22, ju, "", "")
        jc = _client(jh, jp or 22, ju or user, key_file or jk, password, hostkey_mode, trusted)
        sock = jc.get_transport().open_channel("direct-tcpip", (host, port), ("127.0.0.1", 0))
    try:
        c = _client(host, port, user, key_file, password, hostkey_mode, trusted, sock=sock)
    except Exception:
        if jc:
            jc.close()
        raise
    c.get_transport().set_keepalive(30)
    return c, jc


# ====================================================================== túnel

def stable_port(cid):
    """Porta local fixa por conexão (o FreeRDP lembra o certificado por host:porta)."""
    return 40000 + zlib.crc32(cid.encode()) % 10000


class Tunnel:
    """Encaminha 127.0.0.1:porta_local -> destino, através da conexão SSH."""

    def __init__(self, client, dest_host, dest_port, local_port=0, jump_client=None):
        self.client, self.jump = client, jump_client
        self.dest = (dest_host, dest_port)
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.srv.bind(("127.0.0.1", local_port))
        except OSError:
            self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self._stop = False
        self.bytes = 0
        threading.Thread(target=self._accept, name="tunnel", daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                s, addr = self.srv.accept()
            except OSError:
                break
            try:
                ch = self.client.get_transport().open_channel("direct-tcpip", self.dest, addr)
            except (paramiko.SSHException, OSError, AttributeError):
                s.close()
                continue
            threading.Thread(target=self._pump, args=(s, ch), daemon=True).start()

    def _pump(self, s, ch):
        try:
            while not self._stop:
                r, _, _ = select.select([s, ch], [], [], 1.0)
                if s in r:
                    d = s.recv(65536)
                    if not d:
                        break
                    ch.sendall(d)
                    self.bytes += len(d)
                if ch in r:
                    d = ch.recv(65536)
                    if not d:
                        break
                    s.sendall(d)
                    self.bytes += len(d)
        except OSError:
            pass
        finally:
            for x in (ch, s):
                try:
                    x.close()
                except OSError:
                    pass

    def alive(self):
        t = self.client.get_transport()
        return bool(t and t.is_active()) and not self._stop

    def close(self):
        self._stop = True
        try:
            self.srv.close()
        except OSError:
            pass
        for c in (self.client, self.jump):
            if c:
                try:
                    c.close()
                except Exception:  # noqa: BLE001
                    pass


# ====================================================================== SFTP

class Entry:
    __slots__ = ("name", "size", "mtime", "is_dir", "is_link", "mode")

    def __init__(self, name, size, mtime, is_dir, is_link=False, mode=0):
        self.name, self.size, self.mtime, self.is_dir, self.is_link, self.mode = \
            name, size, mtime, is_dir, is_link, mode


def listdir(sftp, path):
    out = []
    for a in sftp.listdir_attr(path):
        isdir = stat.S_ISDIR(a.st_mode or 0)
        islink = stat.S_ISLNK(a.st_mode or 0)
        if islink:
            try:
                isdir = stat.S_ISDIR(sftp.stat(path.rstrip("/") + "/" + a.filename).st_mode)
            except OSError:
                pass
        out.append(Entry(a.filename, a.st_size or 0, a.st_mtime or 0, isdir, islink, a.st_mode or 0))
    out.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return out


def walk_remote(sftp, path):
    """Arquivos (caminho_remoto, relativo, tamanho) dentro de uma pasta remota."""
    stack = [(path, "")]
    while stack:
        p, rel = stack.pop()
        for e in listdir(sftp, p):
            rp = p.rstrip("/") + "/" + e.name
            rr = (rel + "/" if rel else "") + e.name
            if e.is_dir and not e.is_link:
                yield rp, rr, -1
                stack.append((rp, rr))
            elif not e.is_dir:
                yield rp, rr, e.size


def mkdirs(sftp, path):
    parts = path.strip("/").split("/")
    cur = "/" if path.startswith("/") else ""
    for p in parts:
        cur = cur.rstrip("/") + "/" + p if cur else p
        try:
            sftp.stat(cur)
        except OSError:
            sftp.mkdir(cur)


def rmtree(sftp, path):
    for e in listdir(sftp, path):
        rp = path.rstrip("/") + "/" + e.name
        if e.is_dir and not e.is_link:
            rmtree(sftp, rp)
        else:
            sftp.remove(rp)
    sftp.rmdir(path)
