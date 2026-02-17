#!/usr/bin/env python3
import os
import sqlite3
import smtplib
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

DB_PATH = os.getenv("REMINDER_DB", "reminders.db")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8080"))
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "30"))
APP_TIMEZONE = os.getenv("APP_TIMEZONE", "Asia/Kuala_Lumpur")


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            send_at TEXT NOT NULL,
            recipient TEXT NOT NULL,
            sent_at TEXT,
            failed_at TEXT,
            fail_reason TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def smtp_settings() -> dict:
    return {
        "host": os.getenv("SMTP_HOST", ""),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASS", ""),
        "from_email": os.getenv("FROM_EMAIL", ""),
        "use_tls": os.getenv("SMTP_USE_TLS", "true").lower() == "true",
    }


def send_email(recipient: str, subject: str, body: str) -> None:
    cfg = smtp_settings()
    required = [cfg["host"], cfg["user"], cfg["password"], cfg["from_email"]]
    if not all(required):
        raise RuntimeError("SMTP settings are incomplete. Check .env values.")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from_email"]
    msg["To"] = recipient
    msg.set_content(body)

    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as smtp:
        if cfg["use_tls"]:
            smtp.starttls()
        smtp.login(cfg["user"], cfg["password"])
        smtp.send_message(msg)


def fetch_due_reminders(limit: int = 20) -> list:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, title, body, send_at, recipient
        FROM reminders
        WHERE sent_at IS NULL
          AND failed_at IS NULL
          AND send_at <= ?
        ORDER BY send_at ASC
        LIMIT ?
        """,
        (now_utc_iso(), limit),
    ).fetchall()
    conn.close()
    return rows


def mark_sent(reminder_id: int) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "UPDATE reminders SET sent_at = ? WHERE id = ?",
        (now_utc_iso(), reminder_id),
    )
    conn.commit()
    conn.close()


def mark_failed(reminder_id: int, reason: str) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "UPDATE reminders SET failed_at = ?, fail_reason = ? WHERE id = ?",
        (now_utc_iso(), reason[:400], reminder_id),
    )
    conn.commit()
    conn.close()


def scheduler_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        due = fetch_due_reminders()
        for row in due:
            try:
                send_email(row["recipient"], row["title"], row["body"])
                mark_sent(row["id"])
            except Exception as exc:  # noqa: BLE001
                mark_failed(row["id"], str(exc))
        stop_event.wait(POLL_SECONDS)


def parse_local_datetime(value: str) -> str:
    local_dt = datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=ZoneInfo(APP_TIMEZONE))
    return local_dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def html_page(content: str) -> bytes:
    return f"""<!doctype html>
