"""Run every gate; exit non-zero if any fails."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATES = ["test_tools.py", "test_sync.py", "test_links.py", "test_item_indexes.py", "test_queries.py", "test_conformance.py"]

failed = [g for g in GATES if subprocess.run([sys.executable, str(HERE / g), *sys.argv[1:]]).returncode]
print("FAILED: " + ", ".join(failed) if failed else "all gates passed")
sys.exit(1 if failed else 0)
