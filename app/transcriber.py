"""Transcription engine backed by faster-whisper.

faster-whisper is a CTranslate2 reimplementation of OpenAI's Whisper model:
same accuracy, much faster, fully local/offline. Audio (and the audio track of
mp4 videos) is decoded via bundled PyAV libraries -- no separate ffmpeg needed.
"""
import threading

import config

_model = None
_model_lock = threading.Lock()


def _get_model():
    """Lazily load the Whisper model once and reuse it (thread-safe)."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                from faster_whisper import WhisperModel

                _model = WhisperModel(
                    config.WHISPER_MODEL,
                    device=config.WHISPER_DEVICE,
                    compute_type=config.WHISPER_COMPUTE_TYPE,
                )
    return _model


def probe_duration(audio_path):
    """Return media duration in seconds without transcribing (fast).

    Used to enforce the free-tier quota before spending compute. Uses PyAV,
    which decodes container metadata directly.
    """
    import av

    try:
        with av.open(audio_path) as container:
            if container.duration:
                return float(container.duration) / 1_000_000.0  # microseconds -> s
            # Fall back to the longest stream duration.
            best = 0.0
            for stream in container.streams:
                if stream.duration and stream.time_base:
                    best = max(best, float(stream.duration * stream.time_base))
            return best
    except Exception:
        return 0.0


def transcribe(audio_path, progress_cb=None):
    """Transcribe an audio/video file.

    Args:
        audio_path: Path to the media file.
        progress_cb: Optional callable(percent:int) invoked as segments stream in.

    Returns:
        dict with keys: text, language, language_probability, duration, segments.
    """
    model = _get_model()

    segments, info = model.transcribe(
        audio_path,
        beam_size=5,
        vad_filter=True,  # skip long silences for cleaner output
    )

    total = info.duration or 0
    collected = []
    for seg in segments:
        collected.append({
            "start": round(seg.start, 2),
            "end": round(seg.end, 2),
            "text": seg.text.strip(),
        })
        if progress_cb and total:
            pct = min(99, int((seg.end / total) * 100))
            progress_cb(pct)

    full_text = " ".join(s["text"] for s in collected).strip()

    return {
        "text": full_text,
        "language": info.language,
        "language_probability": round(info.language_probability, 3),
        "duration": round(total, 2),
        "segments": collected,
    }
