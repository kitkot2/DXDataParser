"""Streaming CSV export for OpenLab CH 179/OL and UV 131/OL signals."""

import csv
import struct
from pathlib import Path
from typing import BinaryIO, TextIO

from conversion_progress import FileProgress


CH_DATA_START = 6144
UV_DATA_START = 4096
SAMPLE_BYTES = struct.calcsize("<d")
SCANS_PER_BLOCK = 128


def read_exact(source: BinaryIO, size: int) -> bytes:
    data = source.read(size)
    if len(data) != size:
        raise ValueError(f"Truncated binary data (expected {size} bytes, got {len(data)})")
    return data


def write_signal_csv(
    source: BinaryIO, filename: str, size: int, output: TextIO, *, include_time: bool = False,
    on_progress: FileProgress | None = None,
) -> None:
    suffix = Path(filename).suffix.lower()
    if suffix not in {".ch", ".uv"}:
        raise ValueError(f"Unsupported signal extension: {suffix}")

    header = read_exact(source, 352)
    version = header[1 : 1 + header[0]].decode("ascii", errors="replace")
    subtype = header[348:352:2].decode("ascii", errors="replace")
    expected_version = "179" if suffix == ".ch" else "131"
    if version != expected_version or subtype != "OL":
        raise ValueError(
            f"Unsupported {suffix.upper()} format {version!r}/{subtype!r}; "
            f"expected {expected_version}/OL"
        )

    if suffix == ".ch":
        header += read_exact(source, CH_DATA_START - len(header))
        write_channel(
            source, header, size, output, include_time=include_time, on_progress=on_progress
        )
    else:
        header += read_exact(source, UV_DATA_START - len(header))
        write_spectra(
            source, header, size, output, include_time=include_time, on_progress=on_progress
        )


def write_channel(
    source: BinaryIO, header: bytes, size: int, output: TextIO, *, include_time: bool,
    on_progress: FileProgress | None = None,
) -> None:
    (block_number,) = struct.unpack_from(">I", header, 264)
    if (block_number - 1) * 512 != CH_DATA_START:
        raise ValueError("Unexpected CH data offset")

    payload_size = size - CH_DATA_START
    count, remainder = divmod(payload_size, SAMPLE_BYTES)
    if count < 1 or remainder:
        raise ValueError("Invalid CH data length")

    first_ms, last_ms = struct.unpack_from(">2f", header, 282)
    intercept, scale = struct.unpack_from(">2d", header, 4724)
    if intercept != intercept:
        intercept = 0.0
    start = first_ms / 60000
    stop = last_ms / 60000
    step = (stop - start) / max(count - 1, 1)

    output.write("rt_min,intensity\n" if include_time else "intensity\n")
    written = 0
    while written < count:
        points = min(8192, count - written)
        block = read_exact(source, points * SAMPLE_BYTES)
        rows = []
        for index, (raw,) in enumerate(struct.iter_unpack("<d", block), start=written):
            intensity = "%.15g" % (raw * scale + intercept)
            if include_time:
                time = stop if index == count - 1 and count > 1 else start + step * index
                intensity = f"{time:.17g},{intensity}"
            rows.append(intensity)
        output.write(normalize_numbers("\n".join(rows)) + "\n")
        written += points
        if on_progress is not None:
            on_progress(written, count)


def write_spectra(
    source: BinaryIO, header: bytes, size: int, output: TextIO, *, include_time: bool,
    on_progress: FileProgress | None = None,
) -> None:
    (scan_count,) = struct.unpack_from(">I", header, 278)
    (scale,) = struct.unpack_from(">d", header, 3085)
    scan_header = read_exact(source, 22)
    grid = struct.unpack_from("<3H", scan_header, 8)
    start, stop, step = grid
    if scan_count < 1 or step == 0 or stop < start or (stop - start) % step:
        raise ValueError("Invalid UV scan count or wavelength axis")

    wavelengths = range(start, stop + 1, step)
    record = struct.Struct(f"<4xi3H8x{len(wavelengths)}d")
    if size != UV_DATA_START + scan_count * record.size:
        raise ValueError("UV data length disagrees with the scan count and wavelength axis")

    columns = ["rt_min"] if include_time else []
    columns.extend(f"{wavelength / 20:g}" for wavelength in wavelengths)
    csv.writer(output, lineterminator="\n").writerow(columns)
    row_format = ",".join(["%.15g"] * len(wavelengths))
    for offset in range(0, scan_count, SCANS_PER_BLOCK):
        scan_block = min(SCANS_PER_BLOCK, scan_count - offset)
        byte_count = scan_block * record.size
        prefix = scan_header if offset == 0 else b""
        block = prefix + read_exact(source, byte_count - len(prefix))
        rows = []
        for scan in record.iter_unpack(block):
            if scan[1:4] != grid:
                raise ValueError("UV wavelength axis changes between scans")
            row = row_format % tuple(value * scale for value in scan[4:])
            if include_time:
                row = f"{scan[0] / 60000:.17g},{row}"
            rows.append(row)
        output.write(normalize_numbers("\n".join(rows)) + "\n")
        if on_progress is not None:
            on_progress(offset + scan_block, scan_count)


def normalize_numbers(values: str) -> str:
    # Keep the missing-value and infinity spellings of the original CSV exporter.
    return values.replace("nan", "").replace("inf", "Inf")
