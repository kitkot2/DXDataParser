"""Extract Agilent metadata and render it as JSON or plain text."""

import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import BinaryIO

from scml_to_xml import expand_scml


METADATA_EXTENSIONS = {".xml", ".acaml", ".acmd", ".mfx", ".scml"}
METADATA_FORMATS = {"both": (".json", ".txt"), "json": (".json",), "txt": (".txt",)}
ACMD_INJECTION = {
    "sample_name": "SampleName", "location": "Location", "operator": "RunOperator",
    "run_datetime": "RunDateTime", "acquisition_method": "AcquisitionMethod",
    "injection_source": "InjectionSource", "injection_volume": "InjectionVolume",
    "injection_volume_units": "InjectionVolumeUnits", "sequence_line": "SequenceLine",
    "replicate": "Replicate", "barcode": "Barcode",
}
ACMD_SIGNAL = {
    "trace_id": "TraceId", "channel_name": "ChannelName", "description": "Description",
    "device_name": "DeviceName", "detector_type": "DetectorType", "units": "Units",
    "record_count": "NumberOfRecords", "value_count": "NumberOfValues",
    "time_start": "TimeStart", "time_end": "TimeEnd", "is_integrable": "IsIntegrable",
    "encoding": "Encoding", "scale_factor": "ScaleFactor", "slope": "Slope",
    "minimum": "Minimum", "maximum": "Maximum",
}
ACAML_INJECTION = {
    "injection_id": "InjectionId", "sample_name": "SampleName",
    "sample_description": "SampleDescription", "sample_type": "SampleType",
    "acquisition_method": "AcqMethodName", "processing_method": "DaMethodName",
    "run_datetime": "InjectionAcqDateTime", "injector_position": "InjectorPosition",
    "vial_number": "VialNumber", "raw_data_filename": "RawDataFileName",
    "sequence_name": "SequenceName",
}
ACAML_SIGNAL = {
    "trace_id": "TraceID", "name": "Name", "channel_name": "ChannelName", "type": "Type",
    "description": "Description", "detector_name": "DetectorName",
}
DEVICE = {
    "name": "Name", "display_name": "DisplayName", "serial_number": "SerialNumber",
    "part_number": "PartNumber", "manufacturer": "Manufacturer", "vendor": "Vendor",
    "type": "Type", "technique": "Technique", "firmware_revision": "FirmwareRevision",
}
ACAML_MODULE = DEVICE | {
    "serial_number": "SerialNo", "part_number": "PartNo",
    "driver_version": "DriverVersion", "instance": "Instance",
}


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def children(node: ET.Element, name: str):
    return (child for child in node if local_name(child.tag) == name)


def descendants(node: ET.Element, name: str):
    return (child for child in node.iter() if local_name(child.tag) == name)


def text_of(node: ET.Element | None) -> str | None:
    if node is None or node.text is None:
        return None
    return node.text.strip() or None


def fields(node: ET.Element, names: dict[str, str]) -> dict:
    by_tag = {local_name(child.tag): text_of(child) for child in node}
    return {key: by_tag[tag] for key, tag in names.items() if by_tag.get(tag) is not None}


def attributes(node: ET.Element, names: dict[str, str]) -> dict:
    return {key: node.get(tag) for key, tag in names.items() if tag in node.attrib}


def numbers(record: dict, *, integers=(), decimals=()) -> None:
    for key in integers:
        if key in record:
            try:
                record[key] = int(record[key])
            except ValueError:
                continue
    for key in decimals:
        if key in record:
            try:
                value = float(record[key])
            except ValueError:
                continue
            if math.isfinite(value):
                record[key] = value


def extract_acmd(root: ET.Element, members: dict | None) -> dict:
    injections = []
    for node in descendants(root, "InjectionInfo"):
        injection = fields(node, ACMD_INJECTION)
        numbers(injection, integers=("sequence_line", "replicate"), decimals=("injection_volume",))
        signals = []
        for element in descendants(node, "Signal"):
            signal = fields(element, ACMD_SIGNAL)
            numbers(
                signal, integers=("record_count", "value_count"),
                decimals=("time_start", "time_end", "scale_factor", "slope", "minimum", "maximum"),
            )
            flag = signal.get("is_integrable", "").casefold()
            if flag in {"true", "false", "1", "0"}:
                signal["is_integrable"] = flag in {"true", "1"}
            paths = [text for container in children(element, "ExternalElementPaths")
                     for child in container.iter() if (text := text_of(child))]
            if paths:
                signal["data_paths"] = paths
            trace_id = signal.get("trace_id", "").strip("{}").casefold()
            if members and trace_id in members:
                signal["archive_members"] = members[trace_id]
            signals.append(signal)
        injection["signals"] = signals
        injections.append(injection)
    return {"injections": injections}


def extract_acaml(root: ET.Element) -> dict:
    data = {"injections": [], "signals": [], "instruments": []}
    document = next(descendants(root, "Doc"), None)
    if document is not None:
        info = fields(document, {"id": "DocID"})
        doc_info = next(children(document, "DocInfo"), None)
        if doc_info is not None:
            info.update(fields(doc_info, {
                "description": "Description", "created_by": "CreatedByUser",
                "created_at": "CreationDate", "client_name": "ClientName",
            }))
            app = next(children(doc_info, "AgilentApp"), None)
            if app is not None:
                info["application"] = fields(app, {"name": "Name", "version": "Version"})
        data["document"] = info

    for element in descendants(root, "InjectionMetaData"):
        injection = attributes(element, ACAML_INJECTION)
        injection.update(fields(element, {
            "replicate": "ReplicateNumber", "sample_amount": "SampleAmount",
            "sample_order": "SampleOrderNumber",
        }))
        numbers(injection, integers=("replicate", "sample_order"), decimals=("sample_amount",))
        data["injections"].append(injection)

    for element in descendants(root, "Signal"):
        signal = attributes(element, {"id": "id"})
        signal.update(fields(element, ACAML_SIGNAL))
        paths = [path for item in descendants(element, "DataItem")
                 for node in descendants(item, "Path") if (path := text_of(node))]
        if paths:
            signal["data_paths"] = paths
        data["signals"].append(signal)

    for element in descendants(root, "Instrument"):
        instrument = {"modules": []}
        instrument.update(attributes(element, {"id": "id"}))
        instrument.update(fields(element, DEVICE))
        for module in children(element, "Module"):
            instrument["modules"].append(
                attributes(module, {"id": "id"}) | fields(module, ACAML_MODULE)
            )
        data["instruments"].append(instrument)
    return data


