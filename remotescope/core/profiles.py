"""Perfis de conexão: modelo, armazenamento e importação de arquivos do Remmina e .rdp."""
import configparser
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field, fields

from . import paths

PROTOCOLS = ("RDP", "VNC", "SSH")
DEFAULT_PORT = {"RDP": 3389, "VNC": 5900, "SSH": 22}
PROTO_COLOR = {"RDP": "#47bfff", "VNC": "#a4d007", "SSH": "#ffcf6b"}
PROTO_DESC = {"RDP": "Área de Trabalho Remota (Windows, xrdp, GNOME/KDE)",
              "VNC": "Compartilhamento de tela VNC/RFB",
              "SSH": "Terminal seguro"}


@dataclass
class Connection:
    name: str = ""
    protocol: str = "RDP"
    host: str = ""
    port: int = 0
    username: str = ""
    domain: str = ""
    group: str = ""
    favorite: bool = False
    notes: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    # tela
    resolution: str = "auto"       # auto (tamanho da aba), WxH
    color_depth: int = 32
    scale: bool = True
    # RDP
    rdp_security: str = "auto"     # auto, nla, ext, tls, rdp
    rdp_ignore_cert: bool = False  # compatibilidade com versões antigas (= rdp_cert "ignore")
    rdp_cert: str = "tofu"         # tofu (confiar no 1º uso), deny (recusar se não confiável), ignore
    rdp_cert_fingerprint: str = "" # ex.: sha256:AB12... (fixa o certificado esperado)
    rdp_tls_min: str = ""          # "", 1.0, 1.1, 1.2, 1.3
    rdp_tls_seclevel: int = -1     # -1 = padrão do OpenSSL; 0 para servidores muito antigos
    rdp_restricted_admin: bool = False
    rdp_kerberos: bool = False     # Kerberos (Active Directory); desligado = conecta mais rápido
    rdp_server_size: str = ""      # aprendido: o servidor não muda de resolução (ex.: "1280x800")
    rdp_sound: str = "local"       # local, remote, off
    rdp_microphone: bool = False
    rdp_clipboard: bool = True
    rdp_share_folder: str = ""
    rdp_home: bool = True          # compartilhar a pasta do usuário deste computador (aparece como "Home" no Windows)
    rdp_printers: bool = True
    rdp_printer: str = ""          # "" = todas as impressoras deste PC; "@default" = só a padrão; ou o nome de uma
    rdp_printer_driver: str = ""   # driver no Windows ("" = o padrão do FreeRDP)
    rdp_gateway: str = ""
    rdp_multimon: bool = False     # tela cheia em todos os monitores (janela própria do FreeRDP)
    rdp_remoteapp: str = ""        # RemoteApp: programa do Windows (caminho ou ||apelido); vazio = área de trabalho
    rdp_remoteapp_args: str = ""   # argumentos do programa
    rdp_smartcard: bool = False    # leitor de cartão / token (certificado digital A3, e-CPF, e-CNPJ)
    rdp_removable: bool = False    # pendrives e HDs externos conectados neste computador
    rdp_usb: bool = False          # outros aparelhos USB (redirecionamento direto, precisa de permissão no Linux)
    rdp_quality: str = "auto"      # auto, lan, broadband, modem
    rdp_perf: str = "auto"         # modo da imagem: auto, smooth (fluido, rede local), light (leve, internet lenta)
    rdp_keyboard: str = "auto"     # auto (igual ao deste PC), abnt2, abnt, us, us-intl, pt
    rdp_extra: str = ""
    # VNC
    vnc_quality: str = "good"      # best, good, poor
    vnc_view_only: bool = False
    vnc_shared: bool = True
    vnc_encryption: str = "auto"   # auto (usa TLS se o servidor oferecer), require, none
    vnc_tls_min: str = ""          # "", 1.2, 1.3
    vnc_verify_cert: bool = False
    vnc_ca_file: str = ""
    # SSH
    ssh_key: str = ""
    ssh_command: str = ""
    ssh_x11: bool = False
    ssh_hostkey: str = "ask"       # ask, accept-new, yes (estrito), no (não verificar)
    ssh_key_only: bool = False
    ssh_agent_forward: bool = False
    ssh_jump: str = ""             # ProxyJump: usuario@bastiao:porta
    ssh_open: str = "terminal"     # ao conectar: terminal ou files (gerenciador de arquivos SFTP)
    # túnel SSH (RDP/VNC passando por um servidor SSH): "usuario@servidor:porta"
    tunnel: str = ""
    tunnel_key: str = ""
    # Wake-on-LAN
    wol_mac: str = ""
    wol_broadcast: str = ""        # vazio = 255.255.255.255
    wol_port: int = 9
    wol_auto: bool = False         # liga sozinho ao conectar se estiver offline
    monitor: bool = True           # verificar se está online
    # uso
    last_used: float = 0.0
    use_count: int = 0
    created: float = field(default_factory=time.time)

    @classmethod
    def from_dict(cls, d):
        names = {f.name for f in fields(cls)}
        c = cls(**{k: v for k, v in d.items() if k in names})
        if c.protocol not in PROTOCOLS:
            c.protocol = "RDP"
        try:
            c.port = int(c.port or 0)
        except (TypeError, ValueError):
            c.port = 0
        if c.rdp_ignore_cert:  # perfis antigos
            c.rdp_cert, c.rdp_ignore_cert = "ignore", False
        return c

    def to_dict(self):
        return asdict(self)

    def real_port(self):
        return self.port or DEFAULT_PORT.get(self.protocol, 0)

    def address(self):
        p = self.real_port()
        if p == DEFAULT_PORT.get(self.protocol):
            return self.host
        return f"{self.host}:{p}"

    def title(self):
        return self.name or self.address() or "Sem nome"

    def user_at(self):
        u = self.username
        if self.domain and self.protocol == "RDP":
            u = f"{self.domain}\\{u}" if u else self.domain
        return u


