## Build 30 (security audit, app 1.3.1)
- Delete my account: website (Customize profile), app (Account) and `POST /api/v1/me/delete`; removes list, reviews, comments, links and avatar. Owner account is protected.
- Terms of Use page; Terms/Privacy links in footer, sign-up form and app; privacy policy now states retention, deletion and security contact.
- Security log (`/admin/log`, kept 90 days, addresses stored only as short hashes): failed logins, owner sign-ins, owner actions, account deletions.
- Login throttling also counts attempts per account across all addresses (human check after 5, block after 40).
- Ads/analytics load only after the visitor accepts the cookie banner (and only if configured).
- Admin ban no longer redirects to the Referer header; `create_owner.py` uses the same password hashing as the app.
- `requirements.txt` pinned to exact versions; `SECURITY.md` rewritten with a real contact; `security.txt` has Expires/Policy; `AUDIT.md` is git-ignored.

## Build 26
- Colours now follow the BitChord reference (true black/white, iOS-style greys, red accent #FA2D48 available) on the website and the app.

## Build 29 (first official release, app 1.3.0)
- Floating icon-only navigation bar (fixed the stretched highlight).
- Human check is ready instantly on login/sign-up (`/api/v1/auth/status`, inline captcha with errors); faster password hashing; one automatic retry for slow connections.
- 40+ genres, filters sheet (format, status, sort, score), Random anime (`/api/v1/random`, website `/random`).
- Anime pages: upcoming/next seasons, OVAs/movies, similar anime, same-genre anime (`/api/v1/anime/<id>/related`).
- News categories (Trailers, Movies, New seasons, Airing, Upcoming, Trending, Jump Festa, Manga, Studios, Industry, Rumors) with always-available stories built from anime data.
- Launch animation, page fade-in, pulsing loading placeholders.
- Owner login page `/owner` + dashboard (anime, genres, news, users, content). Admin needs a fresh owner sign-in; sessions end after 2 h or 30 min idle; all checks are on the server.

## Build 28
- Google sign-in removed everywhere (server endpoint, app button and package, setup guide). Sign-in is username/email + password, with 6-digit email verification codes.

## Build 27
- Icon-only bottom navigation (Home, Anime, Movies, News, My list, Profile); Frost/glass removed; original Paper theme restored on site and app.
- Profile editor: username, bio and picture for every member. Display name, location and Instagram/YouTube links are **owner-only**, enforced on the server (`is_owner_row`), not just hidden in the UI.
- Public profile shows social icons only when set (owner). Users can only edit their own account (token-bound).
- GitHub Actions publishes the APKs to GitHub Releases (tag v<version>) with install notes.

## Build 25
- Profile picture (top right of Home), Recents list, and a glass mini bar above the navigation ("Continue where you left off") as in the reference screenshot.

## Build 24
- Frosted-glass floating navigation bar (content scrolls behind it) and glass info panels on the home banner cards.

## Build 23
- New look from the reference: pure-black dark theme, bold sans-serif, big rounded poster cards with text on top, floating pill navigation bar (app) and black dark mode (website).
- In-app official trailer player on anime pages (publisher's YouTube trailer, with the player's own controls and fullscreen).

## Build 22
- Search fixed: newest search always wins (old slow answers can no longer replace it), empty answers are never cached, clear empty-state text, category chips hidden while searching.
- Anime/Movies switch, news topic chips (Jump Festa, trailers, movies, seasons, manga, studios), rumor + Jump Festa labels.
- Anime page: official streaming links ("Where to watch"), cleaner header (no overlapping title/chips), sharper banner.
- About anime guide in the app.

## Build 21
- App: Continue with Google, email sign-up with 6-digit verification, forgot/reset password, change email, show-password toggle, secure token storage (Android Keystore), switch account.
- App: home banner shows the poster whole instead of a zoomed crop; cat logo everywhere.
- App: Android 8.0+ (API 26), universal APK + per-CPU APKs, fixed signing key.
- Server: account linking by email (no duplicates), OTP codes hashed, 15 min expiry, 5 tries, rate limits.

# Changelog

Build notes, newest first (copied from the old README).


- **Build 19:** news cards with thumbnails that open full article pages (cover, author, date, related, back link); TV / tablet / landscape layouts and remote-friendly focus; JSON API `/api/v1` and a native Flutter mobile app (`mobile/`) with a GitHub workflow that builds the Android APK.
- **Build 18:** one new look in Light + Dark mode (follows your phone, switch with the sun/moon button or Menu > Appearance), readable Today's Quote, cat logo/icon, installable app (PWA: manifest, icons, service worker, offline page) ready to wrap as an Android APK.
- **Build 17:** light "Paper" editorial theme (default): serif headings, welcome/search intro, pill Discover / My list switch, rounded feature card, stats grid and info table on anime pages, anime images keep original colour. Other themes remain in the menu.
- **Build 16:** the news page is never empty: when outside news sites are blocked it shows stories made from the site data (episodes airing, coming soon, trending).
- **Build 15:** news also loads from r/animenews (allowed on the free PythonAnywhere plan), each source tried separately, adult stories filtered, owner-only feed status on /news.
- **Build 14:** black-and-white monochrome theme (default; photos turn colour on hover; the colour themes stay in the menu).
- **Build 13:** Anime News (headline feed + owner-written posts at /news), icon-only profile/logout in a smaller header, menu panel above the bottom bar, featured poster beside the hero banner.
- **Build 12:** gold "cinema" theme (default; the 5 colours remain in the menu), floating header, full-width hero slider with info chips, big search bar, real-numbers strip, floating bottom navigation (Home, Anime, Schedule, Community, Menu).
- **Build 11:** one-row My List status icons, line icons instead of emoji, Instagram/YouTube/Facebook icon buttons, 5 colour themes (Violet, Sakura, Ocean, Ember, Emerald) saved per visitor, human check on watch-link posts, scanner/hacker-tool blocking.
- **Build 10:** owner-only `zenithverse` account (`create_owner.py`), reserved/look-alike and case-insensitive unique usernames, Isekai genre + Filters panel, icon-only My List, Instagram/YouTube/Facebook links, re-encoded avatars, posting limits, page cache and smaller posters, security.txt.
- **Build 9 (stability):** the database always closes its connections and retries when busy; the old WAL mode that caused "disk I/O error" on PythonAnywhere is switched back automatically; visitor counting, rate limits and the human check can no longer take a page down; the last good anime data is saved on disk, so the site keeps working after a restart or when the data source is down; friendly pages instead of raw errors; huge/odd URLs return 404; `/healthz` reports database problems.
- **Build 8:** Hindi page keeps working when the data source is slow (partial results, saved copy, retries), phone zoom fixed, eye icon for passwords, redesigned My List (status tabs, posters, one-tap status buttons, remove).
- **Build 7:** fixes for phones (Top Rated rows no longer cut off, genre tiles and chips resize and centre text), slide arrows for mouse users, Show/Hide password on login and sign-up, Today's quote, Feedback page (saved + emailed), private traffic stats at `/admin`, faster pages (gzip, caching), and the source database's name is no longer shown anywhere on the site.
- **Build 6 – every screen:** responsive on phones, tablets, laptops, desktops and TVs (mobile menu, touch-friendly sizes, TV scaling, remote/keyboard focus rings, safe-area notches, reduced-motion).
- **Build 6 – security:** human check (image code) on sign-up and after failed logins, hidden-field + too-fast bot traps, CSRF protection on every form, login lockout (8 failures / 15 min), sign-up limit (5 / hour / IP), password rules, security headers, HTTPS-only cookies in production. Optional Cloudflare Turnstile: set `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET`.
- **Build 6 – extras:** Surprise me (random anime), Share button, back-to-top, SEO tags + sitemap.xml + robots.txt, installable-app manifest and icon, styled 404/429/500 pages.
- **Seasons:** every anime shows its season (e.g. Fall 2026); a "Browse by season" row and season pages (`/?season=FALL&year=2026`); each anime page lists the other seasons and related shows of its series.
- **Hindi dub available:** an orange हिन्दी DUB badge on posters, a "Now in Hindi" row, an all-Hindi page (nav: Hindi Dub) and a Hindi entry on the anime page. The list lives in `hindi_dubs.json` (edit it to add or remove titles); community Hindi links also count.
- **Ads (off until configured):** Google AdSense slots, `ads.txt`, Privacy and About pages. Only licensed streaming services are accepted as watch links.
- **Ready for free cloud hosting:** see **DEPLOY.md** (PythonAnywhere free plan, domain and ads steps).
- **New home page** (inspired by a modern anime-portal layout): auto-rotating hero slider with trailer button, AniList + IMDb scores; Trending rail with hover-expand cards; Top Rated "hall of fame" ranking; Currently Airing with live next-episode countdowns (UTC); Upcoming releases; genre tiles with title counts; Studios; latest community reviews. Each section loads independently, so one API hiccup never blanks the page.
- Every genre tile has its own picture and colour. Opening a genre re-themes the whole site in that genre's colour.
- "See all" / category / genre / search pages load endlessly as you scroll (or press Load more).
- Search is a header icon (press `/` anywhere) with live suggestions.
- Wide home page with categories (Trending, Popular, Top Rated, Airing Now, Upcoming) and genre filters, with paging.
- Live search suggestions as you type (keyboard: ↑ ↓ Enter Esc); search button is an icon.
- Posters zoom and show genres when you hover over them.
- Rating badge (★ x.x/10) on every card. Shows the AniList score by default; shows the real IMDb rating when `OMDB_API_KEY` is set (see below).
- Adult content (Hentai, Ecchi, adult-flagged titles) is hidden from lists, search, suggestions and detail pages. Edit `BLOCKED_GENRES` / `BLOCKED_TAGS` in app.py to change.
- Anime detail pages with episode count, status, genres, studio and AniList link.
- Sign up and log in with just a **username and password** (no email, no verification).
- **Original / Hindi Dubbed** tabs on every anime page. Original shows AniList's official streaming links plus community links; Hindi Dubbed shows community-submitted links to licensed services (not every anime has an official Hindi dub). Anyone logged in can add a link and choose the audio.
- Custom profile: username, short bio and uploaded avatar (PNG/JPG/JPEG/WEBP, 3 MB max).
- Reviews, ratings, comments, personal anime list.
- Community-submitted streaming-provider links (HTTPS only). These are suggestions, not verified availability.

## Arch Linux setup
```bash
sudo pacman -S python python-pip
unzip Zenith_Verse_Python_Build_9.zip
cd Zenith_Verse
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Secret key
```bash
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
```

## Optional: real IMDb ratings
IMDb has no free public API. Get a free key at https://www.omdbapi.com/apikey.aspx and export it:
```bash
export OMDB_API_KEY="your-key"
```
Without it, cards show the AniList score on a /10 scale, labelled "AniList".

## Run
```bash
python app.py
```
Open http://127.0.0.1:5000

## Notes / before public deployment
This is a development MVP, not ready for an open public launch. Before deployment:
- Set a strong SECRET_KEY and turn off debug mode.
- Accounts have no email, so a lost password cannot be reset yet.
- Configure HTTPS, secure cookies and a production WSGI server.
- Use managed PostgreSQL, backups and persistent object storage for avatars.
- Add moderation/reporting, spoiler tagging and review/link approval.
- User-submitted streaming links are unverified. Only link to licensed services; confirm availability by country.
- AniList API availability and terms/rate limits apply.
