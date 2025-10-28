Dev Setup

Prereqs
- Python 3.10+
- A Spotify Developer app with a Redirect URI that exactly matches `REDIRECT_URI` in your `.env`.

Install
- Create and fill `.env` in repo root with:
  - `CLIENT_ID=...`
  - `CLIENT_SECRET=...`
  - `REDIRECT_URI=http://127.0.0.1:5000/callback`
  - Optional: `FLASK_SECRET_KEY=long_random_string`
- Create a venv and install deps:
  - `python -m venv .venv`
  - `./.venv/Scripts/activate` (Windows) or `source .venv/bin/activate` (macOS/Linux)
  - `pip install -r requirements.txt`

Run
- `python backend/app.py`
- Open `http://127.0.0.1:5000` and click “Log in with Spotify”.

Notes
- The app uses `user-top-read` scope. You can add more scopes later as needed.
- If you see a redirect mismatch on login, update the Redirect URI in the Spotify Dev Dashboard to exactly match `REDIRECT_URI`.
