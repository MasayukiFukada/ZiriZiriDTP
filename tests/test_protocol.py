import binascii
import unittest

from ziriziri.protocol import (
    CHALLENGE,
    crc16_xmodem,
    pkt_challenge,
    pkt_density,
    pkt_hardware_info,
    pkt_print_event,
    pkt_print_line,
    pkt_response,
)


class TestProtocol(unittest.TestCase):
    def test_crc16_xmodem_standard_vector(self):
        self.assertEqual(crc16_xmodem(b"123456789"), 0x31C3)
        self.assertEqual(crc16_xmodem(b""), 0x0000)

    def test_pkt_hardware_info(self):
        pkt = pkt_hardware_info()
        self.assertEqual(len(pkt), 12)
        self.assertEqual(pkt, b"\x5a\x01" + b"\x00" * 10)

    def test_pkt_challenge(self):
        pkt = pkt_challenge()
        self.assertEqual(len(pkt), 12)
        self.assertEqual(pkt, b"\x5a\x0a" + CHALLENGE)

    def test_pkt_response(self):
        mac = "AA:BB:CC:DE:04:EF"
        pkt = pkt_response(mac)
        self.assertEqual(len(pkt), 12)
        self.assertEqual(pkt[:2], b"\x5a\x0b")
        expected_byte = (crc16_xmodem(b"\x00" + binascii.unhexlify("AABBCCDE04EF")) >> 8) & 0xFF
        self.assertEqual(pkt[2:], bytes([expected_byte]) * 10)

    def test_pkt_density_clamping(self):
        self.assertEqual(pkt_density(-1), b"\x5a\x0c\x00")
        self.assertEqual(pkt_density(0), b"\x5a\x0c\x00")
        self.assertEqual(pkt_density(3), b"\x5a\x0c\x03")
        self.assertEqual(pkt_density(7), b"\x5a\x0c\x07")
        self.assertEqual(pkt_density(99), b"\x5a\x0c\x07")

    def test_pkt_print_event(self):
        start = pkt_print_event(0x0102, end=False)
        self.assertEqual(start, b"\x5a\x04\x01\x02\x00\x00")
        finish = pkt_print_event(0x0102, end=True)
        self.assertEqual(finish, b"\x5a\x04\x01\x02\x01\x00")

    def test_pkt_print_line(self):
        payload = bytes(range(96))
        pkt = pkt_print_line(5, payload)
        self.assertEqual(len(pkt), 100)
        self.assertEqual(pkt[0], 0x55)
        self.assertEqual(int.from_bytes(pkt[1:3], "big"), 5)
        self.assertEqual(pkt[3:99], payload)
        self.assertEqual(pkt[99], 0x00)


if __name__ == "__main__":
    unittest.main()
