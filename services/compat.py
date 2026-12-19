"""Compatibility helpers for restricted Windows machines.

faster-whisper imports PyAV (``av``) at package import time, but only uses it to
decode audio *files*. VoiceScope always passes decoded NumPy arrays, so when
Windows Application Control (Smart App Control / WDAC) blocks PyAV's native DLL
we install a stub module and keep faster-whisper and its Silero VAD usable.
"""
import logging
import sys
import types

log = logging.getLogger("voicescope.compat")


def _blocked(*_args, **_kwargs):
    raise RuntimeError(
        "PyAV est bloqué sur ce poste ; VoiceScope transmet uniquement de l'audio déjà décodé."
    )


def ensure_av_importable():
    """Return True when the real PyAV is available, False when a stub was installed."""
    existing = sys.modules.get("av")
    if existing is not None:
        return not getattr(existing, "__voicescope_stub__", False)
    try:
        import av  # noqa: F401
        return True
    except ImportError as exc:
        stub = types.ModuleType("av")
        stub.__voicescope_stub__ = True
        stub.open = _blocked
        sys.modules["av"] = stub
        log.warning("PyAV indisponible (%s) ; module de remplacement installé pour faster-whisper.", exc)
        return False
