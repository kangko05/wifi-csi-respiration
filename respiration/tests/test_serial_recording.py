import gzip
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import stream


def packet(seq):
    header = np.zeros(1, dtype=stream.HEADER)
    header["magic"] = b"ARI2"
    header["room"], header["node"] = 1, 2
    header["packet_seq"], header["timestamp_us"] = seq, seq * 10
    header["bins"], header["iq_bytes"] = 2, 4
    return header.tobytes() + struct.pack("bbbb", 1, 2, 3, 4)


class SerialRecordingTest(unittest.TestCase):
    def test_packet_crosses_rotation_and_final_partial_packet(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = b"noise" + packet(1) + packet(2)[:12]
            second = packet(2)[12:] + packet(3) + b"AR"
            (root / "stream_0000.bin").write_bytes(first)
            (root / "stream_0001.bin").write_bytes(second)
            (root / "index.tsv").write_text(f"10 0 0 {len(first)}\n20 1 0 {len(second)}\n")
            batches = list(stream.read(root))
            np.testing.assert_equal(np.concatenate([b.packet_seq for b in batches]), [1, 2, 3])
            np.testing.assert_equal(np.concatenate([b.host_ns for b in batches]), [10, 20, 20])

    def test_gzip_follow_reads_every_rotation_during_a_pause(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def chunk(n):
                data = packet(n)
                (root / f"chunk_{n}.ari.gz").write_bytes(
                    gzip.compress(struct.pack("<QIH", n, 0, len(data)) + data))
            chunk(1)
            reader = stream.read(root, follow=True)
            try:
                self.assertEqual(next(reader).packet_seq.tolist(), [1])
                chunk(2)
                chunk(3)
                self.assertEqual(next(reader).packet_seq.tolist(), [2])
                self.assertEqual(next(reader).packet_seq.tolist(), [3])
            finally:
                reader.close()

    def test_follow_retries_partial_index_and_short_data(self):
        with tempfile.TemporaryDirectory() as temp, patch("serial_recording.time.sleep"):
            root = Path(temp)
            data = packet(1) + packet(2)
            binary = root / "stream_0000.bin"
            binary.write_bytes(data[:40])
            index = root / "index.tsv"
            index.write_text("10 0")
            reader = stream.read(root, follow=True)
            try:
                self.assertIsNone(next(reader))
                index.write_text(f"10 0 0 {len(data)}\n")
                self.assertIsNone(next(reader))
                binary.write_bytes(data)
                self.assertEqual(next(reader).packet_seq.tolist(), [1])
            finally:
                reader.close()
