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
media-playback-start view-media-visualization go-next go-parent-folder edit-rename document-properties
process-stop system-file-manager view-hidden document-open edit-clear-history""".split()
# tipos de arquivo da tela de arquivos (SFTP): os mais comuns e os genéricos de cada família
MIME = """text-plain text-x-generic text-csv text-html text-xml text-markdown text-x-log text-x-script text-x-python
text-x-c text-x-csrc text-x-chdr text-x-java text-x-makefile text-css text-x-sql text-x-patch application-json
application-javascript application-x-shellscript application-x-php application-x-yaml application-xml
application-pdf application-zip application-x-tar application-x-compressed-tar application-x-bzip-compressed-tar
application-x-xz-compressed-tar application-gzip application-x-7z-compressed application-x-rar
application-vnd.rar application-x-archive application-x-executable application-x-sharedlib application-x-object
application-octet-stream application-x-iso9660-image application-x-cd-image application-vnd.debian.binary-package
application-x-rpm application-x-desktop application-x-sqlite3 application-sql application-x-trash
application-vnd.oasis.opendocument.text application-vnd.oasis.opendocument.spreadsheet
application-vnd.oasis.opendocument.presentation application-msword application-vnd.ms-excel
application-vnd.ms-powerpoint application-vnd.openxmlformats-officedocument.wordprocessingml.document
application-vnd.openxmlformats-officedocument.spreadsheetml.sheet
application-vnd.openxmlformats-officedocument.presentationml.presentation application-x-ms-dos-executable
application-x-msi application-x-ms-shortcut application-pgp-keys application-x-pem-key application-x-x509-ca-cert
application-x-java-archive image-png image-jpeg image-gif image-svg+xml image-bmp image-tiff image-webp
image-x-generic audio-x-generic audio-mpeg audio-x-wav audio-flac video-x-generic video-mp4 video-x-matroska
font-x-generic x-office-document x-office-spreadsheet x-office-presentation package-x-generic
inode-directory unknown""".split()
SIZES = ("16", "22", "32", "48", "64")


def used_names():
    names = set(EXTRA) | set(MIME)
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
