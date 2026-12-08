"""Command-line entry point for batch conversion of Agilent OpenLab data."""

import argparse
import os
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from chemstation import write_signal_csv
from conversion_progress import ConversionCancelled, FileProgress, copy_payload
from dx_converter import SIGNAL_EXTENSIONS, convert_dx_to_csv
from output_paths import staged_output, staged_outputs
from xml_parser import METADATA_EXTENSIONS, METADATA_FORMATS, metadata_filenames, write_metadata


PASSTHROUGH = {".rx", ".amx", ".pmx"}
SUPPORTED = {".dx"} | SIGNAL_EXTENSIONS | METADATA_EXTENSIONS | PASSTHROUGH


def discover(source: Path, output: Path):
    if source.is_file():
        yield source, Path(source.name)
        return
    if not source.is_dir():
        raise ValueError("Expected a file or directory")
    if output.is_relative_to(source):
        raise ValueError("The output directory must be outside the input directory")

    prefix = Path(source.name) if source.suffix.lower() in {".sirslt", ".rslt"} else Path()
    for folder, directories, filenames in os.walk(source, onerror=raise_walk_error):
        directories[:] = sorted(name for name in directories if not name.startswith("."))
        for filename in sorted(filenames):
            path = Path(folder) / filename
            if not filename.startswith(".") and not path.is_symlink() and path.is_file():
                yield path, prefix / path.relative_to(source)


def raise_walk_error(error: OSError) -> None:
    raise error


def output_names(relative: Path, metadata_format: str) -> tuple[Path, ...]:
    suffix = relative.suffix.lower()
    if suffix == ".dx":
        return (relative.with_suffix(""),)
    if suffix in SIGNAL_EXTENSIONS:
        return (relative.with_suffix(".csv"),)
    if suffix in METADATA_EXTENSIONS:
        return tuple(relative.with_name(name) for name in metadata_filenames(relative.name, metadata_format))
    return (relative,)


def convert_file(
    source: Path, targets: tuple[Path, ...], *, mode: str, include_time: bool,
    metadata_format: str, on_progress: FileProgress | None = None,
) -> None:
    suffix = source.suffix.lower()
    if suffix == ".dx":
        convert_dx_to_csv(
            source, mode, output_dir=targets[0], include_time=include_time,
            metadata_format=metadata_format, on_progress=on_progress,
        )
        return

    if suffix in METADATA_EXTENSIONS:
        with staged_outputs(targets) as staged, source.open("rb") as stream:
            write_metadata(stream, staged, metadata_format)
            if on_progress is not None:
                on_progress(1, 1)
        return

    with staged_output(targets[0]) as staged, source.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if suffix in PASSTHROUGH:
            with staged.open("wb") as file:
                copy_payload(stream, file, size, on_progress)
        else:
            with staged.open("w", encoding="utf-8", newline="") as csv_file:
                write_signal_csv(
                    stream, source.name, size, csv_file,
                    include_time=include_time, on_progress=on_progress,
                )


def convert_batch(
    inputs: Sequence[Path], output: Path, *, mode: str, include_time: bool,
    metadata_format: str, report: Callable[[str, bool], None],
    on_progress: Callable[[Path, int], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> Counter[str]:
    output = output.expanduser().resolve()
    jobs = {}
    counts = Counter()

    for item in inputs:
        if check_cancel is not None:
            check_cancel()
        try:
            path = item.expanduser().resolve(strict=True)
            if path.is_file() and path.suffix.lower() not in SUPPORTED:
                raise ValueError(f"Unsupported input extension: {path.suffix or '(none)'}")
            for source, relative in discover(path, output):
                if check_cancel is not None:
                    check_cancel()
                if source.suffix.lower() in SUPPORTED:
                    targets = tuple(output / name for name in output_names(relative, metadata_format))
                    jobs[source, targets] = None
                else:
                    counts["skipped"] += 1
        except (OSError, ValueError) as error:
            report(f"Error: {item}: {error}", True)
            counts["failed"] += 1

    destinations = Counter(str(target).casefold() for _, targets in jobs for target in targets)
    for index, (source, targets) in enumerate(jobs):
        def file_progress(done: int, total: int) -> None:
            if check_cancel is not None:
                check_cancel()
            if on_progress is not None:
                fraction = min(done / total, 1) if total else 0
                on_progress(source, min(99, int(100 * (index + fraction) / len(jobs))))

        progress = file_progress if on_progress is not None or check_cancel is not None else None
        if progress is not None:
            progress(0, 1)
        try:
            for target in targets:
                if destinations[str(target).casefold()] != 1:
                    raise ValueError(f"Several inputs map to the same output: {target}")
                if not target.parent.resolve().is_relative_to(output):
                    raise ValueError(f"Output path resolves outside the output directory: {target}")
            convert_file(
                source, targets, mode=mode, include_time=include_time,
                metadata_format=metadata_format, on_progress=progress,
            )
        except ConversionCancelled:
            raise
        except Exception as error:
            report(f"Error: {source}: {error}", True)
            counts["failed"] += 1
        else:
            status = "Copied" if source.suffix.lower() in PASSTHROUGH else "Converted"
            counts[status.lower()] += 1
            report(f"{status} {source} -> {', '.join(map(str, targets))}", False)

    if not jobs and not counts["failed"]:
        report("Error: no supported input files found.", True)
        counts["failed"] += 1
    return counts


def conversion_summary(counts: Counter[str]) -> str:
    return (
        f"Converted: {counts['converted']}, copied: {counts['copied']}, "
        f"skipped: {counts['skipped']}, failed: {counts['failed']}."
    )


def run_conversion(
    inputs: list[Path], output: Path, *, mode: str, include_time: bool, metadata_format: str
) -> int:
    def report(message: str, is_error: bool) -> None:
        print(message, file=sys.stderr if is_error else sys.stdout, flush=True)

    counts = convert_batch(
        inputs, output, mode=mode, include_time=include_time,
        metadata_format=metadata_format, report=report,
    )
    print(conversion_summary(counts))
    return int(bool(counts["failed"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dxdataparser", description="Convert Agilent OpenLab signals and metadata."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    convert = commands.add_parser("convert", help="Convert files and result folders")
    convert.add_argument("inputs", nargs="+", type=Path, help="Files or directories")
    convert.add_argument("-o", "--output", required=True, type=Path, help="Output directory")
    convert.add_argument(
        "--mode", choices=("clean", "full"), default="clean",
        help="Keep DX metadata only (clean) or all auxiliary DX members (full)",
    )
    convert.add_argument("--include-time", action="store_true", help="Add rt_min to signal CSVs")
    convert.add_argument(
        "--metadata", choices=tuple(METADATA_FORMATS), default="both",
        help="Metadata report format (default: JSON and TXT)",
    )
    args = parser.parse_args(argv)
    try:
        return run_conversion(
            args.inputs, args.output, mode=args.mode, include_time=args.include_time,
            metadata_format=args.metadata,
        )
    except KeyboardInterrupt:
        print("Conversion interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
