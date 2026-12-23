"""Reject cloud-tagged or remote Ollama model identifiers."""

CLOUD_MODEL_ERROR = "Cloud or remote Ollama model tags are not allowed. Use a local model tag."


def require_local_model(model):
    """Reject cloud-tagged or remote model identifiers so execution stays local."""
    tag = (model or "").strip()
    lowered = tag.lower()
    if not tag or "://" in tag or "/" in tag or lowered.startswith("cloud"):
        raise ValueError(CLOUD_MODEL_ERROR)
    for part in lowered.replace("/", ":").split(":"):
        if part == "cloud" or part.endswith("-cloud") or part.startswith("cloud-"):
            raise ValueError(CLOUD_MODEL_ERROR)
    return tag
