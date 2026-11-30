import struct
import unittest

import numpy as np

import live2
import stream


def record(room, stamp, seq):
    header = np.zeros(1, dtype=stream.HEADER)
    header["magic"] = b"ARI2"
    header["room"] = room
    header["node"] = 2
    header["bins"] = 2
    header["iq_bytes"] = 4
    header["packet_seq"] = seq
    header["timestamp_us"] = seq * 1000
    payload = header.tobytes() + bytes((1, 2, 3, 4))
    return struct.pack("<QIH", stamp, 0, len(payload)) + payload


class DeviceInputTest(unittest.TestCase):
    def test_interleaved_links_and_timeout_without_a_recording(self):
        second = 10**9
        data = record(1, second, 1) + record(2, second, 1) + record(1, 2 * second, 2)
        windows = live2.device_windows(["r1n2", "r2n2"], [(5 * second, data), (15 * second, b"")])
        time_s, active = next(windows)
        self.assertEqual(time_s, 5)
        self.assertEqual(len(active["r1n2"].t_us), 2)
        self.assertEqual(len(active["r2n2"].t_us), 1)
        self.assertEqual(next(windows), (15, {"r1n2": None, "r2n2": None}))
