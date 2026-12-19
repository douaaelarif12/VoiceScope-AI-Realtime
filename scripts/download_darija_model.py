"""Download and convert the Darija Whisper model used by the Darija modes.

Source: ayb98top/my-moroccan-darija-whisper (Apache-2.0), Whisper small
fine-tuned on Moroccan Darija, pinned to one revision. The checkpoint is
converted to CTranslate2 int8 (about 240 MB) for faster-whisper.

Needs, once: pip install "transformers>=4.45,<5"  (only for the conversion).
Usage: python scripts/download_darija_model.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.transcription import DARIJA_REPO, DARIJA_REVISION, darija_model_available, darija_model_dir  # noqa: E402


def main():
    target = darija_model_dir()
    if darija_model_available():
        print(f"Already installed: {target}")
        return
    from ctranslate2.converters import TransformersConverter
    from huggingface_hub import snapshot_download
    from transformers import WhisperTokenizerFast

    with tempfile.TemporaryDirectory() as tmp:
        source = snapshot_download(DARIJA_REPO, revision=DARIJA_REVISION, local_dir=str(Path(tmp) / "hf"),
                                   allow_patterns=["*.json", "*.txt", "model.safetensors"])
        partial = target.with_name(target.name + ".partial")
        shutil.rmtree(partial, ignore_errors=True)
        TransformersConverter(source, copy_files=["tokenizer_config.json", "preprocessor_config.json"]).convert(
            str(partial), quantization="int8")
        WhisperTokenizerFast.from_pretrained(source).backend_tokenizer.save(str(partial / "tokenizer.json"))
        shutil.rmtree(target, ignore_errors=True)
        partial.rename(target)
    print(f"Installed: {target}")


if __name__ == "__main__":
    main()