def parse_address(text, protocol):
    """Interpreta "usuario@host:porta", "rdp://host", "vnc://host:1" (display) etc.
    Retorna (protocolo, host, porta, usuario)."""
    t = text.strip()
    user = ""
    m = re.match(r"^(rdp|vnc|ssh|sftp)://(.*)$", t, re.I)
    if m:
        protocol, t = m.group(1).upper(), m.group(2)
        if protocol == "SFTP":  # arquivos por SSH
            protocol = "SSH"
    t = t.rstrip("/")
    if "@" in t:
        user, t = t.rsplit("@", 1)
    port = 0
    if t.startswith("["):  # IPv6 [::1]:3389
        h, _, rest = t[1:].partition("]")
        host = h
        if rest.startswith(":") and rest[1:].isdigit():
            port = int(rest[1:])
    elif t.count(":") == 1:
        host, p = t.split(":")
        if p.isdigit():
            port = int(p)
            if protocol == "VNC" and port < 100:  # host:1 = display 1 = porta 5901
                port = 5900 + port
    else:
        host = t
    return protocol, host, port, user


AUTO_SHARE = os.path.join("~", "RemoteScope", "Compartilhada")


def _drop_auto_share(conns):
    """Versão 2: a pasta que o botão Arquivos criava sozinho (~/RemoteScope/Compartilhada) deixa de ser a pasta
    compartilhada das conexões: a pasta pessoal já vai ao Windows como "Home". A pasta e os arquivos ficam no
    disco. Devolve True se mudou alguma conexão."""
    auto = os.path.realpath(os.path.expanduser(AUTO_SHARE))
    changed = False
    for c in conns:
        f = (c.rdp_share_folder or "").strip()
        if f and os.path.realpath(os.path.expanduser(f)) == auto:
            c.rdp_share_folder = ""
            changed = True
    return changed


