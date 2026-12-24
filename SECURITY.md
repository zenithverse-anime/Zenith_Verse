# Security Policy

## Reporting a vulnerability

Please report security problems **privately**, not as a public issue.

- Email: **zenithverse07@gmail.com** (subject: `Security: Zenith Verse`)
- Or use GitHub's "Report a vulnerability" button on the Security tab of this repository.

Include what you found, the steps to reproduce it, and which part is affected (website, app or API). Please do not access other people's data or disrupt the service while testing.
We aim to reply within 7 days and to fix confirmed problems as quickly as we can.

The same contact is published at `https://zenithverse.pythonanywhere.com/.well-known/security.txt`.

## Supported versions

Only the latest release is supported. Please update the app and website before reporting.

## What the project does for security

- Passwords are stored hashed (scrypt); sign-in, signup and reset are rate limited with a human check.
- The owner/admin area is a separate sign-in enforced on the server.
- No secrets are kept in the repository; they are set as environment variables on the server.
- Users can delete their own account and data from the website and the app.