<html>
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>Email Reminder Scheduler</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; background: #f7f7f6; color: #1f2937; }}
    h1 {{ margin-bottom: 0.25rem; }}
    .card {{ background: white; border: 1px solid #e5e7eb; border-radius: 12px; padding: 1rem; margin-bottom: 1rem; }}
    label {{ font-weight: 600; display: block; margin: 0.5rem 0 0.25rem; }}
    input, textarea {{ width: 100%; box-sizing: border-box; padding: 0.7rem; border: 1px solid #d1d5db; border-radius: 8px; }}
    textarea {{ min-height: 220px; }}
    button {{ margin-top: 0.8rem; background: #0f766e; color: white; border: 0; border-radius: 8px; padding: 0.7rem 1rem; cursor: pointer; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border-bottom: 1px solid #e5e7eb; text-align: left; padding: 0.6rem; vertical-align: top; }}
    .hint {{ color: #6b7280; font-size: 0.95rem; }}
    .ok {{ color: #047857; }}
    .bad {{ color: #b91c1c; }}
  </style>
</head>
<body>
{content}
</body>
</html>""".encode("utf-8")


def reminder_table_rows() -> str:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, title, recipient, send_at, sent_at, failed_at, fail_reason
        FROM reminders
        ORDER BY id DESC
        LIMIT 100
        """
    ).fetchall()
    conn.close()

    rendered = []
    for r in rows:
        status = "pending"
        if r["sent_at"]:
            status = f"<span class='ok'>sent at {r['sent_at']}</span>"
        if r["failed_at"]:
            status = f"<span class='bad'>failed at {r['failed_at']} ({r['fail_reason']})</span>"
        rendered.append(
            f"<tr><td>{r['id']}</td><td>{escape(r['title'])}</td><td>{escape(r['recipient'])}</td><td>{r['send_at']}</td><td>{status}</td></tr>"
        )

    return "\n".join(rendered) or "<tr><td colspan='5'>No reminders yet.</td></tr>"


def escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#x27;")
    )


def insert_reminder(title: str, body: str, send_at: str, recipient: str) -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        INSERT INTO reminders(title, body, send_at, recipient, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (title, body, send_at, recipient, now_utc_iso()),
    )
    conn.commit()
    conn.close()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")
            return

        query = parse_qs(parsed.query)
        flash = query.get("msg", [""])[0]
        banner = f"<p class='ok'>{escape(flash)}</p>" if flash else ""

        page = f"""
        <h1>Email Reminder Scheduler</h1>
        <p class='hint'>Create long reminders and let the server auto-send emails when due.</p>
        {banner}
        <div class='card'>
          <form method='post' action='/reminders'>
            <label>Title</label>
            <input name='title' required maxlength='180' placeholder='Deep Thinking Beats Speed' />

            <label>Recipient Email</label>
            <input name='recipient' type='email' required placeholder='you@example.com' />

            <label>Send At (local time)</label>
            <input name='send_at' type='datetime-local' required />

            <label>Reminder Body</label>
            <textarea name='body' required placeholder='Long quote or scenario...'></textarea>

            <button type='submit'>Save Reminder</button>
          </form>
        </div>

        <div class='card'>
          <h2>Recent Reminders</h2>
          <table>
            <tr><th>ID</th><th>Title</th><th>To</th><th>Send At (UTC)</th><th>Status</th></tr>
            {reminder_table_rows()}
          </table>
        </div>
        """
        payload = html_page(page)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/reminders":
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        data = parse_qs(raw)

        title = (data.get("title", [""])[0]).strip()
        recipient = (data.get("recipient", [""])[0]).strip()
        send_at_raw = (data.get("send_at", [""])[0]).strip()
        body = (data.get("body", [""])[0]).strip()

        if not title or not recipient or not send_at_raw or not body:
            self.redirect("/?msg=Missing+required+fields")
            return

        try:
            send_at_utc = parse_local_datetime(send_at_raw)
        except ValueError:
            self.redirect("/?msg=Invalid+date+format")
            return

        insert_reminder(title, body, send_at_utc, recipient)
        self.redirect("/?msg=Reminder+saved")

    def log_message(self, format: str, *args):
        return

    def redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()


def seed_default_reminder() -> None:
    body = """Scenario: Mental Impatience, Brain Fog, and Shallow Processing
1. Core Problem Summary

You are experiencing a mental processing issue, not an intelligence issue.

The main symptoms:

Zoning out during important conversations.

Feeling the urge to reply quickly.

Wanting instant answers while reading or listening.

Difficulty connecting ideas in real time.

Impatience when others talk slower than your internal thinking speed.

Mental fatigue and slow digestion of information.

This creates:

Shallow understanding

Weak memory retention

Poor conversational depth

Missed important details

Reduced professional presence

2. Root Causes (Deeper Analysis)
Cause 1: Dopamine Conditioning

Your brain is trained to:

Seek fast stimulation

Prefer instant answers

Avoid slow thinking

Common contributors:

Short-form content

Rapid scrolling

Gaming

Constant notifications

AI instant answers

Result:
Your brain becomes impatient with real-world thinking speed, which is slower.

Cause 2: Internal Speed Mismatch

Your internal thoughts move fast:

You want to jump to conclusions.

You want to ask questions early.

You assume what the other person will say.

But real conversations:

Move slower.

Require full listening.

Need context building.

This mismatch causes:

Mental frustration

Loss of focus

Premature replies

Cause 3: Cognitive Overload

Your life involves:

Work

Finance

AI learning

Fitness

Family responsibilities

Projects

Your brain is:

Constantly switching contexts

Rarely resting

Processing too many inputs

Result:

Brain fog

Slow comprehension

Reduced working memory

Cause 4: Anxiety or Social Discomfort

You mentioned it happens more when:

You are uncomfortable

You are unsure of the topic

You are talking to certain people

This triggers:

Mental tension

Desire to escape conversation quickly

Impulsive replies

3. The Real Underlying Issue

This is not about focus alone.

It is a discipline of mental pacing.

Your brain is trained for:

Speed

Stimulation

Reaction

But real growth requires:

Slowness

Depth

Processing

You are trying to run a marathon mind with a sprint-trained brain.

The Solution Framework

We divide this into 3 layers:

Immediate behavioral fix

Daily mental training

Lifestyle correction

Layer 1: Immediate Conversation Protocol

Use this during every conversation.

The 3-Step Listening Rule

When someone speaks:

Step 1 - Do not interrupt
Let them finish completely.

Step 2 - Mentally summarize
Ask yourself:

"What is the main point they just made?"

Step 3 - Delay response
Pause for 2-3 seconds before replying.

Emergency Reset Technique

If you zone out:

Say:

"Let me make sure I understand."

"So what you're saying is..."

Then paraphrase their point.

This:

Buys time

Forces understanding

Re-engages your brain

Layer 2: Daily Mental Training

Your brain must relearn slow thinking.

Exercise 1: Slow Reading Drill (10 minutes daily)

Read one article or page.

After each paragraph:

Stop.

Summarize it in your head.

No skipping.

Exercise 2: The 5-Second Rule in Conversations

Before replying:

Count silently: 1...2...3...

Then speak.

This:

Reduces impulsive replies

Improves clarity

Builds authority in speech

Exercise 3: Single-Task Practice

Once a day:

Do one task for 20 minutes.

No phone.

No switching tabs.

This rebuilds:

Attention span

Mental endurance

Layer 3: Lifestyle Corrections

Your brain state affects your cognition.

1. Dopamine Control

Reduce:

Short-form videos

Rapid scrolling

Constant notifications

Replace with:

Reading

Long-form content

Writing

2. Sleep and Recovery

Brain fog is often linked to:

Poor sleep

Mental fatigue

Overtraining (mental or physical)

Minimum:

7-8 hours sleep

Consistent sleep schedule

3. Physical Activity

You already run, which helps:

Brain oxygenation

Neurogenesis

Stress regulation

Keep this consistent.

4. The Core Mindset Shift

You must replace this belief:

Old belief:
"Fast thinking = smart thinking."

New belief:
"Deep thinking = powerful thinking."

Fast minds react.
Deep minds understand.

And in business, investing, and leadership:
Understanding beats speed.

5. Daily Reminder Statement (Full Version)

You can save this as your scenario reminder:

Slow down your mind.
Do not chase instant answers.
Listen fully before thinking of your reply.
Understand the whole picture before speaking.
Depth creates clarity.
Clarity creates power.

6. Expected Results (If Practiced Daily)

After 2-4 weeks:

Better listening ability

More structured replies

Reduced mental fatigue

Stronger professional presence

After 2-3 months:

Deeper thinking

Faster comprehension

More confident conversations
"""

    conn = sqlite3.connect(DB_PATH)
    exists = conn.execute(
        "SELECT 1 FROM reminders WHERE title = ? LIMIT 1",
        ("Deep Thinking Beats Speed",),
    ).fetchone()
    if not exists:
        conn.execute(
            """
            INSERT INTO reminders(title, body, send_at, recipient, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                "Deep Thinking Beats Speed",
                body,
                datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                os.getenv("SEED_RECIPIENT", os.getenv("TO_EMAIL_DEFAULT", "your@email.com")),
                now_utc_iso(),
            ),
        )
        conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    if os.getenv("SEED_DEFAULT", "true").lower() == "true":
        seed_default_reminder()

    stop = threading.Event()
    thread = threading.Thread(target=scheduler_loop, args=(stop,), daemon=True)
    thread.start()

    server = HTTPServer((HOST, PORT), Handler)
    print(f"Running on http://{HOST}:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
