"""Decode the XML blocks embedded in Agilent SCML documents."""

import base64
import gzip
import xml.etree.ElementTree as ET
from pathlib import Path


def decode_and_expand(xml_content_base64: str) -> str:
    payload = base64.b64decode("".join(xml_content_base64.split()), validate=True)
    return gzip.decompress(payload).decode("utf-8-sig")


def expand_scml(root: ET.Element):
    documents = []
    warnings = []
    for parent in list(root.iter()):
        for block in parent:
            if block.tag.rsplit("}", 1)[-1] != "XmlContent" or len(block):
                continue
            payload = (block.text or "").strip()
            if not payload:
                continue

            label = {key.lower(): parent.get(key) for key in ("Id", "Name") if key in parent.attrib}
            label["container"] = parent.tag.rsplit("}", 1)[-1]
            content_type = parent.get("ContentType")
            try:
                if payload.startswith("<"):
                    decoded = ET.fromstring(payload)
                elif content_type in (None, "GZipCompressedBase64Xml"):
                    decoded = ET.fromstring(decode_and_expand(payload))
                else:
                    raise ValueError(f"unsupported content type {content_type!r}")
            except (ValueError, EOFError, OSError, ET.ParseError) as error:
                warnings.append(f"{label.get('name', label['container'])}: {error}")
                continue

            documents.append((label, decoded))
            block.text = None
            block.append(decoded)
    return documents, warnings


def scml_to_xml(input_scml_path: str, output_xml_path: str | None = None) -> str:
    source = Path(input_scml_path)
    output = Path(output_xml_path) if output_xml_path else source.with_name(f"{source.stem}_scml.xml")
    tree = ET.parse(source)
    _, warnings = expand_scml(tree.getroot())
    if warnings:
        raise ValueError("; ".join(warnings))
    tree.write(output, encoding="utf-8", xml_declaration=True)
    return str(output)
