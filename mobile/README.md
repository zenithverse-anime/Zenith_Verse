# Zenith Verse - native mobile app (Flutter)

A real native app (Android + iOS from one codebase). It does **not** use a WebView: every screen is built with native
widgets and talks to the website's JSON API (`/api/v1/...`).

Screens: Home (hero, rows, news), Anime (search, categories, genres, infinite grid), Schedule, News list + full article
pages with related stories, Anime detail (list status, reviews), My List (favorites), Notifications, Login / Sign up
(with the human check), Profile, Settings (Light / Dark / Auto, alerts).

## Get the Android APK without a computer
1. Open the repository on GitHub > **Actions** > **Build Android app (APK)** > **Run workflow**.
2. After ~6-10 minutes open the finished run and download **Zenith-Verse-APK** (a zip with the `.apk` files).
3. On your phone install `app-arm64-v8a-release.apk` (works on almost every phone made after 2017).

## Build yourself
```
cd mobile
flutter create --project-name zenith_verse --org com.zenithverse --platforms=android,ios .
flutter pub get
dart run flutter_launcher_icons
flutter run                      # or: flutter build apk --release
```
Use another server with `--dart-define=API_BASE=https://your-site.example`.
For Android release builds make sure `android.permission.INTERNET` is in `android/app/src/main/AndroidManifest.xml`
(the GitHub workflow adds it for you).

## iOS
The same code builds for iPhone, but Apple requires a Mac with Xcode and an Apple Developer account (US$99/year)
to sign and install it. Run `flutter build ipa` on a Mac.

## Notes
- Alerts are shown inside the app (red dot + Notifications screen). Real push notifications while the app is closed need a
  Firebase project (free) and are not set up yet.
- Responses are cached on the phone, so Home / News open instantly and still show the last saved data when offline.
