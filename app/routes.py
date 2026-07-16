"""Main HTTP routes: landing page, account state, ad gate, upload, results."""
import os

from flask import (
    Blueprint, jsonify, render_template, request,
    send_from_directory, abort, current_app,
)
from flask_login import current_user
from werkzeug.utils import secure_filename

import config
from app import jobs, transcriber
from app.extensions import db, limiter
from app.models import Transcript
from app.security import login_required_json, issue_ad_token, consume_ad_token

bp = Blueprint("main", __name__)


def _allowed(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in config.ALLOWED_EXTENSIONS
    )


@bp.route("/")
def index():
    return render_template(
        "index.html",
        max_mb=config.MAX_CONTENT_LENGTH // (1024 * 1024),
        retention_days=config.RETENTION_DAYS,
        formats=sorted(config.ALLOWED_EXTENSIONS),
        price=config.PRO_PRICE_DISPLAY,
        free_minutes=config.FREE_MONTHLY_SECONDS // 60,
        ad_seconds=config.AD_DURATION_SECONDS,
    )


@bp.route("/me")
def me():
    """Client-facing account state. All values are authoritative server-side."""
    if not current_user.is_authenticated:
        return jsonify(authenticated=False)

    is_pro = current_user.is_pro
    remaining = None if is_pro else current_user.free_seconds_remaining(
        config.FREE_MONTHLY_SECONDS
    )
    return jsonify(
        authenticated=True,
        name=current_user.name,
        email=current_user.email,
        is_pro=is_pro,
        is_admin=current_user.is_admin,
        plan="pro" if is_pro else "free",
        subscription_status=current_user.subscription_status,
        free_seconds_remaining=remaining,
        free_seconds_limit=config.FREE_MONTHLY_SECONDS,
        requires_ad=not is_pro,
    )


@bp.route("/ad/complete", methods=["POST"])
@login_required_json
@limiter.limit("30 per minute")
def ad_complete():
    """Called after the free user finishes watching the advert."""
    if current_user.is_pro:
        return jsonify(ad_token=None, skip=True)
    return jsonify(ad_token=issue_ad_token(current_user.id),
                   duration=config.AD_DURATION_SECONDS)


@bp.route("/upload", methods=["POST"])
@login_required_json
@limiter.limit("20 per hour")
def upload():
    if "file" not in request.files:
        return jsonify(error="No file part in the request."), 400
    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify(error="No file selected."), 400
    if not _allowed(file.filename):
        return jsonify(
            error="Unsupported format. Allowed: "
            + ", ".join(sorted(config.ALLOWED_EXTENSIONS))
        ), 400

    is_pro = current_user.is_pro

    # Free tier must present a valid, single-use ad token.
    if not is_pro:
        ad_token = request.form.get("ad_token", "")
        if not consume_ad_token(ad_token, current_user.id):
            return jsonify(
                error="Please watch the advert before transcribing.",
                ad_required=True,
            ), 403

    # Persist upload under a unique, collision-proof name.
    safe = secure_filename(file.filename) or "audio"
    unique = f"{os.urandom(8).hex()}_{safe}"
    dest = os.path.join(config.UPLOAD_DIR, unique)
    file.save(dest)

    duration = transcriber.probe_duration(dest)

    # Free-tier quota enforcement (server-side; never trust the client).
    if not is_pro:
        remaining = current_user.free_seconds_remaining(config.FREE_MONTHLY_SECONDS)
        if duration > remaining:
            os.remove(dest)
            mins = config.FREE_MONTHLY_SECONDS // 60
            return jsonify(
                error=(
                    f"This file is {int(duration // 60)}m {int(duration % 60)}s, "
                    f"but you have {int(remaining // 60)}m {int(remaining % 60)}s "
                    f"left of your {mins}-minute monthly free allowance. "
                    f"Upgrade to Pro for unlimited transcription."
                ),
                quota_exceeded=True,
            ), 402
        # Reserve the quota now to prevent parallel-upload bypass.
        current_user.free_seconds_used += int(duration)

    docx_name = os.path.splitext(unique)[0] + ".docx"
    db.session.add(Transcript(
        user_id=current_user.id,
        filename=docx_name,
        original_name=file.filename,
        duration_seconds=int(duration),
    ))
    db.session.commit()

    job_id = jobs.create_job(
        user_id=current_user.id,
        filename=file.filename,
        audio_path=dest,
        duration=duration,
        flask_app=current_app._get_current_object(),
    )
    return jsonify(job_id=job_id, filename=file.filename), 202


@bp.route("/status/<job_id>")
@login_required_json
def status(job_id):
    job = jobs.get_job(job_id)
    if not job:
        return jsonify(error="Unknown job id."), 404
    # Ownership check: prevent reading another user's job (IDOR / priv-esc).
    if job["user_id"] != current_user.id and not current_user.is_admin:
        return jsonify(error="Forbidden."), 403

    payload = {
        "id": job["id"],
        "filename": job["filename"],
        "status": job["status"],
        "progress": job["progress"],
    }
    if job["status"] == "done":
        payload["result"] = job["result"]
    elif job["status"] == "error":
        payload["error"] = job["error"]
    return jsonify(payload)


@bp.route("/download/<path:filename>")
@login_required_json
def download(filename):
    safe = secure_filename(filename)
    if not safe:
        abort(404)
    # Authorise against the ownership record before serving the file.
    record = Transcript.query.filter_by(filename=safe).first()
    if record is None or (
        record.user_id != current_user.id and not current_user.is_admin
    ):
        abort(404)
    if not os.path.isfile(os.path.join(config.TRANSCRIPT_DIR, safe)):
        abort(404)
    return send_from_directory(config.TRANSCRIPT_DIR, safe, as_attachment=True)


@bp.app_errorhandler(413)
def too_large(_):
    return jsonify(
        error=f"File too large. Maximum size is "
        f"{config.MAX_CONTENT_LENGTH // (1024 * 1024)} MB."
    ), 413
