"""Entry point for Streamlit Community Cloud: runs the Control Tower in self-contained demo mode."""
import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DEMO_MODE", "1")
runpy.run_path(str(ROOT / "dashboard" / "control_tower.py"), run_name="__main__")
