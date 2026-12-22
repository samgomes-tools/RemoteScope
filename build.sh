#!/bin/sh
# Gera os pacotes do RemoteScope a partir do código-fonte.
#
#   ./build.sh              AppImage (padrão)
#   ./build.sh appimage     RemoteScope-<versão>-x86_64.AppImage
#   ./build.sh deb          remotescope_<versão>_amd64.deb      (Debian, Ubuntu, Linux Mint…)
#   ./build.sh rpm          remotescope-<versão>-1.x86_64.rpm   (Fedora, openSUSE, RHEL…)
#   ./build.sh all          os três
#
# Requisitos: python3 e pip (PySide6-Essentials, PyInstaller, paramiko; instalados sozinhos se faltarem).
#   AppImage: appimagetool OU squashfs-tools (mksquashfs)
#   .deb:     dpkg-deb (pacote dpkg, já vem no Debian/Ubuntu)
#   .rpm:     rpmbuild (pacote rpm-build no Fedora, rpm no Debian/Ubuntu)
set -e
cd "$(dirname "$0")"

TARGETS=${*:-appimage}
[ "$TARGETS" = "all" ] && TARGETS="appimage deb rpm"
for t in $TARGETS; do
  case "$t" in
    appimage|deb|rpm) ;;
    -h|--help|help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Formato desconhecido: $t (use appimage, deb, rpm ou all)"; exit 1 ;;
  esac
done
# confere as ferramentas antes de compilar (a compilação leva alguns minutos)
for t in $TARGETS; do
  case "$t" in
    deb) command -v dpkg-deb >/dev/null || { echo "Para o .deb instale o dpkg (dpkg-deb)"; exit 1; } ;;
    rpm) command -v rpmbuild >/dev/null || { echo "Para o .rpm instale o rpm-build (Fedora) ou rpm (Debian/Ubuntu)"; exit 1; } ;;
  esac
done

VERSION=$(python3 -c "from remotescope.app import VERSION; print(VERSION)")
MAINTAINER=${MAINTAINER:-"RemoteScope <remotescope@users.noreply.github.com>"}
HOMEPAGE="https://github.com/samgomes-tools/RemoteScope"
SUMMARY="Acesso remoto RDP, VNC e SSH em abas"

# ------------------------------------------------------------------ programa (PyInstaller), comum aos três
bundle() {
  python3 -c "import PySide6, PyInstaller, paramiko" 2>/dev/null || pip install --user PySide6-Essentials pyinstaller paramiko
  QM=$(python3 -c "from PySide6.QtCore import QLibraryInfo as L; print(L.path(L.TranslationsPath))")/qtbase_pt_BR.qm
  rm -rf build/pyi
  pyinstaller --noconfirm --clean --onedir --name remotescope --windowed \
    --distpath build/pyi/dist --workpath build/pyi/work --specpath build/pyi \
    --exclude-module tkinter --exclude-module PySide6.QtQml \
    --exclude-module yaml --exclude-module numpy \
    --collect-submodules paramiko --hidden-import cryptography --hidden-import bcrypt --hidden-import nacl \
    --add-data "$QM:PySide6/Qt/translations" \
    --add-data "$PWD/remotescope/assets:remotescope/assets" --hidden-import PySide6.QtSvg \
    --paths . run.py
  python3 tools/prune.py build/pyi/dist/remotescope/_internal
  python3 packaging/make_icon.py build/remotescope.png
}

# ------------------------------------------------------------------ instalação no sistema (.deb e .rpm)
# /opt/remotescope com o programa, /usr/bin/remotescope, atalho no menu e ícone
stage() {  # $1 = pasta raiz, $2 = deb|rpm
  root=$1
  rm -rf "$root"
  mkdir -p "$root/opt" "$root/usr/bin" "$root/usr/share/applications" \
           "$root/usr/share/icons/hicolor/256x256/apps" "$root/usr/share/doc/remotescope"
  cp -a build/pyi/dist/remotescope "$root/opt/remotescope"
  # o app sabe que veio de um pacote: atualização pelo pacote novo, não trocando o AppImage
  printf '#!/bin/sh\nexport REMOTESCOPE_PACKAGE=%s\nexec /opt/remotescope/remotescope "$@"\n' "$2" > "$root/usr/bin/remotescope"
  chmod 755 "$root/usr/bin/remotescope"
  cp packaging/remotescope.desktop "$root/usr/share/applications/"
  cp build/remotescope.png "$root/usr/share/icons/hicolor/256x256/apps/"
  cp LICENSE "$root/usr/share/doc/remotescope/copyright"
  chmod -R u+rwX,go+rX,go-w "$root"
}

