"""Conservative source/dependency revision for this trusted immutable process."""
from functools import lru_cache
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

@lru_cache(maxsize=1)
def build_identity():
    root=Path(__file__).resolve().parents[1]
    paths=[]
    for folder in ("orchestrator","meeting-to-action"):
        paths.extend(p for p in (root/folder).rglob("*")
                     if p.is_file() and (p.suffix in (".py",".sql") or p.name=="requirements.txt")
                     and not any(part in ("tests","tests_pg","__pycache__",".venv","venv") for part in p.relative_to(root).parts))
    paths.extend(p for p in (root/"requirements.txt",root/"streamlit_app.py") if p.is_file())
    hashes=[(str(p.relative_to(root)),hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(set(paths))]
    if not hashes:raise RuntimeError("Build source unavailable")
    dependencies=sorted((str(d.metadata.get("Name","")).lower(),d.version) for d in importlib.metadata.distributions())
    manifest=[sys.version_info[:3],hashes,dependencies]
    return hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
