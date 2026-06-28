import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("TRACKER_CONFIG", str(ROOT / "config.yaml"))

from tracker.dashboard.app import *
