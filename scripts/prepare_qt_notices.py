"""Prepare Qt notices and the matching source archive for a desktop release."""

import argparse
import hashlib
import json
import posixpath
import shutil
import tarfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.request import urlopen


QT_VERSION = "6.12.1"
QT_URL = f"https://download.qt.io/official_releases/qt/6.12/{QT_VERSION}/submodules"
PYSIDE_URL = (
    "https://download.qt.io/official_releases/QtForPython/pyside6/"
    f"PySide6-{QT_VERSION}-src"
)
SOURCES = {
    "qtbase": (QT_URL, "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53"),
    "qtimageformats": (QT_URL, "20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608"),
    "qtsvg": (QT_URL, "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1"),
    "qttools": (QT_URL, "0d3d1a7eba32d1477f36211fb527c2c75f60cb10f3ddc41fdb804fd94147b640"),
    "qtwayland": (QT_URL, "226cafcfd3b8c009f178d157d0772f902f6ee693ee39d219aba50eef0473c143"),
    "pyside-setup": (PYSIDE_URL, "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300"),
}


def source_file(component, directory):
    base_url, expected_hash = SOURCES[component]
    archive = directory / f"{component}-everywhere-src-{QT_VERSION}.tar.xz"
    url = f"{base_url}/{archive.name}"
    if not archive.exists():
        with TemporaryDirectory(dir=directory) as work:
            download = Path(work) / archive.name
            with urlopen(url, timeout=60) as response, download.open("wb") as target:
                shutil.copyfileobj(response, target)
            verify_hash(download, expected_hash)
            download.replace(archive)
    verify_hash(archive, expected_hash)
    return archive, url


def verify_hash(path, expected):
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != expected:
        raise ValueError(f"SHA-256 mismatch for {path}")


def write_module_notices(source, destination):
    destination.mkdir()
    attributions = []
    with tarfile.open(source, "r|xz") as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if not member.isfile():
                continue
            if len(parts) == 3 and parts[1] == "LICENSES":
                if parts[-1] != "LicenseRef-Qt-Commercial.txt":
                    (destination / parts[-1]).write_bytes(archive.extractfile(member).read())
            if parts[-1].startswith("qt_attribution") and parts[-1].endswith(".json"):
                records = json.load(archive.extractfile(member), strict=False)
                for record in records if isinstance(records, list) else [records]:
                    if record.get("Name") and record.get("License"):
                        attributions.append((parts, record))
    if not (destination / "LGPL-3.0-only.txt").is_file():
        raise ValueError(f"Missing LGPLv3 text in {source}")
    if not (destination / "GPL-3.0-only.txt").is_file():
        raise ValueError(f"Missing GPLv3 text in {source}")

    references = {}
    for parts, record in attributions:
        for field in ("LicenseFile", "LicenseFiles", "CopyrightFile"):
            paths = record.get(field, [])
            for path in [paths] if isinstance(paths, str) else paths:
                reference = posixpath.normpath(posixpath.join(*parts[:-1], path))
                references[reference] = None
    with tarfile.open(source, "r|xz") as archive:
        for member in archive:
            if member.isfile() and member.name in references:
                references[member.name] = archive.extractfile(member).read().decode("utf-8", "replace")

    with (destination / "THIRD_PARTY.txt").open("w", encoding="utf-8") as output:
        output.write(f"Upstream third-party attributions from {source.name}\n")
        for parts, record in attributions:
            output.write(f"\n{record['Name']}\n")
            for field in ("Version", "QtUsage", "Homepage", "License", "LicenseId", "Copyright"):
                if record.get(field):
                    output.write(f"{field}: {record[field]}\n")
            for field in ("LicenseFile", "LicenseFiles", "CopyrightFile"):
                paths = record.get(field, [])
                for path in [paths] if isinstance(paths, str) else paths:
                    reference = posixpath.normpath(posixpath.join(*parts[:-1], path))
                    text = references[reference]
                    if text:
                        output.write(f"\n{text.rstrip()}\n")
                    else:
                        output.write(f"See {reference} in the upstream source archive.\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="DXDataParser release version")
    parser.add_argument("--cache", type=Path, default=Path("dist/qt-source-cache"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    options = parser.parse_args()
    options.cache.mkdir(parents=True, exist_ok=True)
    options.output.mkdir(parents=True, exist_ok=True)
    notices = options.output / "qt-notices"
    source_bundle = options.output / f"DXDataParser-{options.version}-qt-sources.tar"
    if notices.exists() or source_bundle.exists():
        parser.error("Move the existing Qt notices and source bundle before generating them again.")
    with TemporaryDirectory(dir=options.output) as work:
        work = Path(work)
        staged_notices = work / "qt-notices"
        staged_notices.mkdir()
        source_links = []
        with tarfile.open(work / source_bundle.name, "x") as bundle:
            for component in SOURCES:
                archive, url = source_file(component, options.cache)
                bundle.add(archive, arcname=archive.name)
                write_module_notices(archive, staged_notices / component)
                source_links.append(f"{archive.name}\n{url}")
        (staged_notices / "SOURCES.txt").write_text(
            f"Qt and Qt for Python {QT_VERSION} corresponding sources\n"
            f"Release archive: {source_bundle.name}\n\n"
            + "\n\n".join(source_links) + "\n",
            encoding="utf-8",
        )
        (staged_notices / "VERSION").write_text(QT_VERSION + "\n", encoding="utf-8")
        staged_notices.rename(notices)
        (work / source_bundle.name).rename(source_bundle)
    print(notices)
    print(source_bundle)


if __name__ == "__main__":
    main()
