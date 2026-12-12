"""Example: read data without changing remote or input state."""
import argparse
from bk_precision_85xx import BKPrecision85xx

parser = argparse.ArgumentParser()
parser.add_argument("port")
args = parser.parse_args()
with BKPrecision85xx(args.port) as load:
    print(load.identify())
    result = load.measure()
    print(f"{result.voltage:.3f} V, {result.current:.4f} A, {result.power:.3f} W")
    print("Input enabled:", result.input_on, "Faults:", result.faults)
