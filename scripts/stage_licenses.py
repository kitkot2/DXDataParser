"""Include licenses and corresponding-source information for a frozen build."""

import argparse
import ast
from collections import defaultdict
from importlib.metadata import distribution
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import sysconfig
from urllib.parse import quote

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import qVersion


PROJECT = Path(__file__).resolve().parents[1]
LICENSE_TEXTS = PROJECT / "scripts" / "license-texts"
LGPL_INSTALLATION = {
    "darwin": (
        "Make a writable copy of DXDataParser.app. Inside Contents/Frameworks, "
        "replace the target files with your compatible arm64 builds, preserving "
        "the relative paths and symlinks. Re-sign the modified copy locally:\n\n"
        "  codesign --force --deep --sign - /path/to/DXDataParser.app\n\n"
        "Launch that copy with Finder. You can also rebuild from the MIT-licensed "
        "DXDataParser source using these modified libraries."
    ),
    "linux": (
        "Copy /usr/lib/dxdataparser to a writable directory. To extract the "
        "same files without installing, run dpkg-deb -x on the installer. "
        "Replace the target files under _internal with compatible x86-64 builds, "
        "preserving the library names and symlinks. Run DXDataParser in that "
        "directory. The MIT-licensed source is also available for rebuilding."
    ),
    "win32": (
        "Copy the DXDataParser installation directory to a writable directory. "
        "Replace the relevant DLLs and Python extension modules under _internal "
        "with compatible x64 builds, preserving their names and paths. Launch "
        "DXDataParser.exe from the copy. The MIT-licensed source is also "
        "available for rebuilding."
    ),
}


def bundled_native_files(collect_toc):
    (entries,) = ast.literal_eval(collect_toc.read_text(encoding="utf-8"))
    return {
        target: Path(source)
        for target, source, kind in entries
        if kind in {"BINARY", "EXTENSION"}
    }


def wheel_license(package, filename, destination):
    installed = distribution(package)
    licenses = [
        installed.locate_file(path)
        for path in installed.files
        if path.name == filename and ".dist-info" in path.as_posix()
    ]
    if len(licenses) != 1:
        raise ValueError(f"Expected one {filename} from {package}, found {len(licenses)}")
    shutil.copyfile(licenses[0], destination)


def debian_owner(path):
    candidates = [str(path), str(path.resolve())]
    if candidates[0].startswith("/lib/"):
        candidates.append("/usr" + candidates[0])
    for candidate in dict.fromkeys(candidates):
        found = subprocess.run(
            ["dpkg-query", "-S", "--", candidate], capture_output=True, text=True
        )
        if found.returncode == 0:
            return found.stdout.splitlines()[0].split(": ", 1)[0]
    raise ValueError(f"No installed Ubuntu package owns {path}")


def ubuntu_notices(native, directory):
    packages = defaultdict(list)
    for target, source in native.items():
        if "site-packages" not in source.parts:
            packages[debian_owner(source)].append(target)

    directory.mkdir()
    shutil.copytree("/usr/share/common-licenses", directory / "common-licenses")
    sources = {}
    lines = ["Ubuntu native dependencies", ""]
    for package, files in sorted(packages.items()):
        package_name = package.split(":")[0]
        filename = f"{package_name}.copyright"
        copyright_path = Path("/usr/share/doc") / package_name / "copyright"
        shutil.copyfile(copyright_path, directory / filename)
        source, version = subprocess.check_output(
            ["dpkg-query", "-W", "-f", "${source:Package}\t${source:Version}", package],
            text=True,
        ).split("\t")
        sources[(source, version)] = (
            f"https://launchpad.net/ubuntu/+source/{source}/{quote(version, safe='')}"
        )
        lines.extend(
            [
                f"{package} ({source} {version})",
                f"Notice: licenses/Ubuntu/{filename}",
                *(f"  {target}" for target in sorted(files)),
                "",
            ]
        )
    source_lines = []
    for (source, version), url in sorted(sources.items()):
        source_lines.append(f"{source} {version}: {url}")
    (directory / "PACKAGE-INVENTORY.txt").write_text(
        "\n".join([*lines, "Corresponding source", *source_lines, ""]), encoding="utf-8"
    )
    return "\n".join(source_lines)


