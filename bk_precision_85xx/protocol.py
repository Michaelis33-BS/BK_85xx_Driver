"""Native 8500-series 26-byte protocol; manual version 032218, pp. 46–69."""
from decimal import Decimal, ROUND_HALF_UP

PACKET_SIZE = 26
STATUS = {0x80: "Success", 0x90: "Bad checksum", 0xA0: "Invalid parameter",
          0xB0: "Unknown command", 0xC0: "Invalid command"}


class BKError(Exception):
    """Base driver error."""


class CommunicationError(BKError):
    """Timeout, serial I/O failure or invalid packet."""


class CommandError(BKError):
    """Instrument rejected a command; status is available as an integer."""
    def __init__(self, command, status):
        self.command, self.status = command, status
        super().__init__("Command 0x%02X: %s (0x%02X)" %
                         (command, STATUS.get(status, "Unknown status"), status))


def uint(value, size=1):
    """Encode an unsigned integer; refuse fractional/negative values."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 256**size:
        raise ValueError("Expected unsigned %d-byte integer" % size)
    return value.to_bytes(size, "little")


def scaled(value, scale, size=4):
    """Convert engineering units to integer counts, rounding half up."""
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number < 0:
            raise ValueError("Expected a finite nonnegative value")
        counts = int((number * scale).to_integral_value(rounding=ROUND_HALF_UP))
        return uint(counts, size)
    except (ArithmeticError, TypeError, ValueError) as exc:
        raise ValueError("Invalid or out-of-range engineering value: %r" % value) from exc


def unpack(data, offset=0, size=4):
    return int.from_bytes(data[offset:offset + size], "little")


def build_packet(address, command, payload=b""):
    """Zero-pad the payload and append the additive modulo-256 checksum."""
    if not isinstance(address, int) or isinstance(address, bool) or not 0 <= address <= 254:
        raise ValueError("Address must be 0 through 254")
    if not isinstance(payload, (bytes, bytearray)) or len(payload) > 22:
        raise ValueError("Payload must contain at most 22 bytes")
    packet = b"\xAA" + uint(address) + uint(command) + bytes(payload).ljust(22, b"\x00")
    return packet + bytes([sum(packet) & 0xFF])


def decode_packet(packet, address):
    """Check complete response framing, address and checksum before decoding."""
    if len(packet) != PACKET_SIZE:
        raise CommunicationError("Expected 26 response bytes; received %d" % len(packet))
    if packet[0] != 0xAA:
        raise CommunicationError("Invalid packet header")
    if packet[1] != address:
        raise CommunicationError("Unexpected response address 0x%02X" % packet[1])
    if sum(packet[:25]) & 0xFF != packet[-1]:
        raise CommunicationError("Invalid response checksum")
    return packet[2], packet[3:25]
