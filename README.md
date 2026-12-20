<p align="center">
  <img src="docs/icon.png" width="128" alt="Zenith Verse black cat logo">
</p>

<h1 align="center">Zenith Verse</h1>

<p align="center"><b>Find stories that stay with you.</b><br>
An anime discovery website and native Android app: trending and airing anime, Hindi-dub availability,
anime news, reviews and your own watch list.</p>

<p align="center">
  <img alt="Website" src="https://img.shields.io/badge/Website-Flask%20%2B%20Python-111111?style=for-the-badge">
  <img alt="Android app" src="https://img.shields.io/badge/Android%20app-Flutter-111111?style=for-the-badge">
  <img alt="Light and dark" src="https://img.shields.io/badge/Light%20%2B%20Dark-mode-111111?style=for-the-badge">
</p>

<p align="center"><a href="../../releases/tag/app-latest"><b>Download the Android app (APK)</b></a> &nbsp;·&nbsp; <a href="https://zenithverse.pythonanywhere.com"><b>Open the website</b></a></p>

---

## What you get

| | |
|---|---|
| **Website** | Responsive on phones, tablets, laptops and TVs (portrait and landscape). Light and Dark mode. Installable as an app (PWA). |
| **Android app** | Real native screens and bottom navigation (not a WebView): Home, Anime, News, My List, Profile. |
| **Anime news** | Cards with thumbnails, each opening a full article page with cover, author, date, related stories and a back link. |
| **Discover** | Trending, top rated, airing schedule, coming soon, 10+ genres (including Isekai), filters, Hindi-dub tab. |
| **Your list** | Watching, Plan to Watch, Completed, Dropped. Reviews and ratings. Syncs between website and app. |
| **Accounts** | Username and password only (no email). Human check on sign-up, profiles, owner badge. |
| **Safe by design** | Adult content blocked, CSRF protection, rate limits, bot traps, hashed passwords, security headers. |

## Get the Android app

1. Open the **Actions** tab of this repository and choose **Build Android app (APK)**.
2. Tap **Run workflow** (or open the newest finished run).
3. Download **Zenith-Verse-APK** from the *Artifacts* section and install `app-arm64-v8a-release.apk`.

Details and build options: [`mobile/README.md`](mobile/README.md).

## Run the website

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python app.py            # http://127.0.0.1:5000
python create_owner.py   # creates the owner account
```

Hosting on PythonAnywhere (free plan), updates, environment variables and the APK steps are in [`DEPLOY.md`](DEPLOY.md).

## Project layout

```
app.py            the whole website + JSON API (Flask, SQLite)
mobile/           native Android app (Flutter) that uses /api/v1
.github/          workflow that builds the APK in the cloud
hindi_dubs.json   list of anime with a Hindi dub (edit any time)
DEPLOY.md         hosting, updates, APK guide
CHANGELOG.md      what changed in every build
```

## Optional settings

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Signs sessions and app tokens (set a strong one in production) |
| `ADMIN_USERS` | Usernames that can open `/admin` |
| `FEEDBACK_TO`, `SMTP_USER`, `SMTP_PASS` | Feedback form email |
| `INSTAGRAM_URL`, `YOUTUBE_URL`, `FACEBOOK_URL` | Social icons |
| `OMDB_API_KEY` | Real IMDb ratings (free key from omdbapi.com) |
| `ADSENSE_CLIENT`, `ADSENSE_SLOT` | Ads, once you own a domain |
| `ANDROID_PACKAGE`, `ANDROID_SHA256` | Hides the address bar if you wrap the site as an app |

## Before a public launch

- Use a strong `SECRET_KEY` and turn debug off; serve over HTTPS.
- Accounts have no email, so a lost password cannot be reset yet.
- User-submitted streaming links are unverified: only link to licensed services.
- Add moderation and backups as the community grows.

<p align="center"><sub>Made with care by the Zenith Verse team.</sub></p>