def standalone_python_notices(native, licenses):
    base = Path(sys.base_prefix)
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    for candidate in (base / "LICENSE.txt", Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"):
        if candidate.is_file():
            shutil.copyfile(candidate, licenses / "CPython.txt")
            break
    else:
        raise ValueError("No license text found for the bundled CPython build.")

    if any("libcrypto" in source.name.lower() for source in native.values()):
        openssl = ssl.OPENSSL_VERSION.split()[1]
        # The upstream 3.5.9 and 3.5.10 license texts are identical.
        filename = "OpenSSL-3.5.txt" if openssl in {"3.5.9", "3.5.10"} else f"OpenSSL-{openssl}.txt"
        shutil.copyfile(LICENSE_TEXTS / filename, licenses / filename)
        return (
            f"Bundled CPython {python_version} and OpenSSL {openssl}: "
            f"see licenses/CPython.txt and licenses/{filename}."
        )
    return f"Bundled CPython {python_version}: see licenses/CPython.txt."


def windows_notices(native, licenses, compiler_version):
    filename = f"NSIS-{compiler_version}.txt"
    shutil.copyfile(LICENSE_TEXTS / filename, licenses / filename)
    nsis = "https://sourceforge.net/projects/nsis/files/NSIS%203"
    lines = [
        f"NSIS {compiler_version} installer and LZMA module: see licenses/{filename}.",
        f"Source: {nsis}/{compiler_version}/nsis-{compiler_version}-src.tar.bz2/download",
        "",
    ]
    if any(source.name.lower() == "opengl32sw.dll" for source in native.values()):
        for filename in ("Mesa-11.2.2.txt", "LLVM-3.6.2.txt"):
            shutil.copyfile(LICENSE_TEXTS / filename, licenses / filename)
        lines.extend(
            [
                "Qt's software OpenGL driver includes Mesa 11.2.2 and LLVM 3.6.",
                "See licenses/Mesa-11.2.2.txt and licenses/LLVM-3.6.2.txt.",
                "https://wiki.qt.io/MesaLlvmpipe",
                "",
            ]
        )
    lines.extend(
        [
            "Microsoft Visual C++ Redistributable (x64) is a system prerequisite.",
            "If needed, Setup downloads and runs the official installer from Microsoft.",
            "https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist",
            "",
        ]
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("qt_notices", type=Path)
    parser.add_argument("collect_toc", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--nsis-version")
    options = parser.parse_args()
    version = (options.qt_notices / "VERSION").read_text(encoding="utf-8").strip()
    installed = {qVersion(), pyside_version, distribution("shiboken6").version}
    if installed != {version}:
        parser.error("Qt, PySide6, Shiboken6 and the Qt notices must have the same version.")
    source_notice = (options.qt_notices / "SOURCES.txt").read_text(encoding="utf-8").strip()
    source_archive = f"DXDataParser-{options.version}-qt-sources.tar"
    if f"Release archive: {source_archive}" not in source_notice.splitlines():
        parser.error("Prepare the Qt notices and source archive for this DXDataParser version.")
    native = bundled_native_files(options.collect_toc)
    licenses = options.destination / "licenses"
    licenses.mkdir(parents=True)
    shutil.copyfile(PROJECT / "LICENSE", options.destination / "LICENSE")
    for source in sorted(options.qt_notices.iterdir()):
        if source.is_dir():
            shutil.copytree(source, licenses / source.name)
    bootloader = distribution("pyinstaller").version
    wheel_license("pyinstaller", "COPYING.txt", licenses / "PyInstaller.txt")

    if sys.platform == "linux":
        base = Path(sys.base_prefix).resolve()
        local_runtime = ""
        if base != Path("/usr"):
            bundled_runtime = {
                target: source
                for target, source in native.items()
                if source.resolve().is_relative_to(base)
            }
            local_runtime = standalone_python_notices(bundled_runtime, licenses) + "\n\n"
            native = {target: source for target, source in native.items() if target not in bundled_runtime}
        ubuntu_sources = ubuntu_notices(native, licenses / "Ubuntu")
        icu = ""
        if any(source.name.startswith("libicuuc.so.73") for source in native.values()):
            shutil.copyfile(LICENSE_TEXTS / "ICU-73.2.txt", licenses / "ICU-73.2.txt")
            icu = (
                "ICU 73.2 comes from the Qt wheel. See licenses/ICU-73.2.txt.\n"
                "ICU source: https://github.com/unicode-org/icu/releases/tag/release-73-2\n\n"
            )
        other = (
            f"{local_runtime}See licenses/Ubuntu/PACKAGE-INVENTORY.txt and the accompanying "
            "copyright files for each bundled Ubuntu package.\n\n"
            f"{icu}Matching Ubuntu source packages:\n{ubuntu_sources}"
        )
    else:
        other = standalone_python_notices(native, licenses)
    if sys.platform == "win32":
        other += "\n\n" + windows_notices(native, licenses, options.nsis_version)

    notice = f"""DXDataParser {options.version} third-party notices

DXDataParser uses Qt {version} and Qt for Python {version} (PySide6
and Shiboken6). Copyright The Qt Company Ltd. and contributors. The bundled
Qt and Qt for Python libraries are used under the GNU LGPL version 3. Copies
of LGPLv3 and GPLv3 and upstream third-party attributions are in licenses/.

Corresponding source for Qt and Qt for Python is available in {source_archive}
alongside the installers on the DXDataParser download page and at these
upstream locations:

{source_notice}

Using modified Qt or Qt for Python libraries

You may replace the LGPL libraries with interface-compatible modified builds.
You may reverse engineer the combined work to debug changes to those libraries.
{LGPL_INSTALLATION[sys.platform]}
DXDataParser source: https://github.com/kitkot2/DXDataParser

Other components

PyInstaller {bootloader} bootloader and runtime code: see licenses/PyInstaller.txt.
{other}
"""
    (options.destination / "THIRD_PARTY_NOTICES.txt").write_text(notice, encoding="utf-8")


if __name__ == "__main__":
    main()
