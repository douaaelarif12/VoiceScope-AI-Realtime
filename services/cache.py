"""Local cache folder for downloaded model weights."""
import os
from pathlib import Path


def model_cache_dir():
    configured = os.getenv("VOICESCOPE_MODELS")
    if configured:
        return Path(configured)
    base = os.getenv("LOCALAPPDATA") or str(Path.home()/"AppData"/"Local")
    return Path(base)/"VoiceScope"/"models"
