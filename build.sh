#!/bin/sh
# Gera RemoteScope-<versão>-x86_64.AppImage
# Requisitos: python3, pip (PySide6-Essentials, pyinstaller) e appimagetool OU squashfs-tools (mksquashfs).
set -e
cd "$(dirname "$0")"
VERSION=$(python3 -c "from remotescope.app import VERSION; print(VERSION)")
python3 -c "import PySide6, PyInstaller, paramiko" 2>/dev/null || pip install --user PySide6-Essentials pyinstaller paramiko
QM=$(python3 -c "from PySide6.QtCore import QLibraryInfo as L; print(L.path(L.TranslationsPath))")/qtbase_pt_BR.qm
rm -rf build/pyi AppDir
pyinstaller --noconfirm --clean --onedir --name remotescope --windowed \
  --distpath build/pyi/dist --workpath build/pyi/work --specpath build/pyi \
  --exclude-module tkinter --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml \
  --exclude-module yaml --exclude-module numpy \
  --collect-submodules paramiko --hidden-import cryptography --hidden-import bcrypt --hidden-import nacl \
  --add-data "$QM:PySide6/Qt/translations" \
  --add-data "$PWD/remotescope/assets:remotescope/assets" --hidden-import PySide6.QtSvg \
  --paths . run.py
python3 tools/prune.py build/pyi/dist/remotescope/_internal
mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/256x256/apps
cp -a build/pyi/dist/remotescope AppDir/usr/bin/
cp packaging/AppRun AppDir/AppRun
cp packaging/remotescope.desktop AppDir/remotescope.desktop
cp packaging/remotescope.desktop AppDir/usr/share/applications/
python3 packaging/make_icon.py AppDir/remotescope.png
cp AppDir/remotescope.png AppDir/usr/share/icons/hicolor/256x256/apps/remotescope.png
ln -sf remotescope.png AppDir/.DirIcon
OUT="RemoteScope-${VERSION}-x86_64.AppImage"
TOOL=${APPIMAGETOOL:-appimagetool}
if command -v "$TOOL" >/dev/null 2>&1; then
  ARCH=x86_64 "$TOOL" --no-appstream AppDir "$OUT"
else
  command -v mksquashfs >/dev/null || { echo "Instale o appimagetool ou o squashfs-tools"; exit 1; }
  RUNTIME=${RUNTIME:-build/runtime-x86_64}
  [ -f "$RUNTIME" ] || curl -fsSL -o "$RUNTIME" \
    https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
  rm -f build/app.squashfs "$OUT"
  mksquashfs AppDir build/app.squashfs -root-owned -noappend -comp zstd -Xcompression-level 19 -b 1M -quiet
  cat "$RUNTIME" build/app.squashfs > "$OUT"
  chmod +x "$OUT"
fi
echo "Pronto: $OUT"
