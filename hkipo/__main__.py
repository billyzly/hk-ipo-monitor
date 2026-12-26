"""Repository-root entry point. The standalone skill uses the same implementation."""
import runpy
import sys
from pathlib import Path

scripts = Path(__file__).resolve().parents[1] / "hk-ipo-monitor" / "scripts"
sys.path.insert(0, str(scripts))
runpy.run_path(str(scripts / "monitor.py"), run_name="__main__")
