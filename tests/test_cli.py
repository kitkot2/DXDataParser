import base64
import csv
import gzip
import io
import json
import os
import struct
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from conversion_progress import ConversionCancelled
from dxdataparser import convert_batch, main


def channel():
    header = bytearray(6144)
    header[:4] = b"\x03179"
    header[347:352] = b"\x02O\x00L\x00"
    struct.pack_into(">I", header, 264, 13)
    struct.pack_into(">2f", header, 282, 30000, 90000)
    struct.pack_into(">2d", header, 4724, 0.5, 2)
    return bytes(header) + struct.pack("<3d", 0, 1.5, -2)


def spectra():
    header = bytearray(4096)
    header[:4] = b"\x03131"
    header[347:352] = b"\x02O\x00L\x00"
    struct.pack_into(">I", header, 278, 2)
    struct.pack_into(">d", header, 3085, 4)
    records = [
        struct.pack("<4xi3H8x3d", 60000, 4800, 4840, 20, 0.25, -2, 0),
        struct.pack("<4xi3H8x3d", 120000, 4800, 4840, 20, 1.5, 3.125, -0.5),
    ]
    return bytes(header) + b"".join(records)


class ConversionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "output"

    def convert(self, *inputs, options=()):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            result = main(["convert", *map(str, inputs), "-o", str(self.output), *options])
        return result, errors.getvalue()

    def archive(self, path, entries):
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries.items():
                archive.writestr(name, data)
        return path

    def rows(self, path):
        with (self.output / path).open(newline="", encoding="utf-8") as file:
            return list(csv.reader(file))

    def report(self, path):
        return json.loads((self.output / path).read_text(encoding="utf-8"))

    def test_archive_legacy_csv_and_metadata(self):
        path = self.archive(self.root / "run.dx", {
            "detector.ch": channel(),
            "nested/spectrum.UV": spectra(),
            "[Content_Types].xml": b"<Types />",
            "ignored.IT": b"auxiliary",
        })
        result, errors = self.convert(path)
        self.assertEqual((result, errors), (0, ""))
        self.assertEqual(
            self.rows("run/detector.csv"), [["intensity"], ["0.5"], ["3.5"], ["-3.5"]]
        )
        self.assertEqual(
            self.rows("run/spectrum.csv"),
            [["240", "241", "242"], ["1", "-8", "0"], ["6", "12.5", "-2"]],
        )
        self.assertTrue((self.output / "run/[Content_Types].txt").is_file())
        self.assertEqual(self.report("run/[Content_Types].json")["format"], "content_types")
        self.assertFalse((self.output / "run/ignored.IT").exists())
        self.assertTrue(path.is_file())

    def test_standalone_signals_with_time(self):
        signal = self.root / "channel.CH"
        signal.write_bytes(channel())
        spectrum = self.root / "spec trum.uv"
        spectrum.write_bytes(spectra())
        self.assertEqual(self.convert(signal, spectrum, options=("--include-time",)), (0, ""))
        self.assertEqual(
            self.rows("channel.csv"),
            [["rt_min", "intensity"], ["0.5", "0.5"], ["1", "3.5"], ["1.5", "-3.5"]],
        )
        self.assertEqual(
            self.rows("spec trum.csv"),
            [["rt_min", "240", "241", "242"], ["1", "1", "-8", "0"], ["2", "6", "12.5", "-2"]],
        )

    def test_result_directory_preserves_metadata_and_companions(self):
        folder = self.root / "Sample data – run 1.sirslt"
        folder.mkdir()
        (folder / "test.mfx").write_bytes(b"<Fileset />")
        (folder / "test.rx").write_bytes(b"opaque result")
        encoded = base64.b64encode(gzip.compress(b"<Sample><Slot>A1</Slot></Sample>"))
        (folder / "test.scml").write_bytes(
            b"<SampleContainerInfo><XmlContent>" + encoded + b"</XmlContent></SampleContainerInfo>"
        )
        self.assertEqual(self.convert(folder), (0, ""))
        result = self.output / folder.name
        self.assertEqual((result / "test.rx").read_bytes(), b"opaque result")
        self.assertIn("Fileset XML", (result / "test_mfx.txt").read_text(encoding="utf-8"))
        self.assertIn("A1", (result / "test_scml.txt").read_text(encoding="utf-8"))

    def test_acmd_links_channels_to_archive_paths_and_csv(self):
        manifest = b"""<ACMD xmlns="urn:schemas-agilent-com:acmd20">
          <InjectionInfo>
            <SampleName>Example</SampleName><InjectionVolume>2.5</InjectionVolume>
            <Signals><Signal><TraceId>{DETECTOR}</TraceId><ChannelName>DAD1</ChannelName>
              <NumberOfRecords>3</NumberOfRecords><IsIntegrable>true</IsIntegrable>
            </Signal></Signals>
          </InjectionInfo>
        </ACMD>"""
        path = self.archive(self.root / "run.dx", {
            "injection.acmd": manifest, "nested/detector.CH": channel(), "detector.IT": b"aux",
        })
        self.assertEqual(self.convert(path, options=("--metadata", "json")), (0, ""))
        report = self.report("run/injection_acmd.json")
        self.assertEqual(report["schema_version"], 1)
        injection, = report["data"]["injections"]
        self.assertEqual(injection["sample_name"], "Example")
        self.assertEqual(injection["injection_volume"], 2.5)
        signal, = injection["signals"]
        self.assertEqual(signal["record_count"], 3)
        self.assertIs(signal["is_integrable"], True)
        self.assertEqual(signal["archive_members"], [
            {"path": "nested/detector.CH", "csv": "detector.csv"}, {"path": "detector.IT"},
        ])
        self.assertFalse((self.output / "run/injection_acmd.txt").exists())

    def test_acaml_handles_missing_fields_and_preserves_binary_references(self):
        file = self.root / "sample.acaml"
        file.write_bytes(b"""<ac:ACAML xmlns:ac="urn:schemas-agilent-com:acaml21">
          <ac:Doc><ac:DocID>doc-id</ac:DocID><ac:Content>
            <ac:InjectionMetaData SampleName="Sample" VialNumber="01" />
            <ac:Signal><ac:TraceID>detector</ac:TraceID><ac:BinaryData>
              <ac:DataItem><ac:Data><ac:Path>detector.CH</ac:Path></ac:Data></ac:DataItem>
            </ac:BinaryData></ac:Signal>
          </ac:Content></ac:Doc>
        </ac:ACAML>""")
        self.assertEqual(self.convert(file), (0, ""))
        report = self.report("sample_acaml.json")
        self.assertEqual(report["format"], "acaml")
        self.assertEqual(report["data"]["document"]["id"], "doc-id")
        self.assertEqual(report["data"]["injections"][0]["vial_number"], "01")
        self.assertEqual(report["data"]["signals"][0]["data_paths"], ["detector.CH"])
        self.assertEqual(report["xml"]["tag"], "{urn:schemas-agilent-com:acaml21}ACAML")

    def test_scml_preserves_good_embedded_document_when_another_is_invalid(self):
        file = self.root / "sample.scml"
        encoded = base64.b64encode(gzip.compress(b"<Slots><Slot>A1</Slot><Slot>A2</Slot></Slots>"))
        file.write_bytes(b"""<SampleContainerInfo><Catalog>
          <SampleContainer Name="good"><XmlContent>""" + encoded + b"""</XmlContent></SampleContainer>
          <SampleContainer Name="bad"><XmlContent>!!!</XmlContent></SampleContainer>
        </Catalog></SampleContainerInfo>""")
        self.assertEqual(self.convert(file), (0, ""))
        report = self.report("sample_scml.json")
        document, = report["data"]["embedded_documents"]
        self.assertEqual(document["name"], "good")
        self.assertEqual([slot["text"] for slot in document["content"]["children"]], ["A1", "A2"])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("bad", report["warnings"][0])

    def test_existing_text_report_blocks_the_whole_metadata_output(self):
        file = self.root / "sample.xml"
        file.write_bytes(b"<document />")
        self.output.mkdir()
        previous = self.output / "sample.txt"
        previous.write_text("existing output", encoding="utf-8")
        self.assertEqual(self.convert(file)[0], 1)
        self.assertEqual(previous.read_text(encoding="utf-8"), "existing output")
        self.assertFalse((self.output / "sample.json").exists())

    def test_full_mode_keeps_auxiliary_members(self):
        path = self.archive(self.root / "run.dx", {
            "detector.CH": channel(), "_rels/.rels": b"relationship", "raw.IT": b"auxiliary",
        })
        self.assertEqual(self.convert(path, options=("--mode", "full")), (0, ""))
        self.assertEqual((self.output / "run/.rels").read_bytes(), b"relationship")
        self.assertEqual((self.output / "run/raw.IT").read_bytes(), b"auxiliary")

    @unittest.skipUnless(os.name == "nt", "Windows reserves DOS device names")
    def test_windows_full_mode_keeps_auxiliary_members_with_reserved_names(self):
        path = self.archive(self.root / "run.dx", {
            "detector.CH": channel(), "AUX.IT": b"auxiliary",
        })
        self.assertEqual(self.convert(path, options=("--mode", "full")), (0, ""))
        self.assertEqual((self.output / "run/_AUX.IT").read_bytes(), b"auxiliary")

    def test_failed_archive_does_not_publish_partial_results(self):
        path = self.archive(self.root / "broken.dx", {
            "valid.CH": channel(), "broken.UV": spectra()[:-8],
        })
        status, errors = self.convert(path)
        self.assertEqual(status, 1)
        self.assertIn("broken.UV", errors)
        self.assertFalse((self.output / "broken").exists())
        self.assertEqual(list(self.output.iterdir()), [])

    def test_batch_reports_progress_inside_an_archive_and_cancels_cleanly(self):
        scans = 512
        data = spectra()
        header = bytearray(data[:4096])
        struct.pack_into(">I", header, 278, scans)
        path = self.archive(self.root / "run.dx", {
            "spectrum.UV": bytes(header) + data[4096:] * (scans // 2),
        })
        updates = []

        def report_progress(source, percent):
            self.assertEqual(source, path.resolve())
            updates.append(percent)

        def check_cancel():
            if updates and updates[-1] >= 50:
                raise ConversionCancelled

        options = {
            "mode": "clean", "include_time": False, "metadata_format": "both",
            "report": lambda _message, _is_error: None, "on_progress": report_progress,
        }
        with self.assertRaises(ConversionCancelled):
            convert_batch([path], self.output, check_cancel=check_cancel, **options)
        self.assertIn(25, updates)
        self.assertIn(50, updates)
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(list(self.output.iterdir()), [])

        updates.clear()
        counts = convert_batch([path], self.output, **options)
        self.assertEqual(counts["converted"], 1)
        self.assertIn(75, updates)
        self.assertEqual(updates[-1], 99)
        self.assertEqual(len(self.rows("run/spectrum.csv")), scans + 1)

    def test_invalid_xml_is_reported_and_batch_continues(self):
        good = self.root / "good.xml"
        bad = self.root / "bad.xml"
        good.write_bytes(b"<document />")
        bad.write_bytes(b"<document>")
        status, errors = self.convert(bad, good)
        self.assertEqual(status, 1)
        self.assertIn("bad.xml", errors)
        self.assertFalse((self.output / "bad.txt").exists())
        self.assertTrue((self.output / "good.txt").is_file())

    def test_existing_results_are_preserved(self):
        file = self.root / "sample.ch"
        file.write_bytes(channel())
        self.output.mkdir()
        previous = self.output / "sample.csv"
        previous.write_bytes(b"existing result")
        status, errors = self.convert(file)
        self.assertEqual(status, 1)
        self.assertIn("already exists", errors)
        self.assertEqual(previous.read_bytes(), b"existing result")

    def test_unrecognized_version_and_duplicate_outputs_are_reported(self):
        unsupported = self.root / "unsupported.ch"
        unsupported.write_bytes(b"\x03181" + channel()[4:])
        duplicate = self.archive(self.root / "duplicate.dx", {
            "a/detector.CH": channel(), "b/detector.ch": channel(),
        })
        status, errors = self.convert(unsupported, duplicate)
        self.assertEqual(status, 1)
        self.assertIn("Unsupported .CH format", errors)
        self.assertIn("Conflicting DX output", errors)

    def test_rejects_archive_path_traversal(self):
        path = self.archive(self.root / "run.dx", {"../escape.ch": channel()})
        status, errors = self.convert(path)
        self.assertEqual(status, 1)
        self.assertIn("Invalid DX member path", errors)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
