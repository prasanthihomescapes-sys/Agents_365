# Entry point for Streamlit Community Cloud; only the fictional public demo is exposed.
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / "meeting-to-action"))
import public_demo
