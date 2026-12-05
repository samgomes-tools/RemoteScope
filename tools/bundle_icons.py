"""Copia do Breeze (LGPL) só os ícones que o RemoteScope usa, para o app ter os mesmos ícones em qualquer distro.
Uso: python3 tools/bundle_icons.py [pasta_do_breeze]   (padrão: /usr/share/icons)"""
import glob
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/icons"
OUT = os.path.join(ROOT, "remotescope", "assets", "icons")
EXTRA = """dialog-error dialog-information dialog-password document-encrypt window-close rating rating-unrated go-down
edit-clear preferences-desktop-theme preferences-desktop-color preferences-system-windows preferences-other
network-wired security-high folder-pictures utilities-terminal preferences-desktop-icons view-preview
preferences-desktop preferences-system-network computer document-save edit-undo games-config-options
media-playback-start view-media-visualization""".split()
SIZES = ("16", "22", "32", "48", "64")


def used_names():
    names = set(EXTRA)
    for f in glob.glob(os.path.join(ROOT, "remotescope", "**", "*.py"), recursive=True):
        s = open(f, encoding="utf-8").read()
        names |= set(re.findall(r'fromTheme\(\s*"([a-z0-9-]+)"', s))
        names |= set(re.findall(r'_GLYPH = \{[^}]*\}', s) and re.findall(r':\s*"([a-z0-9-]+)"',
                     re.search(r'_GLYPH = \{[^}]*\}', s).group(0)) or [])
    s = open(os.path.join(ROOT, "remotescope", "ui", "icons.py"), encoding="utf-8").read()
    names |= set(re.findall(r':\s*"([a-z0-9-]+)"', s[s.index("SYSTEM"):s.index("def _draw")]))
    return names


def main():
    names = used_names()
    shutil.rmtree(OUT, ignore_errors=True)
    for src, dst, inherits in (("breeze", "remotescope-breeze", "hicolor"),
                               ("breeze-dark", "remotescope-breeze-dark", "hicolor")):
        dirs = set()
        n = 0
        for name in sorted(names):
            for path in glob.glob(os.path.join(SRC, src, "*", "*", name + ".svg")):
                ctx, size = path.split(os.sep)[-3:-1]
                if size not in SIZES:
                    continue
                d = os.path.join(OUT, dst, ctx, size)
                os.makedirs(d, exist_ok=True)
                shutil.copyfile(os.path.realpath(path), os.path.join(d, name + ".svg"))
                dirs.add((ctx, size))
                n += 1
        lines = [f"[Icon Theme]\nName={dst}\nComment=Subconjunto do Breeze (KDE, LGPL) usado pelo RemoteScope\n"
                 f"Inherits={inherits}\nDirectories=" + ",".join(f"{c}/{s}" for c, s in sorted(dirs)) + "\n"]
        for c, s in sorted(dirs):
            lines.append(f"\n[{c}/{s}]\nSize={s}\nType=Fixed\n")
        open(os.path.join(OUT, dst, "index.theme"), "w").write("".join(lines))
        print(dst, n, "arquivos")
    missing = [x for x in names if not glob.glob(os.path.join(OUT, "remotescope-breeze", "*", "*", x + ".svg"))]
    if missing:
        print("sem ícone no Breeze:", " ".join(sorted(missing)))


if __name__ == "__main__":
    main()
