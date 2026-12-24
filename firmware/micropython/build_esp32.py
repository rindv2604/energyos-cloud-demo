"""Run on the PC to avoid compiling the full application on the ESP32."""
from pathlib import Path
import subprocess

from mpy_cross import mpy_cross


def build():
    root = Path(__file__).resolve().parent
    out = root / "thonny"
    out.mkdir(exist_ok=True)
    version = subprocess.check_output([mpy_cross, "--version"], text=True)
    if "v1.29.0 " not in version:
        raise SystemExit("Use mpy-cross==1.29.0.post2 for this MicroPython v1.29.0 board")
    tmp = out / "energyos.mpy.tmp"
    subprocess.run([mpy_cross, "-o", str(tmp), "main.py"], cwd=root, check=True)
    (out / "rf1.bin").write_bytes((root / "rf1.bin").read_bytes())
    tmp.replace(out / "energyos.mpy")
    (out / "main.py").write_bytes(
        b"import gc\ngc.collect()\ngc.threshold(4096)\nimport energyos\n"
    )
    print("Built thonny/energyos.mpy , thonny/rf1.bin and thonny/main.py. Wi-Fi and MQTT credentials stay in config.py.")


if __name__ == "__main__":
    build()
