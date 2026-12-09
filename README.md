Instagram Reel Downloader

A Python-powered Instagram Reel downloader built with Flask and yt-dlp.

Features

- Download Instagram Reels using a URL.
- Supports Instagram posts, Reels, and IGTV links.
- Responsive, mobile-friendly interface.
- Dark-themed user interface.
- Optional Instagram cookies configuration for authorized access.
- 100 MB download size limit.
- Health-check endpoint for deployment monitoring.
- Ready for deployment on Render.

Tech Stack

- Python
- Flask
- yt-dlp
- Gunicorn
- HTML and CSS

Local Installation

1. Clone the repository:
   
   git clone https://github.com/ckdevloper999/instagram-reel-downloader.git
cd instagram-reel-downloader

2. Install dependencies:
   
   pip install -r requirements.txt

3. Start the application:
   
   python app.py

4. Open:
   
   "http://127.0.0.1:5000"

Render Deployment

1. Push the project to GitHub.

2. Open "Render" (https://render.com/).

3. Create a new Web Service.

4. Connect this GitHub repository.

5. Select the Python runtime if prompted.

6. Use the build and start commands configured in "render.yaml", or set:
   
   Build Command
   
   pip install -r requirements.txt
   
   Start Command
   
   gunicorn app:app

7. Deploy.

Environment Variables

Optional:

- "IG_COOKIES_B64" — Base64-encoded Netscape-format cookies for accounts and content you are authorized to access.

Never commit cookies, passwords, or private credentials to GitHub.

Health Check

The application provides:

"/health"

Responsible Use

Use this project only to download content you own or have permission to download. Respect Instagram's terms, copyright, privacy, and applicable laws.

This project does not bypass private-account restrictions or access controls.

License

MIT License.
