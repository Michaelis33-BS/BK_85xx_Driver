# B&K Precision 85xx Electronic Load Driver — v1.0.0

Author: Jeff Michaelis

Python 3.8 or newer • Windows and Linux • RS-232 via appropriate TTL converter or
USB virtual serial port • Native binary protocol • No PyVISA

## Supported instruments

Original 8500-series models described in the B&K Precision **8500 Series DC
Electronic Loads User Manual**, version 032218, pages 46–69:

8500, 8502, 8510, 8512, 8514, 8518, 8520, 8522, 8524, 8526.

This is not a SCPI driver. These instruments use fixed 26-byte binary packets.
Do not assume compatibility with newer 8500B-series models or other SCPI loads.

## Connection

Use the B&K IT-E132B USB-to-TTL adapter (or the correct electrically compatible
serial level-shifting interface). The instrument's rear DB9 is **TTL-level,
not conventional RS-232 voltage level**. Do not connect it directly to a
standard RS-232 port. Install the converter's OS driver if needed.
The USB adapter appears to software as a serial port.

| Setting | Value |
|---|---|
| Baud rate | 38400 default in this driver; configurable to 4800, 9600, 19200, 38400 |
| Data bits | 8 |
| Parity | None |
| Stop bits | 1 |
| Flow control | No hardware or software flow control |
| DTR/RTS | Both asserted as required by manual |
| Address | 0 default; configurable 0–254 |
| Read/write timeout | 2 seconds default, configurable |

Match the instrument's baud rate and address in its front-panel settings.
Example serial ports: `COM3` (Windows), `/dev/ttyUSB0` (Linux), or
`/dev/serial/by-id/...` (stable Linux device path when available).
On Linux ensure your account has access to the serial device (often the
`dialout` group; a new login may be required after a group change).

## Installation

From the directory containing the delivered wheel:

```sh
python3 -m pip install bk_precision_85xx-1.0.0-py3-none-any.whl
```

Windows: substitute `python` or `py -3` for `python3` if appropriate.
Do not install Python 3.8 specifically: Python 3.12 is supported by the
package's version requirement, as are later Python 3 versions where the
dependency is supported. No virtual environment is required by this package.
Your OS may restrict system Python installations; use an installation method
approved for that machine. The only runtime dependency is `pyserial>=3.5`.

From the unzipped source directory, alternatively:

```sh
python3 -m pip install .
```

## Hardware verification (read-only)

```sh
python3 -m bk_precision_85xx --list-ports
python3 -m bk_precision_85xx /dev/ttyUSB0
python3 -m bk_precision_85xx /dev/ttyUSB0 --baudrate 9600 --address 0 --settings --samples 10 --interval 0.5
python -m bk_precision_85xx COM3 --debug
```

The installed command `bk85xx-test` and included `test_bk_precision_85xx.py`
provide the same CLI. The utility reads identity, measurements and status,
with optional setpoints and limits. It never requests remote mode, changes
settings, triggers the load, or enables/disables load input. A successful
communication test does not establish that the load is electrically safe
or calibrated. Some firmware may reject particular read queries.

## Python API

```python
from bk_precision_85xx import BKPrecision85xx

with BKPrecision85xx("/dev/ttyUSB0", baudrate=38400, timeout=2.0) as load:
    info = load.identify()
    print(info.model, info.serial_number, info.firmware_bytes)
    reading = load.measure()
    print(reading.voltage, reading.current, reading.power)
    print(reading.input_on, reading.remote, reading.faults)
```

Example of explicitly configuring the load for a fixed constant-current test.
Choose limits appropriate to the actual source, instrument rating,
wiring, instrument operating-power envelope and low-voltage characteristics.
The sample config intentionally does not enable the load.

```python
with BKPrecision85xx("COM3") as load:
    load.set_remote(True)
    load.input_off()
    load.set_function("FIXED")
    load.set_max_voltage(30.0)
    load.set_max_current(1.0)
    load.set_max_power(30.0)
    load.set_mode("CC")
    load.set_current(0.1)
    print(load.get_current())
    # Only after verifying the connected source and limits:
    # load.input_on()
    # print(load.measure())
    # load.input_off()
    load.set_local()
```

**State behavior:** Opening, closing and exiting a context manager do not
change the instrument's settings or input state. A program that enables load
input must explicitly disable it before closing if desired. Handle exceptions
and physically verify load state after a communication failure. A computer
or cable failure can leave the load enabled; software cannot guarantee
shutdown. Use appropriate independent protections. Do not rely on the PC or
on context-manager cleanup as a hardware interlock.

### Commands and methods

All arguments and readback values are in engineering units (V, A, W, ohms,
seconds). Setpoint values are not measurements. Mode selection and setpoint
configuration are separate operations. Getters return the corresponding
instrument values, not cached settings.

