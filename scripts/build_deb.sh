#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(python3 -c 'import sys; sys.path.insert(0, "src"); import androfus; print(androfus.__version__)')"
OUT_DIR="${ROOT_DIR}/dist-deb"
mkdir -p "$OUT_DIR"

# If full Debian packaging toolchain is available, prefer standard dpkg-buildpackage
if command -v dpkg-buildpackage >/dev/null 2>&1 && dpkg -s debhelper dh-python pybuild-plugin-pyproject >/dev/null 2>&1; then
  echo "==> Construyendo con dpkg-buildpackage (modo Debian oficial)..."
  chmod +x debian/rules
  dpkg-buildpackage -us -uc -b
  mv -f "../androfus_${VERSION}"*.deb "$OUT_DIR/"
  echo "==> Paquete generado en: $OUT_DIR/"
  ls -lh "$OUT_DIR/"*.deb
  exit 0
fi

echo "==> debhelper/dh-python no instalados en local; construyendo paquete .deb estándar con dpkg-deb..."
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

PKG_ROOT="${STAGE}/androfus_${VERSION}-1_all"
mkdir -p \
  "${PKG_ROOT}/DEBIAN" \
  "${PKG_ROOT}/usr/bin" \
  "${PKG_ROOT}/usr/libexec" \
  "${PKG_ROOT}/usr/lib/python3/dist-packages" \
  "${PKG_ROOT}/usr/share/applications" \
  "${PKG_ROOT}/usr/share/metainfo" \
  "${PKG_ROOT}/usr/share/polkit-1/actions" \
  "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps" \
  "${PKG_ROOT}/usr/share/man/man1" \
  "${PKG_ROOT}/usr/share/doc/androfus"

# Copy Python package
cp -r src/androfus "${PKG_ROOT}/usr/lib/python3/dist-packages/"
find "${PKG_ROOT}/usr/lib/python3/dist-packages" -name "__pycache__" -type d -exec rm -rf {} +

# Entrypoints
cat <<'EOF' > "${PKG_ROOT}/usr/bin/androfus"
#!/usr/bin/python3
import sys
from androfus.main import main
if __name__ == "__main__":
    raise SystemExit(main())
EOF
chmod 0755 "${PKG_ROOT}/usr/bin/androfus"

cat <<'EOF' > "${PKG_ROOT}/usr/libexec/androfus-helper"
#!/usr/bin/python3
import sys
from androfus.helper import main
if __name__ == "__main__":
    raise SystemExit(main())
EOF
chmod 0755 "${PKG_ROOT}/usr/libexec/androfus-helper"

# Desktop, AppStream, Polkit, Icon, Manpage, Docs
cp data/io.github.eloygumo.androfus.desktop "${PKG_ROOT}/usr/share/applications/"
cp data/io.github.eloygumo.androfus.metainfo.xml "${PKG_ROOT}/usr/share/metainfo/"
cp data/io.github.eloygumo.androfus.policy "${PKG_ROOT}/usr/share/polkit-1/actions/"
cp data/icons/io.github.eloygumo.androfus.svg "${PKG_ROOT}/usr/share/icons/hicolor/scalable/apps/"
gzip -9 -n -c data/man/androfus.1 > "${PKG_ROOT}/usr/share/man/man1/androfus.1.gz"
cp debian/copyright "${PKG_ROOT}/usr/share/doc/androfus/copyright"
gzip -9 -n -c debian/changelog > "${PKG_ROOT}/usr/share/doc/androfus/changelog.gz"

INSTALLED_SIZE="$(du -sk "${PKG_ROOT}/usr" | awk '{print $1}')"

cat <<EOF > "${PKG_ROOT}/DEBIAN/control"
Package: androfus
Version: ${VERSION}-1
Section: utils
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_SIZE}
Maintainer: eloygumo <174521841+eloygumo@users.noreply.github.com>
Homepage: https://github.com/eloygumo/Androfus
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, parted, dosfstools, exfatprogs, ntfs-3g, e2fsprogs, util-linux, polkitd | policykit-1, 7zip | p7zip-full
Recommends: wimtools, grub-efi-amd64-bin, grub-pc-bin, grub2-common, python3-cryptography, python3-serial, usbutils, zstd, xz-utils, smartmontools, rsync, gdisk, adb, fastboot
Suggests: cryptsetup, btrfs-progs, xfs-progs, f2fs-tools, udftools, clamav, usbguard, gddrescue, testdisk
Description: 15-module Linux USB Engineering Suite, MultiBoot Studio & Disk Lab
 Androfus for Linux is a native GTK4 / Libadwaita workstation suite focused
 exclusively on USB drives and hardware engineering: ISO/IMG/RAW/Multi-USB
 flashing, GRUB2/Ventoy MultiBoot, GParted-style partitioning, 12-filesystem
 formatting, SMART diagnostics, KDiskMark-style benchmarks, USB cloning &
 recovery, AndroVault Ultra & LUKS2 encryption, USB security, UART & DevTools.
EOF

# Maintainer scripts
cp debian/postinst "${PKG_ROOT}/DEBIAN/postinst"

DEB_FILE="${OUT_DIR}/androfus_${VERSION}-1_all.deb"
find "$PKG_ROOT" -type d -exec chmod 0755 {} +
find "$PKG_ROOT" -type f -exec chmod 0644 {} +
chmod 0755 "${PKG_ROOT}/usr/bin/androfus" "${PKG_ROOT}/usr/libexec/androfus-helper" "${PKG_ROOT}/DEBIAN/postinst"
dpkg-deb --root-owner-group --build "$PKG_ROOT" "$DEB_FILE"

echo "==> Paquete .deb generado correctamente:"
ls -lh "$DEB_FILE"
dpkg-deb --info "$DEB_FILE" | head -n 25
