"""Convert an Agilent OpenLab DX archive using local Python readers."""

import os
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from chemstation import write_signal_csv
from conversion_progress import ConversionCancelled, FileProgress, copy_payload
from output_paths import staged_output
from xml_parser import METADATA_EXTENSIONS, METADATA_FORMATS, metadata_filenames, write_metadata


SIGNAL_EXTENSIONS = {".ch", ".uv"}


def export_name(name: str) -> str:
    if os.name == "nt" and PureWindowsPath(name).is_reserved():
        return "_" + name
    return name


def convert_dx_to_csv(
    dx_file: Path | str,
    mode: str = "clean",
    *,
    output_dir: Path | str | None = None,
    include_time: bool = False,
    metadata_format: str | None = None,
    on_progress: FileProgress | None = None,
) -> Path:
    source = Path(dx_file)
    target = Path(output_dir) if output_dir is not None else source.with_suffix("")
    mode = mode.lower()
    if mode not in {"clean", "full", "1"}:
        raise ValueError(f"Unknown DX export mode: {mode}")
    if metadata_format is not None and metadata_format not in METADATA_FORMATS:
        raise ValueError(f"Unknown metadata format: {metadata_format}")

    with zipfile.ZipFile(source) as archive:
        exports = plan_exports(archive, full=mode == "full", metadata_format=metadata_format)
        members = signal_members(archive) if metadata_format else None
        total_size = sum(entry.file_size for entry, _ in exports)
        processed = 0
        with staged_output(target) as staged:
            staged.mkdir()
            for entry, names in exports:
                outputs = tuple(staged / name for name in names)
                suffix = PurePosixPath(entry.filename).suffix.lower()

                def report_member(done: int, total: int) -> None:
                    consumed = entry.file_size * done // total if total else 0
                    on_progress(processed + consumed, total_size)

                member_progress = report_member if on_progress is not None else None
                if on_progress is not None:
                    on_progress(processed, total_size)
                try:
                    with archive.open(entry) as stream:
                        if suffix in SIGNAL_EXTENSIONS:
                            with outputs[0].open("w", encoding="utf-8", newline="") as csv_file:
                                write_signal_csv(
                                    stream, entry.filename, entry.file_size, csv_file,
                                    include_time=include_time, on_progress=member_progress,
                                )
                        elif metadata_format and suffix in METADATA_EXTENSIONS:
                            write_metadata(stream, outputs, metadata_format, members=members)
                        else:
                            with outputs[0].open("wb") as file:
                                copy_payload(stream, file, entry.file_size, member_progress)
                except ConversionCancelled:
                    raise
                except Exception as error:
                    raise ValueError(f"{entry.filename}: {error}") from error
                processed += entry.file_size
                if on_progress is not None:
                    on_progress(processed, total_size)

    return target


def plan_exports(archive: zipfile.ZipFile, *, full: bool, metadata_format: str | None):
    exports = []
    output_names = set()
    is_openlab = False
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        part = PurePosixPath(entry.filename)
        suffix = part.suffix.lower()
        signal = suffix in SIGNAL_EXTENSIONS
        is_openlab |= signal or part.name.lower() == "injection.acmd"
        if not (signal or full or suffix in {".acmd", ".xml"}):
            continue

        if part.is_absolute() or ".." in part.parts or "\\" in entry.filename or ":" in part.name:
            raise ValueError(f"Invalid DX member path: {entry.filename!r}")
        if signal:
            names = (part.stem + ".csv",)
        elif metadata_format and suffix in METADATA_EXTENSIONS:
            names = metadata_filenames(part.name, metadata_format)
        else:
            names = (part.name,)
        names = tuple(export_name(name) for name in names)
        for name in names:
            if not name or name.casefold() in output_names:
                raise ValueError(f"Conflicting DX output name: {name!r}")
            output_names.add(name.casefold())
        exports.append((entry, names))

    if not is_openlab:
        raise ValueError("ZIP has no OpenLab CH/UV signal or injection.acmd")
    return exports


def signal_members(archive: zipfile.ZipFile) -> dict:
    members = {}
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        path = PurePosixPath(entry.filename)
        suffix = path.suffix.lower()
        if suffix in SIGNAL_EXTENSIONS | {".it", ".uvd"}:
            part = {"path": entry.filename}
            if suffix in SIGNAL_EXTENSIONS:
                part["csv"] = export_name(path.stem + ".csv")
            members.setdefault(path.stem.strip("{}").casefold(), []).append(part)
    return members
