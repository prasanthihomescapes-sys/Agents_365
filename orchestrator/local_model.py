"""Shared local-only Ollama model guard for orchestrator entry points."""
import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "meeting-to-action" / "local_model.py"
_SPEC = importlib.util.spec_from_file_location("agents365_meeting_local_model", _PATH)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

CLOUD_MODEL_ERROR = _MODULE.CLOUD_MODEL_ERROR
require_local_model = _MODULE.require_local_model

__all__ = ["CLOUD_MODEL_ERROR", "require_local_model"]
