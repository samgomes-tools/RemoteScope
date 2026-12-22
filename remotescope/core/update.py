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
    """O AppImage da versão (o primeiro arquivo .AppImage, sem diferenciar maiúsculas) ou {}."""
    for a in assets or []:
        if str(a.get("name", "")).lower().endswith(".appimage"):
            return a
    return {}


def latest(timeout=8):
    """Última versão publicada: {"version", "tag", "name", "url", "download", "notes"}.
    Retorna None se o repositório ainda não tem versão publicada. Erros de rede sobem como OSError."""
    from ..app import VERSION
    import os
    api = os.environ.get("REMOTESCOPE_UPDATE_API") or API  # só para testes
    req = urllib.request.Request(api, headers={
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
    asset = _pick_asset(data.get("assets"))
    digest = str(asset.get("digest") or "")
    return {
        "version": m.group(0),
        "tag": tag,
        "name": data.get("name") or tag,
        "url": data.get("html_url") or RELEASES_URL,
        "download": asset.get("browser_download_url", ""),
        "size": int(asset.get("size") or 0),
        "sha256": digest[7:].lower() if digest.lower().startswith("sha256:") else "",
        "notes": (data.get("body") or "").strip(),
        "published": str(data.get("published_at") or "")[:10],  # AAAA-MM-DD
    }


def check(current, timeout=8):
    """(info, há_versão_nova). info é None se não há versão publicada."""
    info = latest(timeout)
    return info, bool(info and is_newer(info["version"], current))


# ---------------------------------------------------------------- atualizar sozinho (só no AppImage)
class Cancelled(Exception):
    pass


def appimage_path(env=None):
    """Caminho do AppImage em execução (a variável APPIMAGE é posta pelo próprio AppImage), ou ""."""
    import os
    p = (env if env is not None else os.environ).get("APPIMAGE", "")
    return p if p and os.path.isfile(p) else ""


def installed_package(env=None):
    """"deb" ou "rpm" quando o app foi instalado por um desses pacotes (o /usr/bin/remotescope do pacote avisa
    pela variável REMOTESCOPE_PACKAGE), senão ""."""
    import os
    p = (env if env is not None else os.environ).get("REMOTESCOPE_PACKAGE", "")
    return p if p in ("deb", "rpm") else ""


def self_update_problem(info, target):
    """Por que não dá para atualizar sozinho (texto) ou "" se dá."""
    import os
    pkg = installed_package()
    if pkg:
        return f"o RemoteScope foi instalado pelo pacote .{pkg} (atualize instalando o .{pkg} da versão nova)"
    if not target:
        return "o RemoteScope não está rodando pelo AppImage"
    if not (info or {}).get("download"):
        return "a versão publicada não tem o arquivo AppImage"
    folder = os.path.dirname(target) or "."
    if not os.access(folder, os.W_OK) or not os.access(target, os.W_OK):
        return f"sem permissão para gravar em {folder}"
    return ""


def download(info, target, progress=None, cancel=None, timeout=30):
    """Baixa o AppImage novo ao lado do atual (arquivo .download) e confere tamanho, SHA-256 (quando o GitHub
    informa) e se é um executável Linux. progress(feitos, total); cancel() -> True interrompe.
    Retorna o caminho do arquivo baixado. Erros sobem como OSError (ou Cancelled)."""
    import hashlib
    import os
    from ..app import VERSION
    tmp = target + ".download"
    req = urllib.request.Request(info["download"], headers={"User-Agent": f"RemoteScope/{VERSION}"})
    h = hashlib.sha256()
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            while True:
                if cancel and cancel():
                    raise Cancelled()
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except urllib.error.URLError as e:
        _remove(tmp)
        raise OSError(f"falha ao baixar ({getattr(e, 'reason', e)})") from e
    except BaseException:
        _remove(tmp)
        raise
    problem = ""
    if info.get("size") and done != info["size"]:
        problem = "o download veio incompleto"
    elif info.get("sha256") and h.hexdigest() != info["sha256"]:
        problem = "o arquivo baixado não confere com o publicado (SHA-256)"
    else:
        with open(tmp, "rb") as f:
            if f.read(4) != b"\x7fELF":
                problem = "o arquivo baixado não é um AppImage"
    if problem:
        _remove(tmp)
        raise OSError(problem)
    os.chmod(tmp, 0o755)
    return tmp


def install(downloaded, target):
    """Troca o AppImage pelo novo. O que está rodando continua funcionando (o arquivo antigo só some
    quando ele fecha); a versão nova vale ao abrir de novo. Mantém o mesmo caminho para os atalhos."""
    import os
    try:
        os.chmod(downloaded, os.stat(target).st_mode | 0o111)
    except OSError:
        pass
    os.replace(downloaded, target)


def _remove(path):
    import os
    try:
        os.remove(path)
    except OSError:
        pass


def highlights(notes, n=3):
    """Os primeiros itens de lista das notas da versão (markdown), sem a marcação, para um resumo curto."""
    out = []
    for line in (notes or "").splitlines():
        m = re.match(r"\s*[-*+]\s+(.+)", line)
        if m:
            t = re.sub(r"[*_`]|\[([^\]]*)\]\([^)]*\)", lambda x: x.group(1) or "", m.group(1)).strip()
            if t:
                out.append(t)
        if len(out) >= n:
            break
    return out
