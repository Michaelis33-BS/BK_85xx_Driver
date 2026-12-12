import struct
import unittest
from bk_precision_85xx import BK85xx, CommunicationError, CommandError
from bk_precision_85xx.protocol import build_packet, decode_packet, scaled


def packet(cmd, payload=b"", address=0):
    # Independent fixture encoder, including checksum.
    head = struct.pack("BBB", 170, address, cmd) + payload
    head += b"\0" * (25 - len(head))
    return head + struct.pack("B", sum(head) % 256)


class FakeSerial:
    def __init__(self):
        self.writes = []
        self.responses = []
        self.closed = False
        self.short_write = False

    def write(self, data):
        self.writes.append(data)
        return len(data) - int(self.short_write)

    def read(self, count):
        assert count == 26
        return self.responses.pop(0)

    def close(self):
        self.closed = True


class DriverTest(unittest.TestCase):
    def setUp(self):
        self.serial = FakeSerial()
        self.load = BK85xx(transport=self.serial)

    def expect(self, command, method, args=(), sent=b"", response=None, expected=None):
        self.serial.responses.append(packet(0x12, b"\x80") if response is None else packet(command, response))
        result = method(*args)
        self.assertEqual(self.serial.writes[-1], packet(command, sent))
        self.assertEqual(result, expected)

    def test_manual_known_packet(self):
        self.assertEqual(build_packet(0, 0x20, b"\x01"), bytes.fromhex("aa 00 20 01") + bytes(21) + b"\xcb")
        self.assertEqual(packet(0x12, b"\x80")[-1], 0x3c)

    def test_control(self):
        self.expect(0x20, self.load.set_remote, (True,), b"\x01")
        self.expect(0x20, self.load.set_local, sent=b"\0")
        self.expect(0x21, self.load.input_on, sent=b"\x01")
        self.expect(0x21, self.load.input_off, sent=b"\0")
        self.expect(0x28, self.load.set_mode, ("CP",), b"\x02")
        self.expect(0x29, self.load.get_mode, response=b"\x02", expected="CW")
        self.expect(0x5D, self.load.set_function, ("TRAN",), b"\x02")
        self.expect(0x5E, self.load.get_function, response=b"\x04", expected="BATTERY")

    def test_all_scalar_commands(self):
        cases = [("max_voltage", 0x22, 1000), ("max_current", 0x24, 10000),
                 ("max_power", 0x26, 1000), ("current", 0x2a, 10000),
                 ("voltage", 0x2c, 1000), ("power", 0x2e, 1000),
                 ("resistance", 0x30, 1000), ("battery_min_voltage", 0x4e, 1000)]
        for name, cmd, scale in cases:
            value = 3.12
            raw = struct.pack("<I", round(value * scale))
            self.expect(cmd, getattr(self.load, "set_"+name), (value,), raw)
            self.expect(cmd+1, getattr(self.load, "get_"+name), response=raw, expected=value)

    def test_transients_and_lists(self):
        from bk_precision_85xx import Transient, ListStep
        for i, mode in enumerate(("CC", "CV", "CW", "CR")):
            scale = 10000 if i == 0 else 1000
            data = struct.pack("<IHIHB", 2*scale, 1000, 3*scale, 2000, 2)
            self.expect(0x32+i*2, self.load.set_transient, (mode, 2, .1, 3, .2, "TOGGLED"), data)
            self.expect(0x33+i*2, self.load.get_transient, (mode,), response=data,
                        expected=Transient(2, .1, 3, .2, "TOGGLED"))
            step = struct.pack("<HIH", 3, 2*scale, 10000)
            self.expect(0x40+i*2, self.load.set_list_step, (mode, 3, 2, 1), step)
            self.expect(0x41+i*2, self.load.get_list_step, (mode, 3), b"\x03\x00", step,
                        ListStep(3, 2, 1))

    def test_list_operations(self):
        self.expect(0x3A, self.load.set_list_mode, ("CR",), b"\x03")
        self.expect(0x3B, self.load.get_list_mode, response=b"\x03", expected="CR")
        self.expect(0x3C, self.load.set_list_repeat, (True,), b"\x01")
        self.expect(0x3D, self.load.get_list_repeat, response=b"\x01", expected=True)
        self.expect(0x3E, self.load.set_list_count, (258,), b"\x02\x01")
        self.expect(0x3F, self.load.get_list_count, response=b"\x02\x01", expected=258)
        self.expect(0x48, self.load.set_list_name, ("RUN",), b"RUN")
        self.expect(0x49, self.load.get_list_name, response=b"RUN", expected="RUN")
        self.expect(0x4A, self.load.set_list_partition, (8,), b"\x08")
        self.expect(0x4B, self.load.get_list_partition, response=b"\x08", expected=8)
        self.expect(0x4C, self.load.save_list, (8,), b"\x08")
        self.expect(0x4D, self.load.recall_list, (1,), b"\x01")

    def test_misc(self):
        self.expect(0x50, self.load.set_timer, (60000,), struct.pack("<H", 60000))
        self.expect(0x51, self.load.get_timer, response=struct.pack("<H", 60000), expected=60000)
        self.expect(0x52, self.load.set_timer_enabled, (True,), b"\x01")
        self.expect(0x53, self.load.get_timer_enabled, response=b"\x01", expected=True)
        self.expect(0x55, self.load.set_local_key_enabled, (True,), b"\x01")
        self.expect(0x56, self.load.set_remote_sense, (True,), b"\x01")
        self.expect(0x57, self.load.get_remote_sense, response=b"\x01", expected=True)
        self.expect(0x58, self.load.set_trigger_source, ("BUS",), b"\x02")
        self.expect(0x59, self.load.get_trigger_source, response=b"\x02", expected="BUS")
        self.expect(0x5A, self.load.trigger)
        self.expect(0x5B, self.load.save_settings, (25,), b"\x19")
        self.expect(0x5C, self.load.recall_settings, (25,), b"\x19")
        self.expect(0x6B, self.load.get_barcode_raw, response=b"123456789", expected=b"123456789")

    def test_measurement(self):
        self.serial.responses.append(packet(0x5F, struct.pack("<IIIBH", 30000, 12345, 37035, 0x0C, 0x144)))
        result = self.load.measure()
        self.assertEqual((result.voltage, result.current, result.power), (30, 1.2345, 37.035))
        self.assertTrue(result.input_on and result.remote)
        self.assertEqual(result.faults, ("over_current",))
        self.assertTrue(result.demand_flags["CW"])

    def test_identify(self):
        self.serial.responses.append(packet(0x6A, b"8500\0\x04\x01" + b"0123456789"))
        identity = self.load.identify()
        self.assertEqual((identity.model, identity.serial_number, identity.firmware_bytes), ("8500", "0123456789", (1, 4)))

    def test_status_errors(self):
        for status in (0x90, 0xA0, 0xB0, 0xC0):
            self.serial.responses.append(packet(0x12, bytes([status])))
            with self.assertRaises(CommandError) as cm:
                self.load.get_mode()
            self.assertEqual(cm.exception.status, status)
        self.expect(0x29, self.load.get_mode, response=b"\0", expected="CC")

    def test_transport_errors_block_followup(self):
        bad = [b"", b"\xaa" * 25, packet(0x29, b"\0")[:-1] + b"\0",
               packet(0x29, b"\0", address=1), packet(0x28, b"\0"),
               packet(0x12, b"\x80")]
        for response in bad:
            serial = FakeSerial()
            load = BK85xx(transport=serial)
            serial.responses.append(response)
            with self.assertRaises(CommunicationError):
                load.get_mode()
            with self.assertRaises(CommunicationError):
                load.get_mode()
            self.assertEqual(len(serial.writes), 1)

    def test_short_write(self):
        self.serial.short_write = True
        with self.assertRaises(CommunicationError):
            self.load.input_off()

    def test_validation_and_close(self):
        self.assertEqual(scaled("1.23455", 10000), struct.pack("<I", 12346))
        for value in (float("nan"), float("inf"), -1, 1e20):
            with self.assertRaises(ValueError):
                self.load.set_current(value)
        with self.assertRaises(ValueError):
            self.load.set_mode("OTHER")
        with self.assertRaises(ValueError):
            self.load.set_list_step("CC", 0, 1, 1)
        with self.assertRaises(ValueError):
            self.load.set_transient("CC", 1, 7, 2, 0.1)
        self.assertEqual(self.serial.writes, [])
        self.load.close()
        self.assertTrue(self.serial.closed)
        self.assertEqual(self.serial.writes, [])
