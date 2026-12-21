"""Pastas do usuário (XDG) e ambiente limpo para programas do sistema."""
import os

APP = "remotescope"


def _xdg(var, default):
    return os.environ.get(var) or os.path.expanduser(default)


def config_dir():
    d = os.path.join(_xdg("XDG_CONFIG_HOME", "~/.config"), APP)
    os.makedirs(d, exist_ok=True)
    return d


def data_dir():
    d = os.path.join(_xdg("XDG_DATA_HOME", "~/.local/share"), APP)
    os.makedirs(d, exist_ok=True)
    return d


def screenshots_dir():
    for name in ("Imagens", "Pictures"):
        cand = os.path.expanduser(f"~/{name}")
        if os.path.isdir(cand):
            return os.path.join(cand, "RemoteScope")
    return os.path.join(os.path.expanduser("~/Imagens"), "RemoteScope")


def remmina_dirs():
    """Onde o Remmina guarda os perfis (.remmina), para importar."""
    out = []
    for d in (os.path.join(_xdg("XDG_DATA_HOME", "~/.local/share"), "remmina"),
              os.path.expanduser("~/.remmina"),
              os.path.expanduser("~/.var/app/org.remmina.Remmina/data/remmina")):
        if os.path.isdir(d):
            out.append(d)
    return out


def clean_env(env=None):
    """Ambiente sem as variáveis do empacotamento: FreeRDP, ssh, xterm e pkexec
    precisam usar só as bibliotecas do sistema."""
    env = dict(os.environ if env is None else env)
    orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig:
        env["LD_LIBRARY_PATH"] = orig
    else:
        env.pop("LD_LIBRARY_PATH", None)
    for k in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "PYTHONHOME",
              "PYTHONPATH", "QT_QPA_PLATFORM"):
        env.pop(k, None)
    return env


_SETPRIV = None


def die_with_parent(argv):
    """O motor (FreeRDP, xterm) recebe SIGTERM se o RemoteScope morrer de repente (travou, foi morto):
    não fica rodando sozinho, sem janela, segurando o desligamento do computador. Usa o setpriv do util-linux
    (troca de programa com exec: o PID continua o do motor). Sem ele, o comando fica como está."""
    global _SETPRIV
    if _SETPRIV is None:
        import shutil
        import subprocess
        _SETPRIV = ""
        sp = shutil.which("setpriv")
        if sp:
            try:
                out = subprocess.run([sp, "--help"], capture_output=True, text=True, timeout=3, env=clean_env())
                if "--pdeathsig" in out.stdout + out.stderr:
                    _SETPRIV = sp
            except (OSError, subprocess.SubprocessError):
                pass
    return [_SETPRIV, "--pdeathsig", "TERM", "--"] + list(argv) if _SETPRIV else list(argv)
