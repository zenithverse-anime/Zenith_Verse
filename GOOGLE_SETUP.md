# Google sign-in setup (one time, about 10 minutes, free)

The app already contains the "Continue with Google" button. It only needs three IDs from Google.
Nothing secret goes into the app or the repository: the IDs below are public identifiers.

## 1. Google Cloud project
1. Open https://console.cloud.google.com and sign in with your Google account.
2. Top bar -> project list -> **New project** -> name it `Zenith Verse` -> Create.

## 2. Consent screen
1. Menu -> **APIs & Services** -> **OAuth consent screen** (or "Google Auth Platform").
2. User type **External** -> app name `Zenith Verse`, support email = your email -> Save.
3. Scopes: `email`, `profile`, `openid` (the default ones) -> Save.
4. Publishing status: press **Publish app** (so every Google user can sign in, not only test users).

## 3. Two client IDs
**Credentials -> Create credentials -> OAuth client ID**

| Type | Name | Fields |
|------|------|--------|
| **Web application** | Zenith Verse web | nothing else needed -> Create -> copy the **Client ID** (ends in `.apps.googleusercontent.com`) |
| **Android** | Zenith Verse Android | Package name: `com.zenithverse.zenith_verse`  ·  SHA-1: `BA:36:B8:19:C2:92:78:1E:66:60:AE:03:BB:C9:FE:A7:A3:2B:06:C8` |

> Package name: the CI uses `--org com.zenithverse` and project `zenith_verse`, so the real package is **`com.zenithverse.zenith_verse`**.
> Use exactly that in the Android client (the CI summary of every build prints the SHA-1 too).

## 4. Give the Web client ID to the server and to the app
* **Website (PythonAnywhere)** -> WSGI file, next to the other `os.environ[...]` lines:
  `os.environ["GOOGLE_CLIENT_ID"] = "PASTE-WEB-CLIENT-ID"` -> Web tab -> Reload.
* **App build (GitHub)** -> repository -> Settings -> Secrets and variables -> Actions -> **Variables** -> New repository variable:
  name `GOOGLE_WEB_CLIENT_ID`, value = the same Web client ID. Then Actions -> Run workflow, and install the new APK.

## 5. Email codes (email sign-up, forgot password, change email)
Uses the Gmail settings you already have in the WSGI file (`SMTP_USER`, `SMTP_PASS` = a Gmail **App Password**).
Codes can be sent to any email provider (Gmail, Outlook, Yahoo, Proton, school/work addresses...).

## Notes
* Same email = same account: signing in with Google using an email that already has an account links to it, no duplicate.
* The signing key is fixed in `mobile/signing/` so the SHA-1 never changes between builds. It is a sideload key; for the Play Store you would create a private upload key instead.
* Free PythonAnywhere accounts can only call allow-listed websites. The server checks Google tokens at `oauth2.googleapis.com` / `www.googleapis.com`; if Google sign-in answers "Google could not be reached from the server", that host is blocked on your plan (a paid plan removes the limit).
