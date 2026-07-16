"""Automatic retention: delete uploads & transcripts older than RETENTION_DAYS."""
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler

import config

log = logging.getLogger("cleanup")


def _sweep_dir(directory, cutoff):
    removed = 0
    if not os.path.isdir(directory):
        return removed
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError as exc:
            log.warning("Could not delete %s: %s", path, exc)
    return removed


def purge_expired(flask_app):
    """Delete files older than the retention window and their ownership rows."""
    cutoff = time.time() - config.RETENTION_DAYS * 86400
    removed = _sweep_dir(config.UPLOAD_DIR, cutoff)
    removed += _sweep_dir(config.TRANSCRIPT_DIR, cutoff)

    # Drop ownership records for transcripts past their retention window.
    from app.extensions import db
    from app.models import Transcript

    with flask_app.app_context():
        old = datetime.now(timezone.utc) - timedelta(days=config.RETENTION_DAYS)
        deleted = Transcript.query.filter(Transcript.created_at < old).delete()
        db.session.commit()

    if removed or deleted:
        log.info("Retention sweep removed %d file(s), %d record(s).", removed, deleted)
    return removed


def start_scheduler(flask_app):
    """Run a retention sweep now and once every 6 hours thereafter."""
    purge_expired(flask_app)
    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(
        purge_expired, "interval", hours=6, id="retention-sweep", args=[flask_app]
    )
    scheduler.start()
    return scheduler
