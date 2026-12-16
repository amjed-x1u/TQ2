"""Where the QR-Sim model files come from: the local model/ folder (default) or a Hugging Face model repo.

Set QTRUST_MODEL_REPO=<user>/<repo> to load from the Hub. The files are downloaded once and cached by
huggingface_hub; later runs use the cache, so the app still works offline after the first download.
The download is public (no token). Scoring is unchanged: the same two files are read either way.
"""
from qtrust import config


def resolve_model_files(version=None):
    """Return (model_path, meta_path) as local file paths. version "2" = graph-feature model (local files only)."""
    version = (version or config.MODEL_VERSION or "1").strip()
    if version == "2":
        return config.MODEL_V2_PATH, config.META_V2_PATH
    if version != "1":
        raise ValueError("QTRUST_MODEL_VERSION must be 1 or 2.")
    if not config.MODEL_REPO:
        return config.MODEL_PATH, config.META_PATH
    from huggingface_hub import hf_hub_download  # imported only when the Hub is used
    model_file, meta_file = config.MODEL_REPO_FILES
    model_path = hf_hub_download(repo_id=config.MODEL_REPO, filename=model_file, repo_type="model")
    meta_path = hf_hub_download(repo_id=config.MODEL_REPO, filename=meta_file, repo_type="model")
    return model_path, meta_path