class Store:
    """Lista de conexões salva em ~/.config/remotescope/connections.json."""

    def __init__(self, path=None):
        self.path = path or os.path.join(paths.config_dir(), "connections.json")
        self.items = []
        self.recent = []  # conexões rápidas (não salvas)
        self.discovered = []  # encontradas na rede local (só na memória; nunca vão para o arquivo)
        self.load()

    def load(self):
        self.items, self.recent = [], []
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self.items = [Connection.from_dict(d) for d in data.get("connections", [])]
            self.recent = [Connection.from_dict(d) for d in data.get("recent", [])][:20]
        except (OSError, ValueError):
            return
        if int(data.get("version", 1) or 1) < 2 and _drop_auto_share(self.items + self.recent):
            try:
                self.save()
            except OSError:
                pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 2, "connections": [c.to_dict() for c in self.items],
                       "recent": [c.to_dict() for c in self.recent]}, f, indent=2, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def get(self, cid):
        return next((c for c in self.items + self.recent + self.discovered if c.id == cid), None)

    def is_saved(self, c):
        cid = c.id
        for x in self.items:
            if x.id == cid:
                return True
        return False

    def add(self, c):
        self.recent = [r for r in self.recent if r.id != c.id]
        self.items.append(c)
        self.save()

    def update(self, c):
        for i, x in enumerate(self.items):
            if x.id == c.id:
                self.items[i] = c
                break
        self.save()

    def remove(self, c):
        self.items = [x for x in self.items if x.id != c.id]
        self.recent = [x for x in self.recent if x.id != c.id]
        self.discovered = [x for x in self.discovered if x.id != c.id]
        self.save()

    def touch(self, c):
        c.last_used = time.time()
        c.use_count += 1
        if not self.is_saved(c):
            self.discovered = [x for x in self.discovered if x.id != c.id]  # usada: vira recente
            if getattr(c, "_found", None) is not None:
                # veio da aba "Na rede": como recente passa a ser verificada (e mostra o ping na sessão)
                c._found = None
                c.monitor = True
            self.recent = [r for r in self.recent
                           if r.id != c.id and not (r.protocol == c.protocol and r.address() == c.address()
                                                    and r.username == c.username)]
            self.recent.insert(0, c)
            self.recent = self.recent[:20]
        self.save()

    def groups(self):
        return sorted({c.group for c in self.items if c.group}, key=str.lower)

    def duplicate(self, c):
        d = Connection.from_dict(c.to_dict())
        d.id = uuid.uuid4().hex[:12]
        d.name = (c.name or c.address()) + " (cópia)"
        d.last_used, d.use_count, d.created = 0.0, 0, time.time()
        self.add(d)
        return d


# ------------------------------------------------------------------ importação

