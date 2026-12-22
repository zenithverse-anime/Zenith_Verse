# Putting Zenith Verse online for free (no laptop needed)

This guide has three parts: **1. free hosting**, **2. a domain**, **3. ads**.
Do part 1 first. Parts 2 and 3 only matter once people are visiting.

---
## 1. Free hosting on PythonAnywhere

Why this host: the site keeps its data in a small database file plus uploaded avatars. PythonAnywhere's free plan
keeps files on disk, so accounts, reviews and avatars survive. It also lets the site call AniList
(`.anilist.co` is on its free-plan allowlist). Many other free hosts (e.g. Render's free web service) wipe local files
whenever the app goes to sleep, which would delete every account.

1. Make a free "Beginner" account at pythonanywhere.com. Your site address will be `YOURNAME.pythonanywhere.com`.
2. **Files** tab, upload `Zenith_Verse_Python_Build_5.zip`. Open a **Bash console** and run:
   ```bash
   unzip Zenith_Verse_Python_Build_5.zip
   cd Zenith_Verse
   python3 -m venv ~/venv
   source ~/venv/bin/activate
   pip install -r requirements.txt
   ```
3. **Web** tab, *Add a new web app*, *Manual configuration*, pick a Python version (3.10 or newer).
   * Source code: `/home/YOURNAME/Zenith_Verse`
   * Virtualenv: `/home/YOURNAME/venv`
   * Turn on **Force HTTPS**.
4. Click the WSGI configuration file link, delete what is in it, and paste (change `YOURNAME`):
   ```python
   import sys, os
   path = "/home/YOURNAME/Zenith_Verse"
   if path not in sys.path:
       sys.path.insert(0, path)
   # optional settings go here, for example:
   # os.environ["CONTACT_EMAIL"] = "you@example.com"
   from wsgi import application
   ```
5. Press the green **Reload** button and open `https://YOURNAME.pythonanywhere.com`.

Good to know
* PythonAnywhere asks you to press a button on the Web tab every so often to keep a free app running (they email a reminder first).
* Free accounts have a daily CPU allowance. The app caches AniList answers for 10 minutes to stay well inside it.
* Updating: upload the new zip, unzip over the old folder (your `zenith_verse.db` and `static/uploads` stay), press Reload.
* Back up `zenith_verse.db` now and then (Files tab, download).
* `/healthz` returns `ok` if you want a free uptime monitor to watch the site.

---
## 2. A domain

I can't register a domain for you, and "free domain" has a catch:

* **Free subdomain, ready now:** `YOURNAME.pythonanywhere.com` (part 1).
* **Free community subdomains** (for example is-a.dev, eu.org and similar programmes) exist, but they are subdomains you
  apply for by hand, rules differ and they can be withdrawn. They also need hosting that supports custom domains, which, as far as I know,
  PythonAnywhere does only on paid plans.
* **Google AdSense will not approve a site on a free platform subdomain.** AdSense needs a domain you own or control.
  So for ads you need your own domain: usually a few dollars a year for the cheaper endings (.xyz, .site, .in and similar).

Sensible order: launch free on the pythonanywhere.com address, grow some visitors, then buy a domain and move to a plan that supports custom domains.

---
## 3. Ads (Google AdSense)

The ad slots are built in and **do nothing until you add your AdSense details**, so you can launch now and switch ads on later.
Slots appear on the home page (3), on every list page and on anime pages. They never appear next to the watch links.

When you are ready:
1. Own a domain (part 2), put the site on it, and make sure it has real content (it does: reviews, discussions, Privacy and About pages).
2. Apply at adsense.google.com with your domain. Approval is up to Google and can take days or weeks. Sites that mostly repackage
   data from another source can be rejected as thin content, so encourage reviews and discussion.
3. After approval create a **responsive display ad unit**. Copy the publisher id (`ca-pub-…`) and the ad unit's slot id (digits).
4. Add to the WSGI file, then Reload:
   ```python
   os.environ["ADSENSE_CLIENT"] = "ca-pub-1234567890123456"
   os.environ["ADSENSE_SLOT"]   = "1234567890"
   ```
   `https://yourdomain/ads.txt` is then served automatically (AdSense asks for it).
5. In the AdSense dashboard turn on Google's free **Privacy & messaging** consent message so visitors in the EU/UK get a consent prompt.
6. Set `CONTACT_EMAIL` so the Privacy page has a contact address.

Things to know before you earn
* **AniList:** its API is free for commercial apps below a revenue threshold. If your earnings grow past it you need a commercial licence
  from AniList (contact@anilist.co). Check their current Terms of Use.
* **Copyright:** the site never hosts video and only accepts watch links to licensed services (see `LICENSED_HOSTS` in app.py).
  Keep it that way: AdSense can ban sites that point to pirated streams.
* Don't click your own ads or ask others to. That gets accounts banned.
* Money from ads also means tax obligations in your country.
* `ADS_PREVIEW=1` shows grey boxes where ads will appear if you want to check the layout first.

---
## Settings reference
See `.env.example`. All are optional.
| Name | What it does |
|---|---|
| `SECRET_KEY` | Session secret. If unset, one is created in `instance/secret_key` and reused. |
| `PRODUCTION` | `1` on the live site (HTTPS-only cookies). `wsgi.py` sets it for you. |
| `ADSENSE_CLIENT`, `ADSENSE_SLOT` | Turn ads on (part 3). |
| `ADS_PREVIEW` | `1` shows ad placeholders. |
| `CONTACT_EMAIL` | Shown on the Privacy page. |
| `OMDB_API_KEY` | Real IMDb ratings (free OMDb key). May not work on free PythonAnywhere (its allowlist may not include OMDb). |

## Updating to Build 6 on PythonAnywhere
1. Files tab: upload `Zenith_Verse_Python_Build_6.zip` to your home folder.
2. Open a Bash console and run:
   ```
   cd ~ && unzip -o Zenith_Verse_Python_Build_6.zip
   source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt
   ```
3. Web tab: press the green **Reload** button. Your accounts, database and secret key stay as they were.


## Build 7: feedback email, traffic stats, analytics
Add these lines to the bottom of your WSGI file (Web tab -> WSGI configuration file), above `from app import app as application`:
```
os.environ["FEEDBACK_TO"] = "your-email@gmail.com"
os.environ["SMTP_USER"] = "your-email@gmail.com"
os.environ["SMTP_PASS"] = "your-16-letter-gmail-app-password"
os.environ["ADMIN_USERS"] = "your-site-username"
```
Then press Reload. Feedback is always saved and listed at `/admin`, even if email is not set up. Log in as the admin username and open `/admin` for visits, unique visitors, top pages, referrers and devices (no IP addresses or search words are stored). Optional: `GA_MEASUREMENT_ID` adds Google Analytics 4.


## Build 9: updating and when something goes wrong
1. Upload the zip on the Files tab, then in a Bash console (use the exact file name, in quotes if it has spaces or brackets):
   ```
   cd ~ && unzip -o "Zenith_Verse_Python_Build_9.zip"
   source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt
   ```
2. Web tab -> **Reload**. The database is converted automatically; accounts and lists stay.
3. Health check: open `https://YOUR-SITE/healthz`. It must say `ok`. If it says `database problem`, press Reload once more.
4. If a page shows an error: Web tab -> **Error log**. The last lines say exactly what failed (send them to your developer).
5. Never run `unzip` on the zip with `-o` inside the `Zenith_Verse` folder (that makes a folder inside a folder). Always run it from `~`.


## Build 10: owner account, filters, social links
1. Update (from `~`): `unzip -o "Zenith_Verse_Python_Build_10.zip"`, then `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, then Web tab -> **Reload**.
2. Create YOUR owner account (only you can; public sign-up refuses `zenithverse`, look-alikes like `zen1thverse`, and staff words like `admin`, `owner`, `support`):
   ```
   cd ~/Zenith_Verse && source ~/venv/bin/activate && python create_owner.py
   ```
   Type a password twice (hidden). Log in as `zenithverse`; a green "Owner" badge shows next to your name and `/admin` works.
3. Usernames are unique ignoring capital letters (`Rehuuu` and `rehuuu` are the same name) both at sign-up and when renaming. Accounts that already exist keep working.
4. Social links: Instagram and YouTube are built in. Add Facebook (optional) in the WSGI file, above `from wsgi import application`:
   ```
   os.environ["FACEBOOK_URL"] = "https://www.facebook.com/YOUR-PAGE"
   ```
   (`INSTAGRAM_URL` and `YOUTUBE_URL` can be changed the same way.) Only `https://` links are accepted.
5. New: Isekai genre, **Filters** panel (genre, type, status, year, sort, minimum score, Hindi dub only), icon-only My List buttons, profile pictures are re-encoded (no hidden data), posting limits against spam, short page cache for visitors, `/.well-known/security.txt`.


## Build 11: icons, themes, protection
1. From `~`: `unzip -o "Zenith_Verse_Python_Build_11.zip"`, then `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, then Web tab -> **Reload**. Accounts, lists and the owner account stay.
2. New: Theme colours (menu -> Theme), My List status icons in one row, icon buttons for Instagram / YouTube / Facebook, human-check image on "Add watch option", and automatic blocking of scanners (requests for `/.env`, `wp-login.php`, `.git`, sqlmap/nikto, etc.: 5 tries in 15 minutes = blocked for 15 minutes).


## Build 12: new look
From `~`: `unzip -o "Zenith_Verse_Python_Build_12.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload**. Visitors who picked a colour earlier keep it; everyone else sees the gold theme (menu -> Theme to change). No database changes.


## Build 13: anime news, menu panel, header icons
From `~`: `unzip -o "Zenith_Verse_Python_Build_13.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload** (a `news` table is created automatically).
- **News:** headlines load from Anime News Network's public feed and link to the original article. PythonAnywhere free accounts can only reach allow-listed sites. Check with `curl -sI https://www.animenewsnetwork.com/all/rss.xml | head -1` in a Bash console: `HTTP/2 200` = works; a "403 / tunnel failed" = not allowed (see PythonAnywhere help page "Requesting Allowlist additions"). Either way the site works: your own news posts always show.
- **Your own news:** log in as the owner, open `/news` -> **Write a news post** (title, story, optional https picture and source link). Delete a post from its page. Original posts are good for AdSense.


## Build 14: monochrome theme
From `~`: `unzip -o "Zenith_Verse_Python_Build_14.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload**. Everyone sees the black-and-white theme by default; menu -> Theme still offers Gold, Violet, Sakura, Ocean, Ember and Emerald (the choice is remembered per visitor). If your browser still shows the old colours, hard-refresh once.


## Build 15: news that works on the free plan
From `~`: `unzip -o "Zenith_Verse_Python_Build_15.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload**. Then open `/news` while logged in as owner: the line "Feed status" shows which source worked. Test Reddit from a Bash console: `curl -sI -A "Mozilla/5.0" https://www.reddit.com/r/animenews/.rss | head -1` (`200` = good). Allowed sites are listed at https://www.pythonanywhere.com/whitelist/ .


## Build 16: news fallback
From `~`: `unzip -o "Zenith_Verse_Python_Build_16.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload**. If outside feeds are blocked, `/news` now shows airing / coming-soon / trending stories made from the site's own data, plus your own posts.


## Build 17: Paper theme
From `~`: `unzip -o "Zenith_Verse_Python_Build_17.zip"`, `source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt`, Web tab -> **Reload**, then hard-refresh. The light "Paper" theme is the default for everyone; a visitor who earlier chose another colour keeps it (menu -> Theme to switch). No database changes.


## Build 18 - update, and turning the site into an Android app (APK)

Update: `cd ~; unzip -o "Zenith_Verse_Python_Build_18.zip"; source ~/venv/bin/activate && pip install -r ~/Zenith_Verse/requirements.txt` then Web tab > Reload. Hard-refresh the browser once.

### Install as an app right now (no APK needed)
Open the site in Chrome on Android > menu > "Install app" (or Menu > "Install the app" inside the site). iPhone: Safari > Share > Add to Home Screen.

### Make a real APK
1. Go to https://www.pwabuilder.com, enter `https://zenithverse.pythonanywhere.com`, press Start, then Package for stores > Android.
2. Choose a package id such as `com.zenithverse.app`, keep "Generate signing key", download the zip (contains the .apk, .aab and signing key + SHA-256 fingerprint). Keep the key safe.
3. Sideload the .apk to your phone for free. Google Play needs a one-time US$25 developer account and the .aab.
4. To hide the browser address bar inside the app, add to the WSGI file: `os.environ["ANDROID_PACKAGE"]="com.zenithverse.app"` and `os.environ["ANDROID_SHA256"]="<fingerprint from PWABuilder>"`, then Reload. The site then serves `/.well-known/assetlinks.json`.


## Build 20 - update, news articles, native app

Update the website the same way as before (`unzip -o`, Reload). No new packages are needed.

### Native Android / iOS app (not a WebView)
The `mobile/` folder is a Flutter app that uses the website's JSON API (`/api/v1/...`: login, sign-up with human check, home, search, schedule,
news + articles, anime detail, reviews, My List, notifications). To get an APK without a computer:
GitHub repository > **Actions** > **Build Android app (APK)** > **Run workflow**, then download the **Zenith-Verse-APK** artifact (about 10 minutes).
Install `app-arm64-v8a-release.apk` on the phone. If the build fails, open the failed step, copy the red error lines and send them to Claude.
The app is Android only. Push notifications while the app is closed need a free Firebase project (not set up).


## Build 21 - Google + email accounts in the app
* New API: `/auth/email/register|verify|resend`, `/auth/password/forgot|reset`, `/me/email` (+`/confirm`). Login accepts email or username.
* New database columns are added automatically on first start (nothing to run).
* Needs: the existing `SMTP_USER` / `SMTP_PASS` for email codes.
* Changing a password logs out the app everywhere (tokens are tied to the password).
* The website keeps username + password sign-up exactly as before.


## Build 29: owner dashboard
* Owner sign-in is at `/owner` (use the owner username + password, then the human check). If the owner account does not exist yet, run `python create_owner.py` once, or set `OWNER_SETUP_KEY` in the WSGI file, open `/owner`, create the owner, then remove the key.
* Then use /admin: Overview, Anime, Genres, News, Users, Content. Press Lock when you finish.
* New database tables/columns are created automatically on first start.


## Link-in-bio page
The page at `/jiaxun/` is served from the `jiaxun/` folder. Update the site as usual, then Web tab > **Reload**.
