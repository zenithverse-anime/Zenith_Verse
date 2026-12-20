/// Google "Web application" OAuth client ID (public, not a secret). Passed at build time:
///   flutter build apk --dart-define=GOOGLE_WEB_CLIENT_ID=xxxx.apps.googleusercontent.com
/// The CI workflow reads it from the GitHub repository variable GOOGLE_WEB_CLIENT_ID.
const googleWebClientId = String.fromEnvironment('GOOGLE_WEB_CLIENT_ID');
