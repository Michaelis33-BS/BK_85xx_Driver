"""High-level engineering-unit API for legacy 8500-series loads."""
from dataclasses import dataclass
from threading import RLock
from typing import Tuple
import logging
import math

from .protocol import (BKError, CommunicationError, CommandError, build_packet,
                       decode_packet, scaled, uint, unpack)

LOG = logging.getLogger(__name__)
MODES = ("CC", "CV", "CW", "CR")
SCALES = (10000, 1000, 1000, 1000)
FUNCTIONS = ("FIXED", "SHORT", "TRANSIENT", "LIST", "BATTERY")
TRANSIENT_TYPES = ("CONTINUOUS", "PULSE", "TOGGLED")
TRIGGERS = ("IMMEDIATE", "EXTERNAL", "BUS")
SUPPORTED_MODELS = ("8500", "8502", "8510", "8512", "8514", "8518",
                    "8520", "8522", "8524", "8526")


def _enum(value, options):
    if isinstance(value, str):
        value = value.strip().upper()
        value = {"CP": "CW", "TRAN": "TRANSIENT", "TOGGLE": "TOGGLED"}.get(value, value)
        if value in options:
            return options.index(value)
    elif type(value) is int and 0 <= value < len(options):
        return value
    raise ValueError("Expected one of %s" % ", ".join(options))


def _enum_response(value, options):
    if value >= len(options):
        raise CommunicationError("Unknown enum response: %d" % value)
    return options[value]


def _bool(value):
    if type(value) is bool or (type(value) is int and value in (0, 1)):
        return bytes([int(value)])
    raise ValueError("Expected a bool or 0/1")


def _bool_response(value):
    if value not in (0, 1):
        raise CommunicationError("Invalid Boolean response: %d" % value)
    return bool(value)