build_deb() {
  root=build/deb/root
  stage "$root" deb
  mkdir -p "$root/DEBIAN"
  size=$(du -sk --exclude=DEBIAN "$root" | cut -f1)
  cat > "$root/DEBIAN/control" <<EOF
Package: remotescope
Version: $VERSION
Architecture: amd64
Maintainer: $MAINTAINER
Installed-Size: $size
Depends: libc6 (>= 2.38), libgl1, libegl1, libxext6, libxcb1, libdrm2, libwayland-client0, libwayland-cursor0, libwayland-egl1
Recommends: freerdp3-x11 | freerdp2-x11, openssh-client, xterm, libsecret-tools
Section: net
Priority: optional
Homepage: $HOMEPAGE
Description: $SUMMARY
 Cliente de acesso remoto com abas: RDP (FreeRDP), VNC (embutido) e SSH,
 com gerenciador de arquivos SFTP, status em tempo real, mosaico e
 túnel SSH.
EOF
  OUT="remotescope_${VERSION}_amd64.deb"
  dpkg-deb --root-owner-group --build -Zxz "$root" "$OUT" >/dev/null
  echo "Pronto: $OUT"
}

build_rpm() {
  top=$PWD/build/rpm
  rm -rf "$top"
  mkdir -p "$top/SPECS" "$top/RPMS"
  stage "$top/stage" rpm
  cat > "$top/SPECS/remotescope.spec" <<EOF
Name:           remotescope
Version:        $VERSION
Release:        1
Summary:        $SUMMARY
License:        GPL-3.0-or-later
URL:            $HOMEPAGE
BuildArch:      x86_64
# o programa leva as próprias bibliotecas (Qt, Python): sem dependências automáticas delas
AutoReqProv:    no
# pelas bibliotecas, não pelos nomes dos pacotes (que mudam entre Fedora, openSUSE e RHEL)
Requires:       glibc >= 2.38
Requires:       libGL.so.1()(64bit), libEGL.so.1()(64bit), libXext.so.6()(64bit), libxcb.so.1()(64bit)
Requires:       libdrm.so.2()(64bit), libwayland-client.so.0()(64bit), libwayland-cursor.so.0()(64bit), libwayland-egl.so.1()(64bit)
Recommends:     freerdp, openssh-clients, xterm, libsecret

%global debug_package %{nil}
%global __os_install_post %{nil}
%define _build_id_links none

%description
Cliente de acesso remoto com abas: RDP (FreeRDP), VNC (embutido) e SSH,
com gerenciador de arquivos SFTP, status em tempo real, mosaico e túnel SSH.

%install
cp -a $top/stage/. %{buildroot}/

%files
/opt/remotescope
/usr/bin/remotescope
/usr/share/applications/remotescope.desktop
/usr/share/icons/hicolor/256x256/apps/remotescope.png
%doc /usr/share/doc/remotescope/copyright
EOF
  rpmbuild --quiet --define "_topdir $top" -bb "$top/SPECS/remotescope.spec"
  OUT="remotescope-${VERSION}-1.x86_64.rpm"
  cp "$top/RPMS/x86_64/$OUT" "$OUT"
  echo "Pronto: $OUT"
}

build_appimage() {
  rm -rf AppDir
  mkdir -p AppDir/usr/bin AppDir/usr/share/applications AppDir/usr/share/icons/hicolor/256x256/apps
  cp -a build/pyi/dist/remotescope AppDir/usr/bin/
  cp packaging/AppRun AppDir/AppRun
  cp packaging/remotescope.desktop AppDir/remotescope.desktop
  cp packaging/remotescope.desktop AppDir/usr/share/applications/
  cp build/remotescope.png AppDir/remotescope.png
  cp build/remotescope.png AppDir/usr/share/icons/hicolor/256x256/apps/remotescope.png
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
}

mkdir -p build
bundle
for t in $TARGETS; do
  "build_$t"
done