def extract_fileset(root: ET.Element) -> dict:
    info = {"identifier": "Identifier", "identifier_algorithm": "IdentifierAlgorithm"}
    data = attributes(root, info)
    data["files"] = [
        attributes(node, {"path": "Path"} | info) | {
            "properties": [
                attributes(prop, {"name": "Name", "value": "Value"})
                for prop in descendants(node, "Property")
            ]
        }
        for node in descendants(root, "File")
    ]
    return data


def xml_tree(node: ET.Element) -> dict:
    result = {"tag": node.tag}
    if node.attrib:
        result["attributes"] = dict(node.attrib)
    if (text := text_of(node)) is not None:
        result["text"] = text
    if len(node):
        result["children"] = [xml_tree(child) for child in node]
    if node.tail and node.tail.strip():
        result["tail"] = node.tail.strip()
    return result


def read_xml(raw: bytes) -> ET.Element:
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        # Some older UTF-8 exports contain stray control bytes.
        original = raw.decode("utf-8-sig")
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", original)
        if cleaned == original:
            raise
        return ET.fromstring(cleaned)


def read_metadata(source: BinaryIO, *, members: dict | None = None) -> dict:
    root = read_xml(source.read())
    tag = local_name(root.tag)
    namespace = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else None
    warnings = []
    if tag == "ACMD":
        kind, data = "acmd", extract_acmd(root, members)
    elif tag == "ACAML":
        kind, data = "acaml", extract_acaml(root)
    elif tag == "Fileset":
        kind, data = "mfx", extract_fileset(root)
    elif tag == "SampleContainerInfo":
        kind = "scml"
        data = fields(root, {"active_container": "ActiveSampleContainer",
                             "active_location": "ActiveSampleLocation"})
        device = next(children(root, "ContainerDeviceInfo"), None)
        if device is not None:
            data["device"] = attributes(device, {"module_id": "ModuleId"}) | fields(device, DEVICE)
        decoded, warnings = expand_scml(root)
        data["embedded_documents"] = [
            label | {"content": xml_tree(document)} for label, document in decoded
        ]
    elif tag == "Types":
        kind = "content_types"
        data = {
            "defaults": [attributes(node, {"extension": "Extension", "content_type": "ContentType"})
                         for node in children(root, "Default")],
            "overrides": [attributes(node, {"part": "PartName", "content_type": "ContentType"})
                          for node in children(root, "Override")],
        }
    elif tag == "Relationships":
        kind = "relationships"
        data = {"relationships": [
            attributes(node, {"id": "Id", "type": "Type", "target": "Target", "mode": "TargetMode"})
            for node in children(root, "Relationship")
        ]}
    else:
        kind, data = "xml", {}
    return {
        "schema_version": 1, "format": kind, "root": tag, "namespace": namespace,
        "data": data, "warnings": warnings, "xml": xml_tree(root),
    }


def metadata_filenames(filename: str, mode: str) -> tuple[str, ...]:
    path = Path(filename)
    suffix = path.suffix.lower()
    stem = path.stem if suffix == ".xml" else f"{path.stem}_{suffix[1:]}"
    return tuple(stem + extension for extension in METADATA_FORMATS[mode])


def report_lines(value, indent=""):
    if isinstance(value, dict):
        for key, item in value.items():
            label = key.replace("_", " ")
            if isinstance(item, (dict, list)):
                yield f"{indent}{label}"
                yield from report_lines(item, indent + "  ")
            else:
                yield f"{indent}{label} = {item}"
    elif isinstance(value, list):
        for index, item in enumerate(value, start=1):
            if isinstance(item, (dict, list)):
                yield f"{indent}[{index}]"
                yield from report_lines(item, indent + "  ")
            else:
                yield f"{indent}- {item}"


def format_report(report: dict) -> str:
    title = {
        "mfx": "Fileset", "scml": "SampleContainerInfo", "content_types": "Content Types",
        "relationships": "Relationships", "xml": report["root"],
    }.get(report["format"], report["format"].upper())
    lines = [f"=== {title} XML ===", ""]
    lines.extend(report_lines(report["data"] or report["xml"]))
    for warning in report["warnings"]:
        lines.append(f"Warning: {warning}")
    return "\n".join(lines) + "\n"


def write_metadata(
    source: BinaryIO, targets: tuple[Path, ...], mode: str, *, members: dict | None = None
) -> None:
    report = read_metadata(source, members=members)
    for target, extension in zip(targets, METADATA_FORMATS[mode], strict=True):
        with target.open("w", encoding="utf-8", newline="\n") as output:
            if extension == ".json":
                json.dump(report, output, ensure_ascii=False, allow_nan=False, indent=2)
                output.write("\n")
            else:
                output.write(format_report(report))


def parse_xml(file_path: Path | str) -> str:
    with open(file_path, "rb") as source:
        return format_report(read_metadata(source))


def save_to_txt(content: str, output_path: Path | str) -> None:
    Path(output_path).write_text(content, encoding="utf-8")
