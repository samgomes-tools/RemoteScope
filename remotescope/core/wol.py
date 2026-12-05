"""Wake-on-LAN: pacote mágico por UDP e descoberta do MAC pela tabela ARP do Linux."""
import re
import socket
import subprocess

MAC_RE = re.compile(r"^([0-9a-f]{2}[:-]){5}[0-9a-f]{2}$", re.I)


def normalize_mac(mac):
    m = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(m) != 12:
        return None
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)).upper()


def magic_packet(mac):
    m = normalize_mac(mac)
    if not m:
        raise ValueError("Endereço MAC inválido. Use o formato AA:BB:CC:DD:EE:FF.")
    return b"\xff" * 6 + bytes.fromhex(m.replace(":", "")) * 16


def send(mac, broadcast="", port=9, host=""):
    """Envia o pacote mágico para o broadcast (e, se houver, também direto para o IP conhecido)."""
    pkt = magic_packet(mac)
    targets = [broadcast or "255.255.255.255"]
    if host:
        try:
            ip = socket.gethostbyname(host)
            parts = ip.split(".")
            if len(parts) == 4:
                targets.append(".".join(parts[:3] + ["255"]))  # broadcast da sub-rede /24
                targets.append(ip)
        except OSError:
            pass
    sent = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        for t in dict.fromkeys(targets):
            for p in dict.fromkeys((int(port or 9), 7)):
                try:
                    s.sendto(pkt, (t, p))
                    sent.append(f"{t}:{p}")
                except OSError:
                    pass
    finally:
        s.close()
    if not sent:
        raise OSError("Não foi possível enviar o pacote (sem rede?).")
    return sent


def mac_from_arp(host):
    """MAC do computador na rede local, se ele respondeu recentemente (tabela ARP)."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        return None
    try:  # tocar o computador atualiza a tabela ARP
        socket.create_connection((ip, 9), timeout=0.4).close()
    except OSError:
        pass
    try:
        with open("/proc/net/arp", encoding="ascii") as f:
            for line in f.readlines()[1:]:
                cols = line.split()
                if len(cols) >= 4 and cols[0] == ip and cols[3] != "00:00:00:00:00:00":
                    return cols[3].upper()
    except OSError:
        pass
    try:
        out = subprocess.run(["ip", "neigh", "show", ip], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"lladdr\s+([0-9a-f:]{17})", out, re.I)
        if m:
            return m.group(1).upper()
    except (OSError, subprocess.SubprocessError):
        pass
    return None
