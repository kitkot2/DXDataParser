#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python=${1:-python3}
version=${2:-0.0.0}
notices=${DXDATA_QT_NOTICES:-"$project_dir/dist/qt-notices"}
architecture=$(uname -m)
app="$project_dir/dist/DXDataParser.app"
name="DXDataParser-$version-macOS-$architecture"
archive="$project_dir/dist/$name.zip"
image="$project_dir/dist/$name.dmg"
notice="$project_dir/dist/$name-notices.txt"

if [ "$(uname -s)" != Darwin ]; then
    echo "Build this bundle on macOS." >&2
    exit 1
fi
if ! printf '%s\n' "$version" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    echo "Expected a release version such as 1.0.0." >&2
    exit 1
fi
if [ -e "$app" ] || [ -e "$archive" ] || [ -e "$image" ] || [ -e "$notice" ]; then
    echo "Move the existing macOS build before building again." >&2
    exit 1
fi

scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

PYINSTALLER_CONFIG_DIR="$scratch/cache" "$python" -m PyInstaller --noconfirm --clean --windowed --onedir \
    --name DXDataParser --target-arch "$architecture" \
    --osx-bundle-identifier io.github.kitkot2.dxdataparser \
    --add-data "$project_dir/ui:ui" \
    --specpath "$scratch" --workpath "$scratch/build" --distpath "$scratch/dist" \
    "$project_dir/dxdataparser_gui.py"

bundle="$scratch/dist/DXDataParser.app"
"$python" "$project_dir/scripts/stage_licenses.py" "$version" "$notices" \
    "$scratch/build/DXDataParser/COLLECT-00.toc" "$bundle/Contents/Resources"
plutil -replace CFBundleShortVersionString -string "$version" "$bundle/Contents/Info.plist"
plutil -replace CFBundleVersion -string "$version" "$bundle/Contents/Info.plist"
minimum_os=$("$python" - "$bundle" <<'PY'
from pathlib import Path
import re
import subprocess
import sys

mach_headers = {bytes.fromhex(magic) for magic in ("cffaedfe", "feedfacf", "cafebabe")}
versions = []
for binary in Path(sys.argv[1]).rglob("*"):
    if not binary.is_file() or binary.is_symlink():
        continue
    with binary.open("rb") as stream:
        if stream.read(4) not in mach_headers:
            continue
    build = subprocess.check_output(["vtool", "-show-build", str(binary)], text=True)
    versions.extend(tuple(map(int, value.split("."))) for value in re.findall(r"\bminos\s+(\d+(?:\.\d+)+)", build))
print(".".join(map(str, max(versions))))
PY
)
plutil -replace LSMinimumSystemVersion -string "$minimum_os" "$bundle/Contents/Info.plist"
codesign --force --sign - "$bundle"
codesign --verify --deep --strict "$bundle"
ditto -c -k --sequesterRsrc --keepParent "$bundle" "$scratch/$name.zip"

mkdir "$scratch/disk"
ditto "$bundle" "$scratch/disk/DXDataParser.app"
ln -s /Applications "$scratch/disk/Applications"
cp "$bundle/Contents/Resources/THIRD_PARTY_NOTICES.txt" "$scratch/disk/Third-party notices.txt"
hdiutil create -quiet -volname DXDataParser -srcfolder "$scratch/disk" \
    -format UDZO "$scratch/$name.dmg"

mkdir -p "$project_dir/dist"
mv "$bundle" "$app"
mv "$scratch/$name.zip" "$archive"
mv "$scratch/$name.dmg" "$image"
cp "$app/Contents/Resources/THIRD_PARTY_NOTICES.txt" "$notice"
printf '%s\n' "$app" "$archive" "$image" "$notice"