def _b(v):
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def parse_remmina(path):
    """Lê um perfil .remmina (INI, seção [remmina]). Senhas do Remmina ficam cifradas no
    chaveiro dele e não são importadas."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.read(path, encoding="utf-8")
    if not cp.has_section("remmina"):
        return None
    g = dict(cp.items("remmina"))
    proto = g.get("protocol", "").upper()
    if proto not in PROTOCOLS:
        return None
    srv = g.get("server", "") or g.get("ssh_tunnel_server", "")
    if proto == "SSH" and not srv:
        srv = g.get("ssh_server", "")
    _, host, port, user = parse_address(srv, proto)
    c = Connection(name=g.get("name", "") or host, protocol=proto, host=host, port=port,
                   username=g.get("username", "") or g.get("ssh_username", "") or user,
                   domain=g.get("domain", ""), group=g.get("group", ""))
    if proto == "RDP":
        c.rdp_gateway = g.get("gateway_server", "") if _b(g.get("gateway_usage", "0")) else ""
        c.rdp_cert = "ignore" if _b(g.get("cert_ignore", "0")) else "tofu"
        sec = g.get("security", "").lower()
        c.rdp_security = sec if sec in ("nla", "ext", "tls", "rdp") else "auto"
        lvl = g.get("tls-seclevel", "").strip()
        c.rdp_tls_seclevel = int(lvl) if lvl.isdigit() and int(lvl) <= 5 else -1
        snd = g.get("sound", "off").lower()
        c.rdp_sound = "local" if snd.startswith("local") else ("remote" if snd == "remote" else "off")
        c.rdp_microphone = bool(g.get("microphone", ""))
        c.rdp_share_folder = g.get("sharefolder", "")
        c.rdp_printers = _b(g.get("shareprinter", "0"))
        c.rdp_clipboard = not _b(g.get("disableclipboard", "0"))
        try:
            depth = int(g.get("colordepth", "32") or 32)
            c.color_depth = depth if depth in (8, 15, 16, 24, 32) else 32
        except ValueError:
            pass
    if proto == "VNC":
        c.vnc_view_only = _b(g.get("viewonly", "0"))
        q = g.get("quality", "")
        c.vnc_quality = {"9": "best", "2": "good", "1": "good", "0": "poor"}.get(q, "good")
    if proto == "SSH":
        c.ssh_key = g.get("ssh_privatekey", "")
        c.ssh_command = g.get("exec", "")
    w, h = g.get("resolution_width", ""), g.get("resolution_height", "")
    if g.get("resolution_mode", "") == "3" and w.isdigit() and h.isdigit():
        c.resolution = f"{w}x{h}"
    c.scale = g.get("scale", "1") != "0"
    return c


def parse_rdp_file(path):
    """Lê um arquivo .rdp (formato do Windows: chave:tipo:valor), em UTF-8 ou UTF-16."""
    raw = open(path, "rb").read()
    for enc in ("utf-16", "utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            if "address" in text:
                break
        except UnicodeDecodeError:
            continue
    else:
        return None
    vals = {}
    for line in text.splitlines():
        parts = line.strip().split(":", 2)
        if len(parts) == 3:
            vals[parts[0].strip().lower()] = parts[2].strip()
    addr = vals.get("full address", "")
    if not addr:
        return None
    _, host, port, _ = parse_address(addr, "RDP")
    user = vals.get("username", "")
    dom = ""
    if "\\" in user:
        dom, user = user.split("\\", 1)
    c = Connection(name=os.path.splitext(os.path.basename(path))[0], protocol="RDP", host=host, port=port,
                   username=user, domain=dom or vals.get("domain", ""))
    gw = vals.get("gatewayhostname", "")
    if gw and vals.get("gatewayusagemethod", "0") not in ("0", "4"):
        c.rdp_gateway = gw
    if vals.get("audiomode") == "1":
        c.rdp_sound = "remote"
    elif vals.get("audiomode") == "2":
        c.rdp_sound = "off"
    c.rdp_clipboard = vals.get("redirectclipboard", "1") != "0"
    c.rdp_printers = vals.get("redirectprinters", "0") == "1"
    w, h = vals.get("desktopwidth", ""), vals.get("desktopheight", "")
    if vals.get("screen mode id") == "1" and w.isdigit() and h.isdigit():
        c.resolution = f"{w}x{h}"
    # o arquivo pode ter vindo de qualquer lugar: só compartilha o que ele pede, e nunca a pasta pessoal
    c.rdp_home = False
    c.rdp_smartcard = vals.get("redirectsmartcards", "0") == "1"
    drives = vals.get("drivestoredirect", "")
    c.rdp_removable = "dynamicdrives" in drives.lower() or drives.strip() == "*"
    c.rdp_multimon = vals.get("use multimon", "0") == "1"
    if vals.get("remoteapplicationmode", "0") == "1" and vals.get("remoteapplicationprogram"):
        c.rdp_remoteapp = vals["remoteapplicationprogram"]
        c.rdp_remoteapp_args = vals.get("remoteapplicationcmdline", "")
        if vals.get("remoteapplicationname"):
            c.name = vals["remoteapplicationname"]
    return c


def find_remmina_profiles():
    out = []
    for d in paths.remmina_dirs():
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".remmina"):
                out.append(os.path.join(d, fn))
    return out


def import_files(store, files):
    """Importa vários arquivos; ignora os que já existem (mesmo protocolo, endereço e usuário).
    Retorna (importados, ignorados, erros)."""
    added, skipped, errors = [], [], []
    for p in files:
        try:
            c = parse_rdp_file(p) if p.lower().endswith(".rdp") else parse_remmina(p)
        except (OSError, configparser.Error, ValueError) as e:
            errors.append(f"{os.path.basename(p)}: {e}")
            continue
        if c is None or not c.host:
            errors.append(f"{os.path.basename(p)}: protocolo não suportado ou sem servidor")
            continue
        dup = any(x.protocol == c.protocol and x.address() == c.address() and x.username == c.username
                  for x in store.items)
        if dup:
            skipped.append(c)
            continue
        if not c.group:
            c.group = "Importadas"
        store.items.append(c)
        added.append(c)
    if added:
        store.save()
    return added, skipped, errors
