import os
import subprocess
import sys


def test_button_hint_appears_and_disappears():
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([sys.executable, os.path.join(here, "run_hints.py")], capture_output=True, text=True, timeout=180)
    assert "OK hints" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
