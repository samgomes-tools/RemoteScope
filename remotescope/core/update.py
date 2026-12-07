"""Verificação de atualizações pelas versões (releases) publicadas no GitHub."""
import json
import re
import urllib.error
import urllib.request

REPO = "samgomes-tools/RemoteScope"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
CHECK_EVERY = 24 * 3600  # verificação automática no máximo uma vez por dia


def parse_version(text):
    """"v2.6.1", "RemoteScope-2.6.1" ou "2.6" -> (2, 6, 1). None se não houver número de versão."""
    m = re.search(r"(\d+(?:\.\d+)*)", text or "")
    if not m:
        return None
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(remote, local):
    r, l = parse_version(remote), parse_version(local)
    return bool(r and l and r > l)


def _pick_asset(assets):
    """Link do AppImage da versão (o primeiro arquivo .AppImage, sem diferenciar maiúsculas)."""
    for a in assets or []:
        if str(a.get("name", "")).lower().endswith(".appimage"):
            return a.get("browser_download_url", "")
    return ""


def latest(timeout=8):
    """Última versão publicada: {"version", "tag", "name", "url", "download", "notes"}.
    Retorna None se o repositório ainda não tem versão publicada. Erros de rede sobem como OSError."""
    from ..app import VERSION
    req = urllib.request.Request(API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"RemoteScope/{VERSION}",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        if e.code in (403, 429):
            raise OSError("o GitHub limitou as consultas; tente de novo mais tarde") from e
        raise OSError(f"o GitHub respondeu com erro {e.code}") from e
    except urllib.error.URLError as e:
        raise OSError(f"sem conexão com o GitHub ({e.reason})") from e
    except ValueError as e:
        raise OSError("resposta inválida do GitHub") from e
    tag = data.get("tag_name") or ""
    m = re.search(r"\d+(?:\.\d+)*", tag) or re.search(r"\d+(?:\.\d+)*", data.get("name") or "")
    if not m:
        return None
    return {
        "version": m.group(0),
        "tag": tag,
        "name": data.get("name") or tag,
        "url": data.get("html_url") or RELEASES_URL,
        "download": _pick_asset(data.get("assets")),
        "notes": (data.get("body") or "").strip(),
    }


def check(current, timeout=8):
    """(info, há_versão_nova). info é None se não há versão publicada."""
    info = latest(timeout)
    return info, bool(info and is_newer(info["version"], current))
