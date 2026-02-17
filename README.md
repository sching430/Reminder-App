# Email Reminder App (Auto Send)

A lightweight web app to save long reminders (quotes/scenarios) and send them automatically by email when due.

## Included now
- Web UI for creating reminders from iPhone/Mac browser.
- Long reminder body support.
- Automatic background scheduler (no manual trigger).
- SQLite storage.
- Seeded reminder with title: **Deep Thinking Beats Speed** (your full scenario text).
- Default timezone set to **Asia/Kuala_Lumpur**.

## Local run
1. Copy env:
   ```bash
   cp .env.example .env
   ```
2. Set SMTP password in `.env`:
   - `SMTP_PASS=...` (Gmail App Password)
3. Start:
   ```bash
   set -a; source .env; set +a
   python3 app.py
   ```
4. Open: `http://127.0.0.1:8080`

## Gmail setup (only thing you still need)
1. Turn on Google 2-Step Verification for `gnihckes@gmail.com`.
2. In Google Account, go to **Security** -> **App passwords**.
3. Create an app password (Mail / custom name).
4. Copy the 16-character password and set it as `SMTP_PASS`.

Use this app password only in env vars. Do not use your normal Gmail password.

## Deploy on Render (always-on)
This repo already includes `render.yaml`.

1. Push this folder to GitHub.
2. In Render, create new service from repo.
3. Render will detect `render.yaml`.
4. Set one secret env var in Render:
   - `SMTP_PASS` = your Gmail App Password
5. Deploy.

After deploy, reminders send automatically even when your phone/laptop is offline.

## Important note about free plans
Some free hosting plans can sleep after inactivity. If service sleeps, reminder may send late.
For reliable on-time reminders, use a non-sleeping paid plan.

## Files
- `app.py`: server, UI, DB, scheduler, SMTP sender.
- `.env.example`: config template.
- `render.yaml`: Render deployment config.
