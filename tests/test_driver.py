import asyncio
import unittest
from unittest.mock import patch

from ziriziri.driver import PrinterDriver


class FakeBleakClient:
    def __init__(self, target, timeout=10.0, script=None):
        self.target = target
        self.timeout = timeout
        self.is_connected = False
        self.writes = []
        self.notify_cb = None
        self.stop_notify_called = False
        self.disconnect_called = False
        self.script = script or []

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.disconnect()

    async def connect(self):
        self.is_connected = True

    async def disconnect(self):
        self.disconnect_called = True
        self.is_connected = False

    async def start_notify(self, uuid, cb):
        self.notify_cb = cb

    async def stop_notify(self, uuid):
        self.stop_notify_called = True

    async def write_gatt_char(self, uuid, data, response=False):
        raw = bytes(data)
        self.writes.append(raw)
        for item in self.script:
            if callable(item):
                res = item(self, raw)
                if asyncio.iscoroutine(res):
                    await res


class TestDriver(unittest.IsolatedAsyncioTestCase):
    async def test_on_notify_boundary_and_short_packets(self):
        driver = PrinterDriver(on_log=lambda _: None)
        driver._on_notify(0, bytearray())
        driver._on_notify(0, bytearray(b"\x5a"))
        driver._on_notify(0, bytearray(b"\x5a\x05\x00"))
        driver._on_notify(0, bytearray(b"\x5a\x02"))
        self.assertIsNone(driver.battery)
        self.assertTrue(driver.ctrl_queue.empty())

        # Minimum valid 3-byte 0x5a 0x02 packet updates battery
        driver._on_notify(0, bytearray(b"\x5a\x02\x32"))
        self.assertEqual(driver.battery, 50)

    async def test_get_status_updates_fields_immediately_on_notify(self):
        driver = PrinterDriver(on_log=lambda _: None)
        client_holder = []

        def on_write(client, raw):
            if raw.startswith(b"\x5a\x01") and client.notify_cb:
                # battery=70 (0x46), paper_out=0, overheat=0, fw=1.51 (0x01, 0x97 -> 1.151)
                client.notify_cb(0, bytearray(b"\x5a\x02\x46\x00\x00\x00\x00\x03\x01\x06\x23\x23"))

        def make_client(device, timeout=8.0):
            c = FakeBleakClient(device, timeout=timeout, script=[on_write])
            client_holder.append(c)
            return c

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=make_client),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            status = await driver.get_status()

        self.assertTrue(status["connected"])
        self.assertEqual(status["battery"], 70)
        self.assertEqual(status["version"], "1.06")
        self.assertFalse(status["paper_out"])
        self.assertFalse(status["overheat"])
        self.assertTrue(client_holder[0].stop_notify_called)

    async def test_print_chunks_empty_or_too_large(self):
        driver = PrinterDriver(on_log=lambda _: None)
        self.assertFalse(await driver.print_chunks([]))

        oversized = [bytes(96)] * 65536
        self.assertFalse(await driver.print_chunks(oversized, feed_after=0))

        # Boundary: exactly 65535 chunks should be accepted
        def on_write_boundary(client, raw):
            cb = client.notify_cb
            if raw.startswith(b"\x5a\x0a"):
                cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                cb(0, bytearray(b"\x5a\x0b\x01" + b"\x00" * 9))
            elif raw.startswith(b"\x55"):
                cb(0, bytearray(b"\x5a\x06\x00"))

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write_boundary])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            max_valid = [bytes(96)] * 65535
            self.assertTrue(await driver.print_chunks(max_valid, feed_after=0))

    async def test_print_chunks_success_with_lost_pause_and_single_cooling_pause(self):
        driver = PrinterDriver(on_log=lambda _: None)
        sent_line_nos = []
        pause_events = []
        lost_sent = False
        pause_sent = False

        def on_write(client, raw):
            nonlocal lost_sent, pause_sent
            cb = client.notify_cb
            if raw.startswith(b"\x5a\x0a"):
                cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                cb(0, bytearray(b"\x5a\x0b\x01" + b"\x00" * 9))
            elif raw.startswith(b"\x55"):
                line_no = int.from_bytes(raw[1:3], "big")
                sent_line_nos.append(line_no)
                if line_no == 2 and not lost_sent:
                    lost_sent = True
                    # Rewind back to line 0 (val - 1 = 0), crossing pause_chunk=2 again
                    cb(0, bytearray(b"\x5a\x05\x00\x01"))
                elif line_no == 3 and not pause_sent:
                    pause_sent = True
                    cb(0, bytearray(b"\x5a\x08\x00"))
                    # Schedule LOST after pause to resume from line 3
                    asyncio.get_running_loop().call_soon(cb, 0, bytearray(b"\x5a\x05\x00\x04"))
                elif line_no == 4 and pause_sent:
                    cb(0, bytearray(b"\x5a\x06\x00"))

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            ok = await driver.print_chunks(
                [bytes(96) for _ in range(5)],
                feed_after=0,
                pause_chunks=[{"chunk": 2, "finished_spots": "01〜02"}],
                pause_duration=0.1,
                on_pause=lambda info, dur: pause_events.append((info["chunk"], dur)),
            )

        self.assertTrue(ok)
        # Rewound at least once and finished line 4
        self.assertGreater(sent_line_nos.count(1), 1)
        self.assertIn(4, sent_line_nos)
        # Cooling pause at chunk 2 fired only once despite rewind
        self.assertEqual(len(pause_events), 1)

    async def test_print_chunks_lost_zero_clamp_and_paused_paper_out_and_done(self):
        driver = PrinterDriver(on_log=lambda _: None)
        sent_lines = []
        sent_lost_zero = False

        def on_write_lost_zero(client, raw):
            nonlocal sent_lost_zero
            cb = client.notify_cb
            if raw.startswith(b"\x5a\x0a"):
                cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                cb(0, bytearray(b"\x5a\x0b\x01" + b"\x00" * 9))
            elif raw.startswith(b"\x55"):
                line_no = int.from_bytes(raw[1:3], "big")
                sent_lines.append(line_no)
                if line_no == 0 and not sent_lost_zero:
                    sent_lost_zero = True
                    # val=0 should clamp cur_line to 0 (not -1)
                    cb(0, bytearray(b"\x5a\x05\x00\x00"))
                elif line_no == 1:
                    # Pause then complete directly via DONE
                    cb(0, bytearray(b"\x5a\x08\x00"))
                    asyncio.get_running_loop().call_soon(cb, 0, bytearray(b"\x5a\x06\x00"))

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write_lost_zero])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            ok = await driver.print_chunks([bytes(96), bytes(96)], feed_after=0)

        self.assertTrue(ok)
        self.assertGreaterEqual(min(sent_lines), 0)
        self.assertEqual(sent_lines.count(0), 2)

        # PAUSED state should abort immediately on paper_out notify
        def on_write_paused_paper_out(client, raw):
            cb = client.notify_cb
            if raw.startswith(b"\x5a\x0a"):
                cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                cb(0, bytearray(b"\x5a\x0b\x01" + b"\x00" * 9))
            elif raw.startswith(b"\x55"):
                cb(0, bytearray(b"\x5a\x08\x00"))
                asyncio.get_running_loop().call_soon(
                    cb, 0, bytearray(b"\x5a\x02\x50\x01\x00\x00\x00\x03\x01\x06")
                )

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write_paused_paper_out])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            ok_paper = await driver.print_chunks([bytes(96), bytes(96)], feed_after=0)

        self.assertFalse(ok_paper)
        self.assertTrue(driver.paper_out)

    async def test_print_chunks_fails_on_auth_failure(self):
        driver = PrinterDriver(on_log=lambda _: None)

        def on_write(client, raw):
            if raw.startswith(b"\x5a\x0a"):
                client.notify_cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                client.notify_cb(0, bytearray(b"\x5a\x0b\x00" + b"\x00" * 9))

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            ok = await driver.print_chunks([bytes(96)], feed_after=0)

        self.assertFalse(ok)

    async def test_print_chunks_fails_on_paper_out(self):
        driver = PrinterDriver(on_log=lambda _: None)

        def on_write(client, raw):
            if raw.startswith(b"\x5a\x01"):
                client.notify_cb(0, bytearray(b"\x5a\x02\x50\x01\x00\x00\x00\x03\x01\x06"))
            elif raw.startswith(b"\x5a\x0a"):
                client.notify_cb(0, bytearray(b"\x5a\x0a" + b"\x00" * 10))
            elif raw.startswith(b"\x5a\x0b"):
                client.notify_cb(0, bytearray(b"\x5a\x0b\x01" + b"\x00" * 9))

        orig_sleep = asyncio.sleep

        async def fast_sleep(_):
            await orig_sleep(0)

        with (
            patch("ziriziri.driver.BleakScanner.find_device_by_address", return_value=object()),
            patch("ziriziri.driver.BleakClient", side_effect=lambda t, timeout=12.0: FakeBleakClient(t, timeout, [on_write])),
            patch("ziriziri.driver.asyncio.sleep", side_effect=fast_sleep),
        ):
            ok = await driver.print_chunks([bytes(96)], feed_after=0)

        self.assertFalse(ok)
        self.assertTrue(driver.paper_out)

    async def test_lock_serializes_concurrent_calls(self):
        driver = PrinterDriver(on_log=lambda _: None)
        active = 0
        max_active = 0

        async def fake_find(mac, timeout=4.0):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.02)
            active -= 1
            return None

        with patch("ziriziri.driver.BleakScanner.find_device_by_address", side_effect=fake_find):
            await asyncio.gather(driver.get_status(), driver.get_status())

        self.assertEqual(max_active, 1)


if __name__ == "__main__":
    unittest.main()
