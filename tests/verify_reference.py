"""Compare complete CSV exports with the captured R reference, without running R."""

import argparse
import math
import zipfile
from itertools import zip_longest
from pathlib import Path


def compare_number(reference: bytes, actual: bytes, *, relative_tolerance: float) -> None:
    if reference == actual:
        return
    if not reference or not actual or not math.isclose(
        float(reference), float(actual), rel_tol=relative_tolerance, abs_tol=1e-12
    ):
        raise ValueError(f"{reference!r} != {actual!r}")


def verify(reference: Path, output: Path, *, include_time: bool = True) -> int:
    total_values = 0
    with zipfile.ZipFile(reference) as archive:
        tables = {name for name in archive.namelist() if name.endswith(".csv")}
        actual_tables = {path.relative_to(output).as_posix() for path in output.rglob("*.csv")}
        if not tables or actual_tables != tables:
            raise ValueError(
                f"CSV set differs. Missing: {sorted(tables - actual_tables)}. "
                f"Unexpected: {sorted(actual_tables - tables)}."
            )
        for name in sorted(tables):
            with archive.open(name) as expected, (output / name).open("rb") as actual:
                if include_time:
                    with archive.open(name.removesuffix(".csv") + ".rt") as axis:
                        rows, columns = compare_table(name, expected, actual, axis=axis)
                else:
                    rows, columns = compare_table(name, expected, actual)
            print(f"{name}: {rows:,} rows × {columns} signal columns", flush=True)
            total_values += rows * columns

    times = " and all retention times" if include_time else ""
    print(f"{len(tables)} CSVs matched ({total_values:,} signal values{times}).")
    return 0


def compare_table(name, expected, actual, *, axis=None) -> tuple[int, int]:
    header = expected.readline()
    actual_header = b"rt_min," + header if axis is not None else header
    if actual.readline() != actual_header:
        raise ValueError(f"{name}: CSV column order differs")
    width = header.count(b",") + 1
    row_number = 0
    streams = (expected, actual, axis) if axis is not None else (expected, actual)
    for row_number, row in enumerate(zip_longest(*streams), start=1):
        if None in row:
            raise ValueError(f"{name}: different number of rows")
        reference_row, signals, *time = row
        try:
            if axis is not None:
                observed_rt, _, signals = signals.partition(b",")
                compare_number(time[0].strip(), observed_rt, relative_tolerance=1e-13)
            if reference_row != signals:
                reference_fields = reference_row.rstrip(b"\r\n").split(b",")
                observed_fields = signals.rstrip(b"\r\n").split(b",")
                if len(reference_fields) != width or len(observed_fields) != width:
                    raise ValueError("CSV row width differs")
                for reference, observed in zip(reference_fields, observed_fields):
                    compare_number(reference, observed, relative_tolerance=2e-14)
        except ValueError as error:
            raise ValueError(f"{name}, data row {row_number}: {error}") from error
    return row_number, width


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="ZIP of captured reference CSVs and .rt files")
    parser.add_argument("output", type=Path, help="CLI output directory")
    parser.add_argument("--without-time", action="store_true", help="Check the default CSV schema")
    args = parser.parse_args()
    try:
        raise SystemExit(verify(args.reference, args.output, include_time=not args.without_time))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")
