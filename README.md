# TranscribeMe 🎙️

A beautiful, responsive Flask web app that transcribes audio and video files into
text using **[faster-whisper](https://github.com/SYSTRAN/faster-whisper)** — a
fast, local reimplementation of OpenAI's Whisper speech-recognition model — with
Google sign-in, a free/Pro subscription model, and production-grade security.

## Features

- **Upload button _and_ drag-and-drop** — use whichever you like.
- **Smart transcription** — Whisper-class accuracy with automatic language detection.
- **Audio + video** — `mp3, wav, m4a, flac, ogg, oga, aac, wma, opus, webm, mp4`.
- **Automatic speaker labels** — when someone introduces themselves ("my name is
  Sarah", "I'm David"), their sentences are prefixed with the name in **bold**.
- **Word (.docx) export** — every transcript is written as a formatted Word document.
- **Google sign-in** — no passwords; we store only the user's name, email and Google ID.
- **Subscription model**
  - **Free:** 15 minutes of transcription per month, after a short advert.
  - **Pro (US$19.99/month):** unlimited transcription, no adverts — billed via **Paystack**.
- **7-day auto-cleanup** — uploads and transcripts are deleted automatically.
- **Local & offline transcription** — audio never leaves your server; no per-minute API cost.
- **No ffmpeg install needed** — decoding is handled by bundled PyAV libraries.

## Security

Built-in protections (see also the in-app hardening):

- **SQL injection:** all database access uses the SQLAlchemy ORM with parameterised
  queries — no raw SQL is ever constructed.
- **Brute-force / abuse:** Flask-Limiter rate-limits login, upload and billing
  endpoints; Google handles password security.
- **Privilege escalation / IDOR:** roles and subscription state are authoritative
  on the server and never trusted from the client; job status and downloads are
  checked against the owning user; CSRF protection, hardened session cookies
  (HttpOnly, SameSite, Secure in production), and strict security headers/CSP.
- **Payments:** no card data is stored; Paystack webhooks are HMAC-SHA512 verified;
  duplicate/concurrent subscription attempts are blocked.

## Requirements

- **Python 3.9+** (tested on 3.13). No separate FFmpeg install needed.

## Setup

```powershell
# 1. Create & activate a virtual environment (this repo uses ./virt)
python -m venv virt
virt\Scripts\activate            # Windows
# source virt/bin/activate       # macOS/Linux

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure secrets
copy .env.example .env           # then edit .env  (see table below)

# 4. Run
python run.py
```

Then open **http://127.0.0.1:5000**.

> The app runs without Google/Paystack keys, but sign-in and billing stay disabled
> until you fill them in. The first transcription downloads the Whisper model
> weights (~140 MB for `base`), cached locally thereafter.

## Configuration (`.env`)

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Flask session signing — set a long random value. |
| `BASE_URL` | Public URL, used to build OAuth/payment callbacks. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google OAuth (redirect URI: `{BASE_URL}/auth/callback`). |
| `PAYSTACK_SECRET_KEY` / `PAYSTACK_PUBLIC_KEY` | Paystack API keys. |
| `PAYSTACK_PLAN_CODE` | Monthly Plan code (`PLN_…`) created in the Paystack dashboard. |
| `PRO_PRICE_MINOR` / `PRO_CURRENCY` | Price in the smallest unit (1999 = $19.99) and currency. |
| `FREE_MONTHLY_SECONDS` | Free monthly allowance (default 900 = 15 min). |
| `WHISPER_MODEL` | `tiny`/`base`/`small`/`medium`/`large-v3`. |
| `PRODUCTION` / `SESSION_COOKIE_SECURE` | Set both `true` behind HTTPS. |
| `ADMIN_EMAILS` | Comma-separated emails granted the admin role. |

**Paystack webhook:** add `{BASE_URL}/billing/webhook` in your Paystack dashboard.

## Project structure

```
TRANSCRIBE_ME/
├── run.py                      # entry point — `python run.py`  (also: gunicorn "app:create_app()")
├── config.py                   # env-driven configuration
├── requirements.txt
├── .env.example                # copy to .env
├── HOSTING_GUIDE.docx          # step-by-step low-cost deployment guide
├── NOTICE.md                   # third-party license notices (Whisper is MIT)
├── app/
│   ├── __init__.py             # app factory: extensions, security headers, blueprints
│   ├── extensions.py           # db, login_manager, csrf, limiter, oauth
│   ├── models.py               # User + Transcript (only name/email/Google ID as PII)
│   ├── routes.py               # landing, account, ad gate, upload, status, download
│   ├── auth.py                 # Google OAuth login/logout
│   ├── billing.py              # Paystack subscribe/callback/webhook/cancel
│   ├── security.py             # decorators + single-use ad tokens
│   ├── transcriber.py          # faster-whisper engine + duration probe
│   ├── formatter.py            # speaker-name detection + .docx export
│   ├── jobs.py                 # background transcription jobs + ownership
│   ├── cleanup.py              # 7-day retention scheduler
│   ├── templates/index.html
│   └── static/{css,js,img}/
└── storage/
    ├── transcribeme.db         # SQLite (users + ownership records)
    ├── uploads/                # media (auto-deleted after 7 days)
    └── transcripts/            # .docx transcripts (auto-deleted after 7 days)
```

## Deployment

See **`HOSTING_GUIDE.docx`** in the project root for a full step-by-step guide to
hosting at minimum cost (Oracle Cloud Always-Free / low-cost VPS, Nginx, HTTPS,
Google + Paystack setup).

**Important:** run exactly **one** worker process with threads (e.g.
`gunicorn --workers 1 --threads 8 "app:create_app()"`). Transcription jobs and the
cleanup scheduler live in-process, so multiple workers would not share state. To
scale horizontally, move jobs to a shared queue (Redis + Celery/RQ) and point
`RATELIMIT_STORAGE_URI` at Redis.
