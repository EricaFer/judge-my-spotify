import os
import base64
import secrets
from urllib.parse import urlencode

import requests
from flask import Flask, redirect, request, session, url_for, jsonify, make_response
from dotenv import load_dotenv


load_dotenv()

CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
REDIRECT_URI = os.getenv("REDIRECT_URI")

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE = "https://api.spotify.com/v1"

# Minimal scope for judging taste later
DEFAULT_SCOPE = "user-top-read"


def create_app() -> Flask:
    app = Flask(__name__)
    # Use a secret for session; prefer env, fallback to ephemeral
    app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(16)

    @app.route("/")
    def index():
        access_token = session.get("access_token")
        redirect_ok = REDIRECT_URI.endswith("/callback")
        # Simple inline HTML to keep dependencies light for milestone 0
        body = [
            "<h1>Judge My Spotify</h1>",
        ]
        if not CLIENT_ID or not CLIENT_SECRET:
            body.append(
                "<p style='color:crimson;'>Missing CLIENT_ID or CLIENT_SECRET in .env</p>"
            )
        if not redirect_ok:
            body.append(
                f"<p style='color:darkorange;'>Recommended: set REDIRECT_URI to end with /callback. Current: {REDIRECT_URI}</p>"
            )

        if access_token:
            body.append("<p>Authenticated with Spotify.</p>")
            body.append("<p><a href='/me'>View profile</a> | <a href='/top'>Your top tracks/artists</a> | <a href='/logout'>Logout</a></p>")
        else:
            body.append("<a href='/login'><button>Log in with Spotify</button></a>")

        return make_response("\n".join(body))

    @app.route("/login")
    def login():
        if not CLIENT_ID:
            return "CLIENT_ID missing", 500

        state = secrets.token_urlsafe(16)
        session["oauth_state"] = state

        params = {
            "client_id": CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": DEFAULT_SCOPE,
            "state": state,
            "show_dialog": "false",
        }
        auth_url = f"{SPOTIFY_AUTH_URL}?{urlencode(params)}"
        return redirect(auth_url)

    @app.route("/callback")
    def callback():
        err = request.args.get("error")
        if err:
            return f"Spotify auth error: {err}", 400

        state = request.args.get("state")
        if not state or state != session.get("oauth_state"):
            return "State mismatch", 400

        code = request.args.get("code")
        if not code:
            return "Missing authorization code", 400

        if not CLIENT_ID or not CLIENT_SECRET:
            return "CLIENT_ID/CLIENT_SECRET not configured", 500

        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
        }

        # You can either use client_secret in body or Basic auth; we’ll send Basic
        basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

        token_res = requests.post(SPOTIFY_TOKEN_URL, data=data, headers=headers, timeout=30)
        if token_res.status_code != 200:
            return f"Token exchange failed: {token_res.status_code} {token_res.text}", 400

        payload = token_res.json()
        session["access_token"] = payload.get("access_token")
        session["refresh_token"] = payload.get("refresh_token")
        session["token_type"] = payload.get("token_type", "Bearer")
        session["scope"] = payload.get("scope", "")

        # Clean used state
        session.pop("oauth_state", None)

        return redirect(url_for("index"))

    @app.route("/logout")
    def logout():
        for k in ["access_token", "refresh_token", "token_type", "scope", "oauth_state"]:
            session.pop(k, None)
        return redirect(url_for("index"))

    def _auth_headers():
        token = session.get("access_token")
        if not token:
            return None
        return {"Authorization": f"Bearer {token}"}

    @app.route("/me")
    def me():
        headers = _auth_headers()
        if not headers:
            return redirect(url_for("index"))
        res = requests.get(f"{SPOTIFY_API_BASE}/me", headers=headers, timeout=30)
        return jsonify(res.json()), res.status_code

    @app.route("/top")
    def top():
        headers = _auth_headers()
        if not headers:
            return redirect(url_for("index"))
        # Minimal taste surface for later judging
        params = {"limit": 10, "time_range": "medium_term"}
        artists = requests.get(f"{SPOTIFY_API_BASE}/me/top/artists", headers=headers, params=params, timeout=30)
        tracks = requests.get(f"{SPOTIFY_API_BASE}/me/top/tracks", headers=headers, params=params, timeout=30)
        return jsonify({
            "artists": artists.json(),
            "tracks": tracks.json(),
        }), 200

    return app


app = create_app()

if __name__ == "__main__":
    # Default dev server on 127.0.0.1:5000 to match suggested redirect
    app.run(host="127.0.0.1", port=5000, debug=True)
