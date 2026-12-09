import base64
import glob
import os
import tempfile
from io import BytesIO
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_file
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

app = Flask(__name__)
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100 MB
ALLOWED_HOSTS = {"instagram.com", "www.instagram.com"}


def valid_instagram_url(value: str) -> bool:
    try:
        parsed = urlparse(value.strip())
        return (
            parsed.scheme in {"http", "https"}
            and (parsed.hostname or "").lower() in ALLOWED_HOSTS
            and parsed.path.startswith(("/reel/", "/reels/", "/p/", "/tv/", "/share/"))
        )
    except (TypeError, ValueError):
        return False


def write_optional_cookies(folder: str):
    encoded = os.environ.get("IG_COOKIES_B64", "").strip()
    if not encoded:
        return None
    try:
        cookie_bytes = base64.b64decode(encoded, validate=True)
        cookie_path = os.path.join(folder, "cookies.txt")
        with open(cookie_path, "wb") as cookie_file:
            cookie_file.write(cookie_bytes)
        return cookie_path
    except Exception as exc:
        raise ValueError("IG_COOKIES_B64 is not valid Base64.") from exc


@app.get("/")
def api_info():
    return jsonify(
        name="Instagram Reel Downloader API",
        version="1.0.0",
        endpoints={
            "health": "GET /health",
            "download": "POST /api/v1/download",
        },
        download_request={"url": "https://www.instagram.com/reel/REEL_ID/"},
        download_response="MP4 file (application/octet-stream or video/mp4)",
    )


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.post("/api/v1/download")
def download():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Send a JSON object containing a 'url' field."), 400

    url = payload.get("url")
    if not isinstance(url, str) or not valid_instagram_url(url):
        return jsonify(error="Enter a valid public Instagram Reel, post, IGTV, or share URL."), 400

    try:
        with tempfile.TemporaryDirectory(prefix="reelsave_") as workdir:
            cookies_path = write_optional_cookies(workdir)
            output_template = os.path.join(workdir, "instagram_video.%(ext)s")
            options = {
                "outtmpl": output_template,
                "format": "best[ext=mp4]/best",
                "merge_output_format": "mp4",
                "max_filesize": MAX_FILE_SIZE,
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "retries": 2,
                "socket_timeout": 20,
            }
            if cookies_path:
                options["cookiefile"] = cookies_path

            with YoutubeDL(options) as ydl:
                ydl.download([url])

            candidates = [
                path for path in glob.glob(os.path.join(workdir, "instagram_video.*"))
                if os.path.isfile(path) and not path.endswith(".part")
            ]
            if not candidates:
                return jsonify(error="Instagram did not provide a downloadable video."), 422

            video_path = max(candidates, key=os.path.getsize)
            file_size = os.path.getsize(video_path)
            if file_size > MAX_FILE_SIZE:
                return jsonify(error="The video exceeds the 100 MB download limit."), 413

            with open(video_path, "rb") as video_file:
                video_data = BytesIO(video_file.read())

        video_data.seek(0)
        return send_file(
            video_data,
            mimetype="video/mp4",
            as_attachment=True,
            download_name="instagram-reel.mp4",
            max_age=0,
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 500
    except DownloadError:
        return jsonify(error="Download failed. The post may be unavailable, restricted, or unsupported."), 422
    except Exception:
        app.logger.exception("Unexpected download error")
        return jsonify(error="Something went wrong while downloading. Please try again later."), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
