"""Detecção da distro, da sessão gráfica e dos motores externos (FreeRDP, OpenSSH, xterm, secret-tool)."""
import os
import re
import shutil
import subprocess

from . import paths

ROOT = os.environ.get("REMOTESCOPE_ROOT", "/")  # usado nos testes


def _root(p):
    return os.path.join(ROOT, p.lstrip("/"))


def os_release():
    data = {}
    for p in ("/etc/os-release", "/usr/lib/os-release"):
        try:
            with open(_root(p), encoding="utf-8") as f:
                for line in f:
                    k, sep, v = line.strip().partition("=")
                    if sep:
                        data[k] = v.strip().strip('"').strip("'")
            break
        except OSError:
            continue
    return data


def distro():
    """Nome, família (arch/debian/fedora/suse/outra) e gerenciador de pacotes."""
    rel = os_release()
    ids = " ".join([rel.get("ID", ""), rel.get("ID_LIKE", "")]).lower().split()
    fam = "outra"
    for key, names in (("arch", ("arch", "manjaro", "endeavouros", "cachyos", "garuda", "artix")),
                       ("debian", ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "kali", "neon")),
                       ("fedora", ("fedora", "rhel", "centos", "nobara", "ultramarine", "rocky", "almalinux")),
                       ("suse", ("suse", "opensuse", "opensuse-tumbleweed", "opensuse-leap")),
                       ("void", ("void",)), ("alpine", ("alpine", "postmarketos")), ("solus", ("solus",)),
                       ("gentoo", ("gentoo", "funtoo", "calculate"))):
        if any(i in names or i.startswith(key) for i in ids):
            fam = key
            break
    pm = {"arch": "pacman", "debian": "apt", "fedora": "dnf", "suse": "zypper", "void": "xbps",
          "alpine": "apk", "solus": "eopkg", "gentoo": "emerge"}.get(fam)
    return {"name": rel.get("PRETTY_NAME") or rel.get("NAME") or "Linux", "family": fam,
            "pm": pm, "id": rel.get("ID", "")}


def which(name):
    return shutil.which(name, path=paths.clean_env().get("PATH"))


def _out(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=paths.clean_env())
        return r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError):
        return None


# ------------------------------------------------------------------ sessão gráfica

def session(environ=None):
    """Tipo de sessão e se dá para embutir janelas X11 nas abas."""
    e = os.environ if environ is None else environ
    wl = bool(e.get("WAYLAND_DISPLAY")) or e.get("XDG_SESSION_TYPE") == "wayland"
    x = bool(e.get("DISPLAY"))
    kind = "Wayland" if wl else ("X11" if x else "sem sessão gráfica")
    desk = e.get("XDG_CURRENT_DESKTOP", "") or e.get("DESKTOP_SESSION", "")
    return {"kind": kind, "wayland": wl, "x11": x, "xwayland": wl and x, "desktop": desk,
            "can_embed": x}


# ------------------------------------------------------------------ FreeRDP

FREERDP_BINS = ("xfreerdp3", "xfreerdp", "sdl-freerdp3", "sdl-freerdp", "wlfreerdp3", "wlfreerdp")
# além do PATH: instalações manuais/compiladas e o FreeRDP do Flatpak exportado
FREERDP_DIRS = ("/usr/local/bin", "/usr/bin", "/opt/freerdp/bin", "/opt/freerdp3/bin",
                os.path.expanduser("~/.local/bin"), "/var/lib/flatpak/exports/bin",
                os.path.expanduser("~/.local/share/flatpak/exports/bin"))


def _help_options(path):
    """Nomes das opções que este FreeRDP aceita (lidos do /help), guardados em cache por binário.
    Assim os comandos se adaptam a qualquer versão (2.x antigos, 2.11, 3.x) sem adivinhar."""
    import json
    try:
        st = os.stat(path)
    except OSError:
        return set()
    key = f"{path}|{st.st_mtime_ns}|{st.st_size}"
    cache = os.path.join(paths.config_dir(), "freerdp-options.json")
    try:
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("key") == key:
            return set(data["opts"])
    except (OSError, ValueError, KeyError):
        data = {}
    txt = _out([path, "/help"], timeout=6) or ""
    opts = set(re.findall(r"^\s{2,}[/+-]([a-zA-Z0-9][\w-]*)", txt, re.M))
    if len(opts) > 20:  # só guarda se a ajuda veio de verdade
        try:
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({"key": key, "opts": sorted(opts)}, f)
        except OSError:
            pass
    return opts


