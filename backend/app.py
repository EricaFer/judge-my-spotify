import os
import base64
import secrets
import time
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
            body.append("<p><a href='/dashboard'>Dashboard</a> | <a href='/me'>Profile JSON</a> | <a href='/top-json'>Top JSON</a> | <a href='/refresh'>Refresh token</a> | <a href='/logout'>Logout</a></p>")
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
        # Track expiry to support refresh
        expires_in = payload.get("expires_in", 3600)
        session["expires_at"] = int(time.time()) + int(expires_in)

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

    def _needs_refresh():
        expires_at = session.get("expires_at")
        if not expires_at:
            return False
        # Refresh a minute early
        return time.time() > (expires_at - 60)

    def _refresh_access_token():
        refresh_token = session.get("refresh_token")
        if not refresh_token:
            return False
        basic = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
        headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        data = {"grant_type": "refresh_token", "refresh_token": refresh_token}
        res = requests.post(SPOTIFY_TOKEN_URL, data=data, headers=headers, timeout=30)
        if res.status_code != 200:
            return False
        payload = res.json()
        access_token = payload.get("access_token")
        if access_token:
            session["access_token"] = access_token
        # Spotify may or may not return a new refresh_token
        if payload.get("refresh_token"):
            session["refresh_token"] = payload.get("refresh_token")
        expires_in = payload.get("expires_in", 3600)
        session["expires_at"] = int(time.time()) + int(expires_in)
        return True

    def _ensure_token():
        headers = _auth_headers()
        if not headers:
            return False
        if _needs_refresh():
            return _refresh_access_token()
        return True

    @app.route("/me")
    def me():
        if not _ensure_token():
            return redirect(url_for("index"))
        res = requests.get(f"{SPOTIFY_API_BASE}/me", headers=_auth_headers(), timeout=30)
        return jsonify(res.json()), res.status_code

    def _fetch_top(time_range: str = "short_term", limit: int = 50):
        params = {"limit": limit, "time_range": time_range}
        headers = _auth_headers()
        tracks_res = requests.get(
            f"{SPOTIFY_API_BASE}/me/top/tracks", headers=headers, params=params, timeout=30
        )
        artists_res = requests.get(
            f"{SPOTIFY_API_BASE}/me/top/artists", headers=headers, params=params, timeout=30
        )
        return tracks_res.json(), artists_res.json()

    def _fetch_audio_features(track_ids):
        if not track_ids:
            return {}
        headers = _auth_headers()
        features = {}
        # Batch up to 100 per request
        for i in range(0, len(track_ids), 100):
            batch = track_ids[i : i + 100]
            params = {"ids": ",".join(batch)}
            res = requests.get(
                f"{SPOTIFY_API_BASE}/audio-features", headers=headers, params=params, timeout=30
            )
            if res.status_code == 200:
                data = res.json().get("audio_features", [])
                for item in data:
                    if item and item.get("id"):
                        features[item["id"]] = item
        return features

    @app.route("/top-json")
    def top_json():
        if not _ensure_token():
            return redirect(url_for("index"))
        tracks_json, artists_json = _fetch_top(time_range="short_term", limit=50)
        track_ids = [t.get("id") for t in tracks_json.get("items", []) if t.get("id")]
        features = _fetch_audio_features(track_ids)
        return jsonify({
            "tracks": tracks_json,
            "artists": artists_json,
            "audio_features": features,
        }), 200

    @app.route("/dashboard")
    def dashboard():
        if not _ensure_token():
            return redirect(url_for("index"))
        tracks_json, artists_json = _fetch_top(time_range="short_term", limit=50)
        tracks = tracks_json.get("items", [])
        artists = artists_json.get("items", [])
        track_ids = [t.get("id") for t in tracks if t.get("id")]
        features = _fetch_audio_features(track_ids)

        # Build simple HTML table
        rows = []
        for t in tracks:
            tid = t.get("id")
            feat = features.get(tid, {})
            name = t.get("name", "?")
            artist_names = ", ".join([a.get("name", "?") for a in t.get("artists", [])])
            danceability = feat.get("danceability", "")
            energy = feat.get("energy", "")
            valence = feat.get("valence", "")
            tempo = feat.get("tempo", "")
            rows.append(
                f"<tr><td>{name}</td><td>{artist_names}</td><td>{danceability}</td><td>{energy}</td><td>{valence}</td><td>{tempo}</td></tr>"
            )

        html = f"""
        <h2>Top Summary</h2>
        <p>Tracks: {len(tracks)} | Artists: {len(artists)}</p>
        <p><a href='/top-json'>View raw JSON</a> | <a href='/logout'>Logout</a></p>
        <table border='1' cellpadding='6' cellspacing='0'>
          <thead>
            <tr>
              <th>Track</th>
              <th>Artist</th>
              <th>Danceability</th>
              <th>Energy</th>
              <th>Valence</th>
              <th>Tempo</th>
            </tr>
          </thead>
          <tbody>
            {''.join(rows)}
          </tbody>
        </table>
        """
        return make_response(html)

    @app.route("/refresh")
    def refresh():
        if _refresh_access_token():
            return redirect(url_for("dashboard"))
        return "Failed to refresh token", 400

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
