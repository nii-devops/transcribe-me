"""In-memory job registry for asynchronous transcription.

Each upload becomes a Job processed on a background thread; the frontend polls
/status/<job_id> until it is finished or errored. Jobs are owned by a user, and
that ownership is checked on every status/download request.
"""
import os
import threading
import time
import uuid

import config
from app import transcriber, formatter

# job_id -> job dict
_jobs = {}
_lock = threading.Lock()


def create_job(user_id, filename, audio_path, duration, flask_app):
    job_id = uuid.uuid4().hex
    with _lock:
        _jobs[job_id] = {
            "id": job_id,
            "user_id": user_id,
            "filename": filename,
            "audio_path": audio_path,
            "duration": duration,
            "status": "queued",
            "progress": 0,
            "result": None,
            "error": None,
            "created": time.time(),
        }
    thread = threading.Thread(target=_run, args=(job_id, flask_app), daemon=True)
    thread.start()
    return job_id


def get_job(job_id):
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def _update(job_id, **fields):
    with _lock:
        if job_id in _jobs:
            _jobs[job_id].update(fields)


def _refund_and_cleanup(flask_app, job):
    """On failure, refund reserved free-tier seconds and drop the ownership row."""
    from app.extensions import db
    from app.models import User, Transcript

    base = os.path.splitext(os.path.basename(job["audio_path"]))[0]
    docx_name = base + ".docx"
    with flask_app.app_context():
        user = db.session.get(User, job["user_id"])
        if user and not user.is_pro:
            user.free_seconds_used = max(0, user.free_seconds_used - int(job["duration"]))
        Transcript.query.filter_by(filename=docx_name).delete()
        db.session.commit()


def _run(job_id, flask_app):
    job = get_job(job_id)
    if not job:
        return

    _update(job_id, status="processing", progress=1)

    def on_progress(pct):
        _update(job_id, progress=pct)

    try:
        result = transcriber.transcribe(job["audio_path"], progress_cb=on_progress)

        lines = formatter.build_speaker_lines(result["text"])
        formatted_text = formatter.to_plain_text(lines)

        base = os.path.splitext(os.path.basename(job["audio_path"]))[0]
        docx_path = os.path.join(config.TRANSCRIPT_DIR, base + ".docx")

        mins = int(result["duration"] // 60)
        secs = int(result["duration"] % 60)
        conf = round(result["language_probability"] * 100)
        meta = (
            f"{job['filename']}  ·  {mins}:{secs:02d}  ·  "
            f"Language: {result['language'].upper()} ({conf}% confidence)"
        )
        formatter.write_docx(lines, docx_path, title="Transcript", meta=meta)

        _update(
            job_id,
            status="done",
            progress=100,
            result={
                "text": result["text"],
                "formatted_text": formatted_text,
                "lines": lines,
                "language": result["language"],
                "language_probability": result["language_probability"],
                "duration": result["duration"],
                "transcript_file": os.path.basename(docx_path),
            },
        )
    except Exception as exc:
        try:
            _refund_and_cleanup(flask_app, job)
        except Exception:
            pass
        _update(job_id, status="error", error=str(exc))
