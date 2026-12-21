"""Descoberta de computadores na rede local: procura quem atende SSH, RDP ou VNC nas redes deste computador.

Só testa as redes locais (no máximo um /24 por placa de rede, sem as redes virtuais do Docker/VMs) com uma
tentativa de conexão TCP rápida em cada porta; nada é enviado além disso (no SSH, lê a saudação do servidor).
"""
import ipaddress
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

PORTS = {22: "SSH", 3389: "RDP", 5900: "VNC", 5901: "VNC"}
DEFAULT_PORT = {"SSH": 22, "RDP": 3389, "VNC": 5900}
# placas virtuais (contêineres, VMs, VPN): não são "a rede local" e podem ser enormes
_VIRTUAL = re.compile(r"^(lo|docker|br-|virbr|veth|lxc|lxd|podman|cni|flannel|tun|tap|wg|tailscale|zt|vmnet|vbox)")


@dataclass
class Found:
    host: str
    port: int
    protocol: str
    ms: float
    name: str = ""
    banner: str = ""

    def key(self):
        return f"{self.host}:{self.port}"

    def software(self):
        """Programa do servidor pela saudação do SSH: "SSH-2.0-OpenSSH_9.6p1 Ubuntu-3" -> "OpenSSH 9.6p1 Ubuntu-3"."""
        b = re.sub(r"^SSH-[\d.]+-", "", self.banner or "")
        return b.replace("_", " ", 1)


def local_networks():
    """[(placa, ip, rede)] das redes IPv4 locais; redes maiores que /24 ficam no /24 deste computador."""
    out = []
    try:
        txt = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        txt = ""
    for line in txt.splitlines():
        m = re.match(r"^\d+:\s+(\S+)\s+inet\s+([\d.]+)/(\d+)", line)
        if not m:
            continue
        iface, ip, prefix = m.group(1).split("@")[0], m.group(2), int(m.group(3))
        if _VIRTUAL.match(iface) or ip.startswith(("127.", "169.254.")):
            continue
        net = ipaddress.ip_interface(f"{ip}/{max(prefix, 24)}").network
        if net.prefixlen <= 30:
            out.append((iface, ip, net))
    if not out:  # sem o comando ip: descobre o IP de saída (UDP não envia nada)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))
                ip = s.getsockname()[0]
            if not ip.startswith("127."):
                out.append(("", ip, ipaddress.ip_interface(f"{ip}/24").network))
        except OSError:
            pass
    seen, uniq = set(), []
    for x in out:
        if x[2] not in seen:
            seen.add(x[2])
            uniq.append(x)
    return uniq


def probe(host, port, timeout=0.4):
    """Tempo de resposta em ms se a porta aceita conexão (no SSH, também a saudação), senão None."""
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            ms = (time.monotonic() - t0) * 1000
            banner = ""
            if PORTS.get(port) == "SSH":
                s.settimeout(1.0)
                try:
                    banner = s.recv(255).decode("latin-1", "replace").strip()
                except OSError:
                    banner = ""
                if banner and not banner.startswith("SSH-"):
                    return None  # outra coisa na porta 22
            return ms, banner
    except OSError:
        return None


def _name(ip):
    """Nome do computador pelo DNS reverso (ou mDNS/.local, se o sistema resolver), sem o domínio.
    (O tempo-limite fica com quem chama: mudar o socket.setdefaulttimeout valeria para o app inteiro.)"""
    try:
        n = socket.gethostbyaddr(ip)[0]
    except (OSError, UnicodeError):
        return ""
    if not n or n == ip or re.fullmatch(r"[\d.]+", n):
        return ""
    return n.split(".")[0] if n.endswith((".local", ".lan", ".home", ".localdomain")) else n


def scan(networks=None, ports=PORTS, timeout=0.4, workers=128, cancelled=lambda: False):
    """Procura em todas as redes locais. Devolve [Found] ordenados por endereço."""
    nets = networks if networks is not None else local_networks()
    mine = {ip for _, ip, _ in nets}
    targets = [(str(h), p) for _, _, n in nets for h in n.hosts() if str(h) not in mine for p in ports]
    found = []

    def one(t):
        if cancelled():
            return None
        r = probe(t[0], t[1], timeout)
        return Found(t[0], t[1], ports[t[1]], round(r[0], 1), banner=r[1]) if r else None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(one, targets):
            if r is not None:
                found.append(r)
    # um VNC na 5900 e outro na 5901 do mesmo computador são telas diferentes: ficam os dois
    hosts = sorted({f.host for f in found})
    if hosts and not cancelled():
        # o DNS reverso pode demorar muito sem resposta: espera no máximo 3 s e segue sem os nomes que faltarem
        ex = ThreadPoolExecutor(max_workers=min(32, len(hosts)))
        futs = {h: ex.submit(_name, h) for h in hosts}
        wait(futs.values(), timeout=3)
        ex.shutdown(wait=False, cancel_futures=True)
        names = {h: f.result() for h, f in futs.items() if f.done() and not f.cancelled()}
        for f in found:
            f.name = names.get(f.host, "")
    found.sort(key=lambda f: (tuple(int(x) for x in f.host.split(".")), f.port))
    return found
