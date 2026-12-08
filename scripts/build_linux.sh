#!/bin/sh
set -eu
umask 022

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python=${1:-python3}
version=${2:-0.0.0}
notices=${DXDATA_QT_NOTICES:-"$project_dir/dist/qt-notices"}

if [ "$(uname -s)" != Linux ] || [ "$(uname -m)" != x86_64 ]; then
    echo "Build this package on x86_64 Linux." >&2
    exit 1
fi
dpkg --validate-version "$version"
archive="$project_dir/dist/dxdataparser_${version}_amd64.deb"
notice="$project_dir/dist/dxdataparser_${version}_amd64-notices.txt"
if [ -e "$archive" ] || [ -e "$notice" ]; then
    echo "Move the existing Linux package before building again." >&2
    exit 1
fi

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

PYINSTALLER_CONFIG_DIR="$scratch/cache" "$python" -m PyInstaller --noconfirm --clean --onedir \
    --name DXDataParser --add-data "$project_dir/ui:ui" \
    --specpath "$scratch" --workpath "$scratch/build" --distpath "$scratch/dist" \
    "$project_dir/dxdataparser_gui.py"

bundle="$scratch/dist/DXDataParser"
platforms="$bundle/_internal/PySide6/Qt/plugins/platforms"
for plugin in libqxcb.so libqwayland.so; do
    if [ ! -f "$platforms/$plugin" ]; then
        echo "Missing Qt platform plugin: $plugin" >&2
        exit 1
    fi
done

package="$scratch/package"
install -d "$package/DEBIAN" "$package/usr/bin" "$package/usr/lib/dxdataparser" \
    "$package/usr/share/applications"
cp -a "$bundle/." "$package/usr/lib/dxdataparser/"
ln -s ../lib/dxdataparser/DXDataParser "$package/usr/bin/dxdataparser"
documentation="$package/usr/share/doc/dxdataparser"
"$python" "$project_dir/scripts/stage_licenses.py" "$version" "$notices" \
    "$scratch/build/DXDataParser/COLLECT-00.toc" "$documentation"
cp "$documentation/LICENSE" "$documentation/copyright"

cat > "$package/DEBIAN/control" <<EOF
Package: dxdataparser
Version: $version
Architecture: amd64
Section: science
Priority: optional
Maintainer: Nikita Kotenko <kotenko.na@phystech.edu>
Depends: libc6 (>= 2.39), libegl1, libgl1, libfontconfig1, libxcb-cursor0, libxkbcommon-x11-0, libwayland-client0, libwayland-cursor0, libwayland-egl1
Description: Agilent OpenLab chromatography converter
 Convert signal and metadata files to CSV, JSON and text with Qt desktop
 and command-line interfaces.
EOF

cat > "$package/usr/share/applications/io.github.kitkot2.dxdataparser.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=DXDataParser
Comment=Convert Agilent OpenLab signals and metadata
Exec=dxdataparser
Icon=applications-science
Terminal=false
Categories=Science;
EOF

dpkg-deb --root-owner-group --build "$package" "$scratch/dxdataparser.deb"
mkdir -p "$project_dir/dist"
mv "$scratch/dxdataparser.deb" "$archive"
cp "$documentation/THIRD_PARTY_NOTICES.txt" "$notice"
printf '%s\n' "$archive" "$notice"