def _has_h264(path):
    """O FreeRDP foi compilado com H.264 (FFmpeg ou OpenH264)? Lido do /buildconfig, em cache por binário."""
    import json
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = f"{path}|{st.st_mtime_ns}|{st.st_size}"
    cache = os.path.join(paths.config_dir(), "freerdp-build.json")
    try:
        with open(cache, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("key") == key:
            return bool(data["h264"])
    except (OSError, ValueError, KeyError):
        pass
    txt = _out([path, "/buildconfig"], timeout=6) or ""
    if "WITH_" not in txt:
        return False  # FreeRDP antigo sem /buildconfig: não arrisca
    h264 = bool(re.search(r"WITH_(FFMPEG|OPENH264|MEDIACODEC|MEDIA_FOUNDATION)=ON", txt))
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            json.dump({"key": key, "h264": h264}, f)
    except OSError:
        pass
    return h264


def freerdp(prefer_x11=True):
    """Procura todos os clientes FreeRDP instalados e escolhe o mais novo.
    Entre versões iguais, prefere o xfreerdp (o único que aceita /parent-window para abrir dentro das abas)."""
    found, seen = [], set()
    search = os.pathsep.join([paths.clean_env().get("PATH", ""), *FREERDP_DIRS])
    for b in FREERDP_BINS:
        p = shutil.which(b, path=search)
        if not p:
            continue
        real = os.path.realpath(p)
        if real in seen:
            continue
        seen.add(real)
        txt = _out([p, "--version"]) or ""
        m = re.search(r"FreeRDP version (\d+)\.(\d+)\.(\d+)", txt)
        if m:
            ver = tuple(int(x) for x in m.groups())
        else:
            # o xfreerdp 2 só mostra a versão com uma tela aberta; a biblioteca usada diz a versão principal
            lib = re.search(r"libfreerdp(\d)\.so", _out(["ldd", p], timeout=4) or "")
            ver = (int(lib.group(1)), 0, 0) if lib else ((3, 0, 0) if b.endswith("3") else (2, 0, 0))
        found.append({"bin": b, "path": p, "version": ".".join(map(str, ver)) if m else f"{ver[0]}.x",
                      "ver": ver, "major": ver[0], "x11": b.startswith("xfreerdp")})
    if not found:
        return None
    # mais novo primeiro (versão principal), depois X11, depois a versão completa
    found.sort(key=lambda f: (-f["major"], (not f["x11"]) if prefer_x11 else f["x11"],
                              tuple(-x for x in f["ver"])))
    best = dict(found[0])
    best["opts"] = _help_options(best["path"])
    best["h264"] = _has_h264(best["path"])
    best["all"] = found
    return best


def ssh():
    p = which("ssh")
    if not p:
        return None
    txt = _out([p, "-V"]) or ""
    m = re.search(r"OpenSSH_([\w.]+)", txt)
    return {"path": p, "version": m.group(1) if m else "?"}


TERMINALS = (
    ("konsole", ["konsole", "-e"]),
    ("gnome-terminal", ["gnome-terminal", "--"]),
    ("kgx", ["kgx", "-e"]),
    ("xfce4-terminal", ["xfce4-terminal", "-x"]),
    ("alacritty", ["alacritty", "-e"]),
    ("kitty", ["kitty"]),
    ("foot", ["foot"]),
    ("tilix", ["tilix", "-e"]),
    ("xterm", ["xterm", "-e"]),
)


def terminal(pref="auto"):
    """Terminal externo para o SSH quando não dá para embutir."""
    for name, argv in TERMINALS:
        if pref not in ("auto", name):
            continue
        p = which(argv[0])
        if p:
            return name, [p] + argv[1:]
    if pref != "auto":
        return terminal("auto")
    return None, None


# ------------------------------------------------------------------ componentes e instalação

# chave, nome, para que serve, nível (req/opt), pacotes por família
COMPONENTS = [
    ("freerdp", "FreeRDP", "motor das conexões RDP", "req",
     {"arch": "freerdp", "debian": "freerdp3-x11", "fedora": "freerdp", "suse": "freerdp", "void": "freerdp",
      "alpine": "freerdp", "solus": "freerdp", "gentoo": "net-misc/freerdp"}),
    ("ssh", "OpenSSH", "motor das conexões SSH", "req",
     {"arch": "openssh", "debian": "openssh-client", "fedora": "openssh-clients", "suse": "openssh-clients",
      "void": "openssh", "alpine": "openssh-client", "solus": "openssh", "gentoo": "net-misc/openssh"}),
    ("xterm", "xterm", "terminal SSH dentro das abas", "opt",
     {"arch": "xterm", "debian": "xterm", "fedora": "xterm", "suse": "xterm", "void": "xterm", "alpine": "xterm",
      "solus": "xterm", "gentoo": "x11-terms/xterm"}),
    ("secret", "secret-tool", "guardar senhas no chaveiro do sistema", "opt",
     {"arch": "libsecret", "debian": "libsecret-tools", "fedora": "libsecret", "suse": "libsecret-tools",
      "void": "libsecret", "alpine": "libsecret", "solus": "libsecret", "gentoo": "app-crypt/libsecret"}),
    ("pkexec", "pkexec", "pedir a senha para instalar dependências", "opt",
     {"arch": "polkit", "debian": "pkexec", "fedora": "polkit", "suse": "polkit", "void": "polkit",
      "alpine": "polkit", "solus": "polkit", "gentoo": "sys-auth/polkit"}),
]


def install_command(family, packages):
    """Comando (como lista) para instalar os pacotes pelo gerenciador da distro, via pkexec."""
    if not packages:
        return None
    pk = " ".join(packages)
    if family == "arch":
        cmd = f"pacman -S --needed --noconfirm {pk}"
    elif family == "debian":
        alt = pk.replace("freerdp3-x11", "freerdp2-x11")
        cmd = (f"apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y {pk}"
               + (f" || DEBIAN_FRONTEND=noninteractive apt-get install -y {alt}" if alt != pk else ""))
    elif family == "fedora":
        cmd = f"dnf install -y {pk}"
    elif family == "suse":
        cmd = f"zypper --non-interactive install {pk}"
    elif family == "void":
        cmd = f"xbps-install -Sy {pk}"
    elif family == "alpine":
        cmd = f"apk add {pk}"
    elif family == "solus":
        cmd = f"eopkg it -y {pk}"
    elif family == "gentoo":
        cmd = f"emerge --noreplace {pk}"
    else:
        return None
    return ["pkexec", "sh", "-c", cmd]


def manual_command(family, packages):
    c = install_command(family, packages)
    if not c:
        return None
    return "sudo sh -c '" + c[3].replace("'", "'\\''") + "'"


class Env:
    """Fotografia do ambiente: o que está instalado e o que falta."""

    def __init__(self):
        self.refresh()

    def refresh(self):
        self.distro = distro()
        self.session = session()
        self.freerdp = freerdp()
        self.ssh = ssh()
        self.xterm = which("xterm")
        self.secret = which("secret-tool")
        self.pkexec = which("pkexec")
        self.term_name, self.term_argv = terminal()
        return self

    def present(self, key):
        return {"freerdp": self.freerdp, "ssh": self.ssh, "xterm": self.xterm,
                "secret": self.secret, "pkexec": self.pkexec}.get(key)

    def missing(self, level=None):
        return [c for c in COMPONENTS if not self.present(c[0]) and (level is None or c[3] == level)]

    def packages_for(self, comps):
        fam = self.distro["family"]
        return [c[4][fam] for c in comps if fam in c[4]]

    def problems(self):
        """Nomes curtos do que impede algum protocolo de funcionar."""
        out = [c[1] for c in self.missing("req")]
        if not self.session["x11"]:
            out.append("sessão X11/XWayland")
        return out


# ------------------------------------------------------------------ teclado

_KB = None


def local_printers():
    """Impressoras do CUPS deste computador: (lista de nomes, impressora padrão)."""
    names, default = [], ""
    out = _out(["lpstat", "-e"], timeout=4) or ""
    names = [ln.strip() for ln in out.splitlines() if ln.strip()]
    if not names:  # lpstat antigo sem -e
        out = _out(["lpstat", "-a"], timeout=4) or ""
        names = [ln.split()[0] for ln in out.splitlines() if ln.strip()]
    d = _out(["lpstat", "-d"], timeout=4) or ""
    m = re.search(r":\s*(\S+)\s*$", d.strip())
    if m and m.group(1) in names:
        default = m.group(1)
    return names, default


def audio_available():
    """Há servidor de som (PipeWire/PulseAudio) ou placa ALSA? Sem isso o FreeRDP falha ao carregar o som e
    a conexão teria de ser refeita sem áudio; sabendo antes, conecta de primeira."""
    if os.environ.get("PULSE_SERVER"):
        return True
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for name in ("pulse/native", "pipewire-0"):
        if os.path.exists(os.path.join(rt, name)):
            return True
    return os.path.isdir("/dev/snd") and any(n.startswith("pcm") for n in os.listdir("/dev/snd"))


def system_keyboard():
    """Layout do teclado deste computador ("br", "us", "us-intl", "pt"…), para anunciar ao RDP.
    Ordem: KDE (kxkbrc), X11 (setxkbmap), systemd (localectl), idioma do sistema."""
    global _KB
    if _KB is not None:
        return _KB
    layout, variant = "", ""
    try:
        with open(os.path.expanduser("~/.config/kxkbrc"), encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "LayoutList" and v:
                    layout = v.split(",")[0].strip()
                elif k == "VariantList" and v:
                    variant = v.split(",")[0].strip()
    except OSError:
        pass
    if not layout and which("setxkbmap"):
        out = _out(["setxkbmap", "-query"], timeout=3) or ""
        m = re.search(r"^layout:\s*(\S+)", out, re.M)
        v = re.search(r"^variant:\s*(\S+)", out, re.M)
        if m:
            layout = m.group(1).split(",")[0]
            variant = v.group(1).split(",")[0] if v else ""
    if not layout and which("localectl"):
        out = _out(["localectl", "status"], timeout=3) or ""
        m = re.search(r"X11 Layout:\s*(\S+)", out)
        v = re.search(r"X11 Variant:\s*(\S+)", out)
        if m:
            layout = m.group(1).split(",")[0]
            variant = v.group(1).split(",")[0] if v else ""
    if not layout:
        lang = os.environ.get("LANG", "")
        layout = "br" if lang.startswith("pt_BR") else ("pt" if lang.startswith("pt") else "")
    if layout == "us" and variant in ("intl", "alt-intl"):
        layout = "us-intl"
    _KB = layout
    return _KB
