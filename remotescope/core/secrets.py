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


# cada conexão pode ter até três senhas: a da conexão, a do SSH (arquivos/terminal) e a do túnel SSH
SUFFIXES = ("", ":ssh", ":tunnel")
KINDS = {"": "conexão", ":ssh": "SSH", ":tunnel": "túnel SSH"}


def split_id(key):
    """'abc:ssh' -> ('abc', ':ssh')."""
    for suf in SUFFIXES[1:]:
        if key.endswith(suf):
            return key[:-len(suf)], suf
    return key, ""


def clear_all(cid):
    """Apaga todas as senhas guardadas de uma conexão (conexão, SSH e túnel)."""
    if not available():
        return False
    ok = False
    for suf in SUFFIXES:
        ok = clear(cid + suf) or ok
    return ok


def saved_ids():
    """{id da conexão: {sufixos guardados}} de tudo que o RemoteScope guardou no chaveiro, ou None se não der para
    consultar (sem secret-tool ou chaveiro trancado/indisponível)."""
    if not available():
        return None
    try:
        r = _run(["search", "--all", ATTR[0], ATTR[1]], timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_search((r.stdout or "") + "\n" + (r.stderr or ""))


def parse_search(text):
    out = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep and k.strip() == f"attribute.{ATTR[2]}":
            cid, suf = split_id(v.strip())
            if cid:
                out.setdefault(cid, set()).add(suf)
    return out
