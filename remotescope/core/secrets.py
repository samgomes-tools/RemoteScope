"""Senhas no chaveiro do sistema (KWallet/GNOME Keyring via Secret Service, com o secret-tool).
Nada de senha em arquivo do app."""
import shutil
import subprocess

from . import paths

ATTR = ("application", "remotescope", "connection")


def available():
    return shutil.which("secret-tool", path=paths.clean_env().get("PATH")) is not None


def _run(args, inp=None, timeout=15):
    return subprocess.run(["secret-tool", *args], input=inp, capture_output=True, text=True,
                          timeout=timeout, env=paths.clean_env())


def store(cid, label, password):
    if not available():
        return False, "secret-tool não encontrado"
    try:
        r = _run(["store", "--label", f"RemoteScope: {label}", *ATTR, cid], inp=password)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    return r.returncode == 0, (r.stderr or "").strip()


def lookup(cid):
    if not available():
        return None
    try:
        r = _run(["lookup", *ATTR, cid], timeout=8)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def clear(cid):
    if not available():
        return False
    try:
        return _run(["clear", *ATTR, cid]).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
