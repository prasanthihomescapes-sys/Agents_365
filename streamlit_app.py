"""Public fictional dashboard; managed adapters only."""
import runpy
import sys
from pathlib import Path
root=Path(__file__).resolve().parent / 'orchestrator'
if str(root) not in sys.path: sys.path.insert(0,str(root))
runpy.run_path(str(root / 'dashboard.py'),run_name='__main__')
