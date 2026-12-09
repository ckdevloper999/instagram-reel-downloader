# Instagram Reel Downloader API

A Flask + yt-dlp HTTP API for downloading public Instagram video posts that you own or are authorized to save. This repository provides an API only; it does not include a user-facing website.

## Base URL

After deployment, use your Render service URL as the API base URL.

## Endpoints

### GET /

Returns API information and available endpoints as JSON.

### GET /health

Health check.

Example response:

```json
{"status":"ok"}
```

### POST /api/v1/download

Submit a JSON request containing an Instagram URL. A successful response is the MP4 file itself, not JSON.

Request:

```http
POST /api/v1/download
Content-Type: application/json

{
  "url": "https://www.instagram.com/reel/REEL_ID/"
}
```

Example with curl:

```bash
curl -X POST "https://YOUR-RENDER-SERVICE.onrender.com/api/v1/download" \
  -H "Content-Type: application/json" \
  -d '{"url":"https://www.instagram.com/reel/REEL_ID/"}' \
  --output instagram-reel.mp4
```

A successful request returns an MP4 attachment. Errors return JSON with an `error` field and an appropriate HTTP status code.

Accepted URL paths include `/reel/`, `/reels/`, `/p/`, `/tv/`, and `/share/`. Accepting a URL format does not guarantee Instagram will make that content downloadable. Private, restricted, deleted, or login-gated content may fail.

## Limits and configuration

- Maximum download size: 100 MB.
- Optional `IG_COOKIES_B64`: Base64-encoded Netscape-format cookies for content you are authorized to access. Keep this secret; never commit cookies to GitHub.
- The service does not bypass private-account restrictions or access controls.

## Local setup

```bash
git clone https://github.com/ckdevloper999/instagram-reel-downloader.git
cd instagram-reel-downloader
pip install -r requirements.txt
python app.py
```

The API listens on `http://127.0.0.1:5000` by default.

## Render deployment

Create a Python Web Service connected to this repository. Use:

- Build: `pip install -r requirements.txt`
- Start: `gunicorn app:app --workers 2 --threads 4 --timeout 180`

## Responsible use

Only download content you own or have permission to save. Respect creators' rights, privacy, Instagram's terms, and applicable laws.
