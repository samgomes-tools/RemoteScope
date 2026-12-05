"""Enxuga o pacote do PyInstaller antes de virar AppImage: tira plugins do Qt que o app não usa
(eglfs, linuxfb, vnc, tema GTK…), as bibliotecas que só eles puxavam e os símbolos de depuração.
Menos arquivos = AppImage menor e que abre mais rápido. Uso: python3 tools/prune.py <pasta _internal>"""
import os
import re
import shutil
import subprocess
import sys

ROOT = sys.argv[1]
QT = os.path.join(ROOT, "PySide6", "Qt")
PLUG = os.path.join(QT, "plugins")

DROP_PLUGIN_DIRS = ["egldeviceintegrations", "generic"]
KEEP = {
    "platforms": {"libqxcb.so", "libqwayland.so", "libqoffscreen.so", "libqminimal.so"},
    "platformthemes": {"libqxdgdesktopportal.so"},           # sem o tema GTK (puxa GTK, cairo, pango…)
    "imageformats": {"libqjpeg.so", "libqsvg.so", "libqico.so", "libqgif.so"},
    "wayland-graphics-integration-client": {"libqt-plugin-wayland-egl.so", "libshm-emulation-server.so"},
    "wayland-shell-integration": set(),
}


def elf_needed(path):
    try:
        out = subprocess.run(["readelf", "-d", path], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", out)


def is_elf(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def _size():
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(ROOT) for f in fs
               if not os.path.islink(os.path.join(d, f)))


def main():
    if not shutil.which("readelf"):
        print("prune: readelf não encontrado (pacote binutils); pulando a limpeza")
        return
    before = _size()
    for d in DROP_PLUGIN_DIRS:
        shutil.rmtree(os.path.join(PLUG, d), ignore_errors=True)
    for d, keep in KEEP.items():
        pd = os.path.join(PLUG, d)
        if os.path.isdir(pd):
            for f in os.listdir(pd):
                if f not in keep:
                    os.unlink(os.path.join(pd, f))
    tr = os.path.join(QT, "translations")
    if os.path.isdir(tr):
        for f in os.listdir(tr):
            if not f.startswith("qtbase_pt"):
                os.unlink(os.path.join(tr, f))

    # bibliotecas "soltas" (raiz e Qt/lib) que podem sair se ninguém mais precisar delas
    libdirs = [ROOT, os.path.join(QT, "lib")]
    candidates = {}
    for ld in libdirs:
        if os.path.isdir(ld):
            for f in os.listdir(ld):
                p = os.path.join(ld, f)
                # só bibliotecas comuns; módulos do Python (_cffi_backend, *.cpython-*.so, *.abi3.so) ficam
                if f.startswith("lib") and ".so" in f and "cpython" not in f and ".abi3." not in f \
                        and os.path.isfile(p) and is_elf(p):
                    candidates[f] = p
    # raízes: tudo o que não é candidato (extensões Python, plugins, executável) + libpython
    roots = []
    for d, _, fs in os.walk(os.path.dirname(ROOT)):
        for f in fs:
            p = os.path.join(d, f)
            if p in candidates.values() and not f.startswith("libpython"):
                continue
            if is_elf(p):
                roots.append(p)
    keep, todo = set(), list(roots)
    while todo:
        p = todo.pop()
        for n in elf_needed(p) or []:
            if n in candidates and n not in keep:
                keep.add(n)
                todo.append(candidates[n])
    # carregadas por ctypes/dlopen pelo próprio app ou pelo Qt: sempre ficam
    always = re.compile(r"^lib(X11|Xtst|xcb|xkbcommon|EGL|GL|wayland|ffi|python|Qt6XcbQpa|Qt6WaylandClient|"
                        r"Qt6WlShellIntegration|Qt6Svg|Qt6DBus|dbus|fontconfig|freetype|expat|icu)")
    removed = 0
    for n, p in candidates.items():
        if n not in keep and not always.match(n):
            os.unlink(p)
            removed += 1
    # links que apontavam para o que saiu
    for d, _, fs in os.walk(ROOT):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) and not os.path.exists(p):
                os.unlink(p)
    # símbolos de depuração (libpython chega a ter 30 MB)
    if shutil.which("strip"):
        for d, _, fs in os.walk(ROOT):
            for f in fs:
                p = os.path.join(d, f)
                if ".so" in f and not os.path.islink(p) and os.path.getsize(p) > 512 * 1024 and is_elf(p):
                    subprocess.run(["strip", "--strip-debug", p], capture_output=True)
    after = _size()
    print(f"prune: {removed} bibliotecas removidas; {before / 1e6:.0f} MB -> {after / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