def _bounded(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("Expected integer in [%d, %d]" % (lower, upper))
    return value


def _ascii(data):
    return data.decode("ascii", errors="replace").rstrip("\x00 ")


@dataclass(frozen=True)
class Identification:
    model: str
    serial_number: str
    firmware_raw: int

    @property
    def firmware_bytes(self) -> Tuple[int, int]:
        """High and low firmware bytes; the manual does not define display formatting."""
        return (self.firmware_raw >> 8, self.firmware_raw & 0xFF)


@dataclass(frozen=True)
class Measurement:
    voltage: float
    current: float
    power: float
    operation_state: int
    demand_state: int

    @property
    def input_on(self):
        return bool(self.operation_state & 0x08)

    @property
    def remote(self):
        return bool(self.operation_state & 0x04)

    @property
    def operation_flags(self):
        names = ("calculating_calibration", "waiting_for_trigger", "remote",
                 "input_on", "local_key_enabled", "remote_sense", "timer_enabled")
        return {name: bool(self.operation_state & (1 << i)) for i, name in enumerate(names)}

    @property
    def demand_flags(self):
        names = ("reverse_voltage", "over_voltage", "over_current", "over_power",
                 "over_temperature", "remote_sense_disconnected", "CC", "CV", "CW", "CR")
        return {name: bool(self.demand_state & (1 << i)) for i, name in enumerate(names)}

    @property
    def faults(self):
        return tuple(name for name, active in self.demand_flags.items()
                     if active and name not in MODES)


@dataclass(frozen=True)
class Transient:
    level_a: float
    time_a: float
    level_b: float
    time_b: float
    operation: str


@dataclass(frozen=True)
class ListStep:
    index: int
    value: float
    seconds: float


class BKPrecision85xx:
    """Serial/USB-VCP instrument driver. Opening and closing do not change load state.

    All voltages are V, currents A, power W, resistance ohms and times seconds.
    The instrument remains responsible for model limits; validate the connected
    source and configured load limits before enabling input. The class never
    retries a command automatically. After a malformed/partial reply or I/O
    failure, reopen the connection before issuing another command.
    """
    def __init__(self, port=None, baudrate=38400, address=0, timeout=2.0, *, transport=None):
        build_packet(address, 0)
        if baudrate not in (4800, 9600, 19200, 38400):
            raise ValueError("Unsupported baud rate")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be positive and finite")
        if transport is None and not port:
            raise ValueError("Serial port required")
        self.port, self.baudrate, self.address, self.timeout = port, baudrate, address, timeout
        self._serial = transport
        self._lock = RLock()
        self._desynced = False
        if transport is None:
            self.open()

    def open(self):
        """Open native serial connection (8N1, DTR and RTS asserted)."""
        with self._lock:
            if self._serial is not None:
                if self._desynced:
                    raise CommunicationError("Close the failed connection before reopening")
                return self
            try:
                import serial
            except ImportError as exc:
                raise BKError("Install pyserial (python -m pip install pyserial)") from exc
            ser = serial.Serial(port=None, baudrate=self.baudrate, bytesize=serial.EIGHTBITS,
                                parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
                                timeout=self.timeout, write_timeout=self.timeout,
                                xonxoff=False, rtscts=False, dsrdtr=False)
            ser.port = self.port
            ser.dtr = True
            ser.rts = True
            try:
                ser.open()
                ser.reset_input_buffer()
            except (OSError, serial.SerialException) as exc:
                ser.close()
                raise CommunicationError("Could not open %s: %s" % (self.port, exc)) from exc
            self._serial = ser
            self._desynced = False
            return self

    def close(self):
        """Release serial port only; does NOT turn input off or change remote state."""
        with self._lock:
            if self._serial is not None:
                ser, self._serial = self._serial, None
                ser.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def exchange(self, command, payload=b"", *, query=False):
        """Send a raw documented binary command and receive its 22-byte payload.

        Set query=True for data replies; otherwise require a success status.
        Raw calls can change settings. Calibration and address-changing commands
        are intentionally not exposed through the high-level API.
        """
        with self._lock:
            packet = build_packet(self.address, command, payload)
            if self._serial is None or self._desynced:
                raise CommunicationError("Connection closed or desynchronized; reconnect")
            try:
                LOG.debug("TX %s", packet.hex(" "))
                if self._serial.write(packet) != len(packet):
                    raise CommunicationError("Incomplete packet write")
                # pyserial read(n) waits for all n bytes or the configured timeout.
                response = self._serial.read(26)
                LOG.debug("RX %s", response.hex(" "))
                reply, data = decode_packet(response, self.address)
                if reply == 0x12:
                    if data[0] != 0x80:
                        raise CommandError(command, data[0])
                    if query:
                        raise CommunicationError("Received ACK instead of query data")
                elif not query or reply != command:
                    raise CommunicationError("Unexpected response command 0x%02X" % reply)
                return data
            except CommandError:
                raise
            except (OSError, CommunicationError) as exc:
                self._desynced = True
                raise CommunicationError(
                    "Exchange 0x%02X failed; state may be unknown; reconnect: %s" %
                    (command, exc)) from exc

    def _read(self, command, payload=b""):
        return self.exchange(command, payload, query=True)

    def _set_uint(self, command, value, scale=1, size=4):
        self.exchange(command, scaled(value, scale, size))

    def _get_uint(self, command, scale=1, size=4):
        value = unpack(self._read(command), 0, size)
        return value if scale == 1 else value / scale

    def identify(self):
        """Read model, serial number and raw little-endian firmware version."""
        data = self._read(0x6A)
        return Identification(_ascii(data[:5]), _ascii(data[7:17]), unpack(data, 5, 2))

    def get_barcode_raw(self):
        """Raw barcode payload; manual field offsets overlap, so no assumed parsing."""
        return self._read(0x6B)[:9]

    def set_remote(self, enabled=True):
        self.exchange(0x20, _bool(enabled))

    def set_local(self):
        self.set_remote(False)

    def set_input(self, enabled):
        self.exchange(0x21, _bool(enabled))

    def input_on(self):
        self.set_input(True)

    def input_off(self):
        self.set_input(False)

    def get_input(self):
        return self.measure().input_on

    def set_mode(self, mode):
        self.exchange(0x28, uint(_enum(mode, MODES)))

    def get_mode(self):
        return _enum_response(self._read(0x29)[0], MODES)

    def set_function(self, function):
        self.exchange(0x5D, uint(_enum(function, FUNCTIONS)))

    def get_function(self):
        return _enum_response(self._read(0x5E)[0], FUNCTIONS)

    def measure(self):
        """One instrument transaction obtains V/I/P plus both status registers."""
        data = self._read(0x5F)
        return Measurement(unpack(data, 0)/1000, unpack(data, 4)/10000,
                           unpack(data, 8)/1000, data[12], unpack(data, 13, 2))

    def measure_voltage(self):
        return self.measure().voltage

    def measure_current(self):
        return self.measure().current

    def measure_power(self):
        return self.measure().power

    def get_status(self):
        return self.measure()

    def set_transient(self, mode, level_a, time_a, level_b, time_b, operation="CONTINUOUS"):
        index = _enum(mode, MODES)
        scale = SCALES[index]
        payload = (scaled(level_a, scale) + scaled(time_a, 10000, 2) +
                   scaled(level_b, scale) + scaled(time_b, 10000, 2) +
                   uint(_enum(operation, TRANSIENT_TYPES)))
        self.exchange(0x32 + 2 * index, payload)

    def get_transient(self, mode):
        index = _enum(mode, MODES)
        data = self._read(0x33 + 2 * index)
        scale = SCALES[index]
        return Transient(unpack(data)/scale, unpack(data, 4, 2)/10000,
                         unpack(data, 6)/scale, unpack(data, 10, 2)/10000,
                         _enum_response(data[12], TRANSIENT_TYPES))

    def set_list_mode(self, mode):
        self.exchange(0x3A, uint(_enum(mode, MODES)))

    def get_list_mode(self):
        return _enum_response(self._read(0x3B)[0], MODES)

    def set_list_repeat(self, repeat):
        self.exchange(0x3C, _bool(repeat))

    def get_list_repeat(self):
        return _bool_response(self._read(0x3D)[0])

    def set_list_count(self, count):
        self.exchange(0x3E, uint(_bounded(count, 1, 1000), 2))

    def get_list_count(self):
        return self._get_uint(0x3F, size=2)

    def set_list_step(self, mode, index, value, seconds):
        mode_index = _enum(mode, MODES)
        step = uint(_bounded(index, 1, 1000), 2)
        payload = step + scaled(value, SCALES[mode_index]) + scaled(seconds, 10000, 2)
        self.exchange(0x40 + 2 * mode_index, payload)

    def get_list_step(self, mode, index):
        mode_index = _enum(mode, MODES)
        data = self._read(0x41 + 2 * mode_index, uint(_bounded(index, 1, 1000), 2))
        if unpack(data, 0, 2) != index:
            raise CommunicationError("Returned list index differs from requested index")
        return ListStep(index, unpack(data, 2)/SCALES[mode_index], unpack(data, 6, 2)/10000)

    def set_list_name(self, name):
        if not isinstance(name, str) or not 1 <= len(name) <= 10 or not all(32 <= ord(c) <= 126 for c in name):
            raise ValueError("List name must be 1–10 printable ASCII characters")
        self.exchange(0x48, name.encode("ascii"))

    def get_list_name(self):
        return _ascii(self._read(0x49)[:10])

    def set_list_partition(self, partitions):
        if type(partitions) is not int or partitions not in (1, 2, 4, 8):
            raise ValueError("List partitions must be 1, 2, 4 or 8")
        self.exchange(0x4A, uint(partitions))

    def get_list_partition(self):
        return self._read(0x4B)[0]

    def save_list(self, slot):
        self.exchange(0x4C, uint(_bounded(slot, 1, 8)))

    def recall_list(self, slot):
        self.exchange(0x4D, uint(_bounded(slot, 1, 8)))

    def set_timer(self, seconds):
        self.exchange(0x50, uint(_bounded(seconds, 1, 60000), 2))

    def get_timer(self):
        return self._get_uint(0x51, size=2)

    def set_timer_enabled(self, enabled):
        self.exchange(0x52, _bool(enabled))

    def get_timer_enabled(self):
        return _bool_response(self._read(0x53)[0])

    def set_local_key_enabled(self, enabled):
        self.exchange(0x55, _bool(enabled))

    def set_remote_sense(self, enabled):
        self.exchange(0x56, _bool(enabled))

    def get_remote_sense(self):
        return _bool_response(self._read(0x57)[0])

    def set_trigger_source(self, source):
        self.exchange(0x58, uint(_enum(source, TRIGGERS)))

    def get_trigger_source(self):
        return _enum_response(self._read(0x59)[0], TRIGGERS)

    def trigger(self):
        self.exchange(0x5A)

    def save_settings(self, slot):
        self.exchange(0x5B, uint(_bounded(slot, 1, 25)))

    def recall_settings(self, slot):
        self.exchange(0x5C, uint(_bounded(slot, 1, 25)))


    def set_max_voltage(self, value):
        """Set max voltage in V."""
        self._set_uint(0x22, value, 1000)

    def get_max_voltage(self):
        """Read configured max voltage in V."""
        return self._get_uint(0x23, 1000)

    def set_max_current(self, value):
        """Set max current in A."""
        self._set_uint(0x24, value, 10000)

    def get_max_current(self):
        """Read configured max current in A."""
        return self._get_uint(0x25, 10000)

    def set_max_power(self, value):
        """Set max power in W."""
        self._set_uint(0x26, value, 1000)

    def get_max_power(self):
        """Read configured max power in W."""
        return self._get_uint(0x27, 1000)

    def set_current(self, value):
        """Set current in A."""
        self._set_uint(0x2A, value, 10000)

    def get_current(self):
        """Read configured current in A."""
        return self._get_uint(0x2B, 10000)

    def set_voltage(self, value):
        """Set voltage in V."""
        self._set_uint(0x2C, value, 1000)

    def get_voltage(self):
        """Read configured voltage in V."""
        return self._get_uint(0x2D, 1000)

    def set_power(self, value):
        """Set power in W."""
        self._set_uint(0x2E, value, 1000)

    def get_power(self):
        """Read configured power in W."""
        return self._get_uint(0x2F, 1000)

    def set_resistance(self, value):
        """Set resistance in ohms."""
        self._set_uint(0x30, value, 1000)

    def get_resistance(self):
        """Read configured resistance in ohms."""
        return self._get_uint(0x31, 1000)

    def set_battery_min_voltage(self, value):
        """Set battery min voltage in V."""
        self._set_uint(0x4E, value, 1000)

    def get_battery_min_voltage(self):
        """Read configured battery min voltage in V."""
        return self._get_uint(0x4F, 1000)

    set_cc = set_current
    get_cc = get_current
    set_cv = set_voltage
    get_cv = get_voltage
    set_cw = set_power
    get_cw = get_power
    set_cp = set_power
    get_cp = get_power
    set_cr = set_resistance
    get_cr = get_resistance
    set_load = set_input
    get_load = get_input
    read_measurements = measure
    get_product_info = identify
