from pathlib import Path
import struct
import tempfile
import unittest

from netbench.ecn.pcap import inspect_capture
from tests.ecn.fixtures import capture, packet, write_capture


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

    def test_syn_retransmission_can_clear_ecn_flags_without_becoming_negotiated(self):
        for endian in ("<", ">"):
            write_capture(self.path, [packet(True, 0xc2), packet(True, 0xc2),
                                     packet(True, 2), packet(True, 2), packet(False, 0x12)], endian)
            result = inspect_capture(self.path)
            self.assertEqual(result["complete_handshakes"], 1)
            self.assertEqual(result["fallback"], 1)
            self.assertEqual(result["negotiated"], 0)
            self.assertEqual(result["disabled"], 0)

    def test_synack_retransmission_can_also_downgrade(self):
        write_capture(self.path, [packet(True, 0xc2), packet(False, 0x52), packet(False, 0x12)])
        result = inspect_capture(self.path)
        self.assertEqual(result["fallback"], 1)
        self.assertEqual(result["negotiated"], 0)

    def test_incomplete_fallback_and_unoffered_ecn_are_not_negotiation(self):
        write_capture(self.path, [packet(True, 0xc2), packet(True, 2)])
        result = inspect_capture(self.path)
        self.assertEqual(result["complete_handshakes"], 0)
        self.assertEqual(result["fallback"], 0)
        write_capture(self.path, [packet(True, 2), packet(False, 0x12)])
        result = inspect_capture(self.path)
        self.assertEqual(result["disabled"], 1)
        self.assertEqual(result["fallback"], 0)

    def test_unexpected_upgrades_and_unsupported_flags_still_reject(self):
        for packets in ([packet(True, 2), packet(True, 0xc2)],
                        [packet(True, 0xc2), packet(True, 0x42)],
                        [packet(True, 0xc2), packet(False, 0xd2)]):
            write_capture(self.path, packets)
            with self.assertRaises(ValueError):
                inspect_capture(self.path)

    def test_ecn_synack_after_plain_syn_retry_is_negotiated(self):
        for endian in ("<", ">"):
            write_capture(self.path, [packet(True, 0xc2), packet(True, 2),
                                     packet(False, 0x52), packet(False, 0x52)], endian)
            result = inspect_capture(self.path)
            self.assertEqual(result["flows"], 1)
            self.assertEqual(result["complete_handshakes"], 1)
            self.assertEqual(result["negotiated"], 1)
            self.assertEqual(result["fallback"], 0)
            self.assertEqual(result["disabled"], 0)

    def test_reused_port_with_new_sequence_is_a_separate_connection(self):
        for endian in ("<", ">"):
            write_capture(self.path, [packet(True, 0xc2), packet(False, 0x52),
                                     packet(True, 2, sequence=200),
                                     packet(False, 0x12, sequence=300, acknowledgment=201),
                                     packet(False, 0x52)], endian)
            result = inspect_capture(self.path)
            self.assertEqual(result["flows"], 2)
            self.assertEqual(result["complete_handshakes"], 2)
            self.assertEqual(result["negotiated"], 1)
            self.assertEqual(result["disabled"], 1)
            self.assertEqual(result["fallback"], 0)

    def test_new_sequence_does_not_inherit_previous_ecn_offer(self):
        write_capture(self.path, [packet(True, 0xc2), packet(True, 2, sequence=2),
                                 packet(False, 0x52, acknowledgment=3)])
        result = inspect_capture(self.path)
        self.assertEqual(result["flows"], 2)
        self.assertEqual(result["complete_handshakes"], 1)
        self.assertEqual(result["negotiated"], 0)
        self.assertEqual(result["fallback"], 0)
        self.assertEqual(result["disabled"], 0)

    def test_synack_acknowledgment_must_match_client_initial_sequence(self):
        write_capture(self.path, [packet(True, 0xc2), packet(False, 0x52, acknowledgment=3)])
        result = inspect_capture(self.path)
        self.assertEqual(result["flows"], 2)
        self.assertEqual(result["complete_handshakes"], 0)
        self.assertEqual(result["negotiated"], 0)

    def test_client_initial_sequence_wraparound(self):
        write_capture(self.path, [packet(True, 0xc2, sequence=0xffffffff),
                                 packet(False, 0x52, acknowledgment=0)])
        result = inspect_capture(self.path)
        self.assertEqual(result["flows"], 1)
        self.assertEqual(result["negotiated"], 1)

    def test_changed_server_sequence_is_not_a_synack_retransmission(self):
        write_capture(self.path, [packet(True, 0xc2), packet(False, 0x52),
                                 packet(False, 0x52, sequence=2)])
        with self.assertRaisesRegex(ValueError, "sequence"):
            inspect_capture(self.path)

    def test_data_without_handshake_remains_an_incomplete_flow(self):
        write_capture(self.path, [packet(False, 0x18, 2, data=True)])
        result = inspect_capture(self.path)
        self.assertEqual(result["flows"], 1)
        self.assertEqual(result["complete_handshakes"], 0)
        self.assertEqual(result["ect"], 1)

    def test_unrequested_synack_ecn_downgrade_is_not_a_disabled_control(self):
        write_capture(self.path, [packet(True, 2), packet(False, 0x52), packet(False, 0x12)])
        result = inspect_capture(self.path)
        self.assertEqual(result["complete_handshakes"], 1)
        self.assertEqual(result["negotiated"], 0)
        self.assertEqual(result["fallback"], 0)
        self.assertEqual(result["disabled"], 0)
