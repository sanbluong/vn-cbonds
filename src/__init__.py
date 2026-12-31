"""Vietnam corporate-bond data pipeline. Layers and paths: src/paths.py; entry point: run.py."""
import sys

# Print Vietnamese also when the output goes to a file or a pipe (Windows then defaults to cp1252)
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8")
