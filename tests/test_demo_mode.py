"""Demo mode needs a real database file, so it runs in a process of its own."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = """
from streamlit.testing.v1 import AppTest

def open_app():
    at = AppTest.from_file("streamlit_app.py", default_timeout=180).run()
    assert not at.exception and not at.error, (at.exception, at.error)
    return at

def metrics(at):
    return [(item.label, item.value) for item in at.metric]

first = metrics(open_app())
other = open_app()
next(b for b in other.button if "baseline" in b.label).click().run()
assert not other.exception and not other.error
assert metrics(other) != first, "a visitor should see their own run"
assert metrics(open_app()) == first, "new visitors should still see the preloaded scenario"
"""


def test_demo_ignores_stale_database_and_keeps_preloaded_view(tmp_path):
    (tmp_path / "supply_chain_demo.db").write_text("left over from an older version")
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    env.update(DEMO_MODE="1", TMPDIR=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600
    )
    assert result.returncode == 0, result.stderr[-3000:]
