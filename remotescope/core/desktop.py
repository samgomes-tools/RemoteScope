"""Integração com a área de trabalho: atalho no menu e o RemoteScope como programa padrão de arquivos .rdp
e de endereços rdp:// (duplo clique no gerenciador de arquivos ou link no navegador)."""
import os
import shlex
import shutil
import subprocess
import sys

MIME_XML = """<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-rdp">
    <comment>Conexão de área de trabalho remota</comment>
    <glob pattern="*.rdp"/>
  </mime-type>
  <mime-type type="application/x-remmina">
    <comment>Conexão do Remmina</comment>
    <glob pattern="*.remmina"/>
  </mime-type>
</mime-info>
"""
TYPES = ("application/x-rdp", "application/x-remmina", "x-scheme-handler/rdp")
DESKTOP = "remotescope.desktop"


def _data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")


def launcher():
    """Comando que abre este RemoteScope: o AppImage em uso ou o Python com o módulo."""
    appimage = os.environ.get("APPIMAGE", "")
    if appimage and os.path.isfile(appimage):
        return shlex.quote(appimage)
    if getattr(sys, "frozen", False):
        return shlex.quote(sys.executable)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return f"{shlex.quote(sys.executable)} {shlex.quote(os.path.join(root, 'run.py'))}"


def desktop_entry(cmd):
    return "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=RemoteScope", "GenericName=Acesso remoto",
        "Comment=Acesso remoto RDP, VNC e SSH em abas", f"Exec={cmd} %U", "Icon=remotescope", "Terminal=false",
        "Categories=Network;RemoteAccess;", "Keywords=rdp;vnc;ssh;remoto;remmina;krdc;",
        "MimeType=" + ";".join(TYPES) + ";", "StartupWMClass=remotescope", ""])


def _run(argv):
    if shutil.which(argv[0]):
        try:
            subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            pass


def is_default():
    """O RemoteScope já é o programa padrão dos arquivos .rdp?"""
    if not shutil.which("xdg-mime"):
        return False
    try:
        out = subprocess.run(["xdg-mime", "query", "default", "application/x-rdp"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    return out == DESKTOP


def associate(icon_png=None):
    """Instala o atalho (menu de aplicativos) e torna o RemoteScope o padrão para .rdp, .remmina e rdp://.
    icon_png: bytes PNG do ícone. Devolve o caminho do atalho."""
    data = _data_home()
    apps = os.path.join(data, "applications")
    mime = os.path.join(data, "mime", "packages")
    icons = os.path.join(data, "icons", "hicolor", "256x256", "apps")
    for d in (apps, mime, icons):
        os.makedirs(d, exist_ok=True)
    path = os.path.join(apps, DESKTOP)
    with open(path, "w", encoding="utf-8") as f:
        f.write(desktop_entry(launcher()))
    with open(os.path.join(mime, "remotescope.xml"), "w", encoding="utf-8") as f:
        f.write(MIME_XML)
    if icon_png:
        with open(os.path.join(icons, "remotescope.png"), "wb") as f:
            f.write(icon_png)
    _run(["update-mime-database", os.path.join(data, "mime")])
    _run(["update-desktop-database", apps])
    for t in TYPES:
        _run(["xdg-mime", "default", DESKTOP, t])
    _run(["kbuildsycoca6"])  # KDE: atualiza o cache de programas na hora
    return path
