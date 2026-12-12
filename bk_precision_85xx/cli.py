"""Read-only communication verification for real instruments."""
import argparse
from dataclasses import asdict
import json
import logging
import sys
import time

from .driver import BKPrecision85xx, SUPPORTED_MODELS
from .protocol import BKError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only B&K 8500-series communication test")
    parser.add_argument("port", nargs="?", help="COM3, /dev/ttyUSB0, etc.")
    parser.add_argument("--list-ports", action="store_true", help="List available serial ports")
    parser.add_argument("--baudrate", type=int, choices=[4800, 9600, 19200, 38400], default=38400)
    parser.add_argument("--address", type=lambda s: int(s, 0), default=0)
    parser.add_argument("--timeout", type=float, default=2.0)
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--settings", action="store_true", help="Also query configured limits and setpoints")
    parser.add_argument("--debug", action="store_true", help="Print transmitted/received packet hex")
    args = parser.parse_args(argv)
    if args.debug:
        logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(message)s")
    if args.list_ports:
        try:
            from serial.tools.list_ports import comports
            ports = list(comports())
        except (ImportError, OSError) as exc:
            print("Port discovery failed: %s" % exc, file=sys.stderr)
            return 1
        if not ports:
            print("No serial ports found.")
        for port in ports:
            print("%s  %s  [%s]" % (port.device, port.description, port.hwid))
        return 0
    if not args.port or args.samples < 1 or args.interval < 0:
        parser.error("port and valid sample count/interval are required")
    try:
        with BKPrecision85xx(args.port, args.baudrate, args.address, args.timeout) as load:
            info = load.identify()
            print("Identification:", json.dumps(asdict(info)))
            print("Firmware bytes (high, low):", info.firmware_bytes)
            if info.model not in SUPPORTED_MODELS:
                print("Unrecognized model string; verify this is a legacy 8500-series load.", file=sys.stderr)
            if args.settings:
                settings = {name: getattr(load, "get_" + name)() for name in
                            ("mode", "function", "max_voltage", "max_current", "max_power",
                             "current", "voltage", "power", "resistance", "battery_min_voltage",
                             "timer", "timer_enabled", "remote_sense", "trigger_source")}
                print("Settings:", json.dumps(settings, indent=2))
            for index in range(args.samples):
                measurement = load.measure()
                print(json.dumps(dict(asdict(measurement), operation_flags=measurement.operation_flags,
                                      demand_flags=measurement.demand_flags, faults=measurement.faults)))
                if index + 1 < args.samples:
                    time.sleep(args.interval)
        print("PASS: instrument returned valid response packets. No settings changed.")
        return 0
    except (BKError, OSError, ValueError) as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
