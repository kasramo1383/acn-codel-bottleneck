from pathlib import Path
import struct
import tempfile
import unittest

from netbench.ecn.pcap import inspect_capture
from tests.ecn.fixtures import capture


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "trace.pcap"

    def test_classic_negotiation_ect_ce_and_feedback(self):
        for endian in ("<", ">"):
            capture(self.path, endian=endian, flows=3)
            result = inspect_capture(self.path)
            self.assertEqual(result["negotiated"], 3)
            self.assertEqual(result["complete_handshakes"], 3)
            for key in ("ect", "ce", "ece", "cwr"):
                self.assertGreater(result[key], 0)

    def test_off_and_nonmarking_controls(self):
        capture(self.path, enabled=False, marked=False)
        result = inspect_capture(self.path)
        self.assertEqual(result["disabled"], 1)
        self.assertEqual(result["negotiated"], 0)
        self.assertEqual(result["ce"], 0)
        capture(self.path, enabled=True, marked=False)
        result = inspect_capture(self.path)
        self.assertGreater(result["ect"], 0)
        self.assertEqual(result["ce"], 0)

    def test_malformed_and_truncated_files_rejected(self):
        capture(self.path)
        original = self.path.read_bytes()
        variants = [b"", b"pcapng", original[:24], original[:-1], original[:30],
                    original[:20] + struct.pack("<I", 113) + original[24:],
                    original[:32] + struct.pack("<I", 1048577) + original[36:]]
        for value in variants:
            self.path.write_bytes(value)
            with self.subTest(size=len(value)), self.assertRaises(ValueError):
                inspect_capture(self.path)
