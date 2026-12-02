#!/usr/bin/env python3
"""Compile and exercise the actual heater controller without MCU hardware."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
target = Path(sys.argv[1]) / "src/main/target/MYBOXH743MINI" if len(sys.argv) > 1 else ROOT / "target/MYBOXH743MINI"
with tempfile.TemporaryDirectory(prefix="mybox-heater-test-") as tmp:
    output = str(Path(tmp) / "check-heater")
    subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                    "-I", str(target), str(ROOT / "tools/check_heater_control.c"), "-lm", "-o", output], check=True)
    subprocess.run([output], check=True)
