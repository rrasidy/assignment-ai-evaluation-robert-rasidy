"""Menjalankan seluruh proses evaluasi: original -> baseline -> kalibrasi -> optimized."""

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = [
    ["run_evaluation.py", "--variant", "original"],
    ["run_evaluation.py", "--variant", "baseline"],
    ["calibrate_threshold.py"],
    ["run_evaluation.py", "--variant", "optimized"],
]

FRESH = ["--fresh"] if "--fresh" in sys.argv else []  # ulangi dari nol, hasil lama ditimpa

for i, step in enumerate(STEPS):
    if i:
        print("\n(jeda 65 detik agar kuota per menit Gemini kembali penuh)", flush=True)
        time.sleep(65)
    code = subprocess.run([sys.executable, str(HERE / step[0]), *step[1:], *FRESH]).returncode
    if code:
        sys.exit(f"\nBerhenti di langkah: {' '.join(step)}. Perbaiki penyebab di atas lalu jalankan lagi (hasil yang sudah ada tidak diulang).")
print("\nSEMUA SELESAI. Hasil ada di evaluation/raw/.")
