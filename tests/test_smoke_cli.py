import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_subprocess_demo_scan(tmp_path):
    db = tmp_path / "smoke.db"
    p = subprocess.run([sys.executable, "-m", "travelbot", "--db", str(db), "scan", "--demo", "--quiet"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    out = json.loads(p.stdout[p.stdout.index("{"):])
    assert out["fares"] > 0 and out["errors"] == [] and db.exists()