| Purpose | Methods | Hex command(s) |
|---|---|---|
| Identification | identify(), get_product_info() | 6A |
| Barcode | get_barcode_raw() | 6B |
| Remote/local | set_remote(enabled), set_local() | 20 |
| Input enable | set_input(enabled), input_on(), input_off(), get_input() | 21, 5F |
| Voltage/current/power limits | set/get_max_voltage, set/get_max_current, set/get_max_power | 22–27 |
| Regulation mode | set_mode(mode), get_mode() | 28–29 |
| CC setpoint | set_current(value), get_current() / set_cc, get_cc | 2A–2B |
| CV setpoint | set_voltage(value), get_voltage() / set_cv, get_cv | 2C–2D |
| CW (CP) setpoint | set_power(value), get_power() / set_cw, get_cw, set_cp, get_cp | 2E–2F |
| CR setpoint | set_resistance(value), get_resistance() / set_cr, get_cr | 30–31 |
| Transient | set_transient(mode, level_a, time_a, level_b, time_b, operation), get_transient(mode) | 32–39 |
| List mode | set_list_mode(mode), get_list_mode() | 3A–3B |
| Repeat | set_list_repeat(bool), get_list_repeat() | 3C–3D |
| List count | set_list_count(count), get_list_count() | 3E–3F |
| List step | set_list_step(mode, index, value, seconds), get_list_step(mode, index) | 40–47 |
| List name | set_list_name(name), get_list_name() | 48–49 |
| List partition | set_list_partition(partitions), get_list_partition() | 4A–4B |
| Store/recall list | save_list(slot), recall_list(slot) | 4C–4D |
| Battery cutoff | set_battery_min_voltage(value), get_battery_min_voltage() | 4E–4F |
| Load-on timer | set_timer(seconds), get_timer() | 50–51 |
| Timer enable | set_timer_enabled(bool), get_timer_enabled() | 52–53 |
| Local key | set_local_key_enabled(bool) | 55 |
| Remote voltage sense | set_remote_sense(bool), get_remote_sense() | 56–57 |
| Trigger source | set_trigger_source(source), get_trigger_source() | 58–59 |
| Software trigger | trigger() | 5A |
| Store/recall settings | save_settings(slot), recall_settings(slot) | 5B–5C |
| Operating function | set_function(function), get_function() | 5D–5E |
| Measurements and status | measure(), read_measurements(), get_status(), measure_voltage(), measure_current(), measure_power() | 5F |
| Raw documented commands | exchange(command, payload=b"", query=False) | caller-supplied |

Enums: modes CC, CV, CW (CP alias), CR; functions FIXED, SHORT, TRANSIENT
(TRAN alias), LIST, BATTERY; transient operations CONTINUOUS, PULSE, TOGGLED;
trigger sources IMMEDIATE, EXTERNAL, BUS. Enum strings are case-insensitive.
The measured `Measurement` dataclass includes raw operation/demand registers,
decoded operation/demand dictionaries, input state, remote state and fault
names (reverse voltage, overvoltage, overcurrent, overpower, overtemperature,
or remote-sense terminal disconnected). These are current flags only,
not a historical event log. Regular queries do not clear them.

### Binary protocol details

| Field | Offset |
|---|---|
| Header AA | 0 |
| Address | 1 |
| Command | 2 |
| Data (zero-padded) | 3–24 |
| Sum of previous 25 bytes modulo 256 | 25 |

All multi-byte numeric fields are little-endian. Wire scales: voltage
1 mV/count; current 0.1 mA/count; power 1 mW/count; resistance 1 mΩ/count;
transient/list dwell 0.1 ms/count. Dwell fields are unsigned 16-bit
(maximum representable 6.5535 s). Load timer is whole seconds (1–60000).
List step indices 1–1000 are based on the manual's example; actual list
capacity depends on partition (1/2/4/8 partitions; 1000/500/250/120 steps).
Names 1–10 printable ASCII bytes. Settings slots 1–25; list slots 1–8,
subject to partition. Device-side quantization and permissible ranges can
be more restrictive than packet encodings. Driver validates numeric
representation but does not claim to enforce all model-specific electrical
limits. Firmware version is available as a raw integer and high/low bytes;
display formatting is not defined in the supplied manual.

Setters require an ACK (0x12/0x80); queries require the matching response
command. The driver checks framing, address, checksum, and response command.
Instrument rejection generates CommandError with command/status. Communication
errors generate CommunicationError. Malformed, short or timed-out responses
and write errors require close/reopen. No automatic retry of writes; a timed
out command may already have executed.

### Scope and intentional exclusions

- Calibration commands 0x60–0x69 are listed but not fully specified in the
  supplied manual; no high-level calibration functions.
- Address change 0x54 is not wrapped because the manual describes inconsistent
  field width/offsets and does not specify the acknowledgement address behavior.
  Set the address from the instrument panel instead.
- Barcode is exposed as raw bytes because the manual's field offsets overlap.
- Battery cutoff is configurable; accumulated amp-hour capacity is not
  exposed as a documented remote query in this manual.
- The raw exchange API is available for advanced use; it is not read-only.
  Do not use undocumented or calibration commands without verified protocol
  documentation.
- Tested with simulated instrument responses; no physical load or USB adapter
  was available. Firmware-specific behaviors are not yet hardware-verified.

## Offline tests

From the source directory, run:

```sh
python3 -m unittest discover -s tests -v
```

Tests do not require physical equipment or pyserial. They independently check
manual example packets, command encoding, scaling, bit flags, identity,
list/transient data, all command families, rejection statuses and invalid
responses. Use the real hardware CLI to verify transport and firmware
compatibility before controlling a connected source.
