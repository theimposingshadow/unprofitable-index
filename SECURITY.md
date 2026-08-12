# Security Policy

This project is pre-launch and has not received a formal security audit. Do not deploy it with sensitive data without completing your own review and production hardening.

## Reporting a vulnerability

Do not publish exploit details in a regular issue. Use GitHub's private vulnerability reporting flow from the repository's **Security** tab. If that option is unavailable, open a minimal issue requesting a private contact channel and omit all technical details.

## Deployment requirements

- Set strong, unique values for `UPI_ADMIN_KEY` and `UPI_FINGERPRINT_SALT`.
- Store provider API keys only in the hosting platform's secret manager.
- Restrict `UPI_ALLOWED_ORIGINS` to the exact production website origin.
- Put the API behind HTTPS, request-size limits, edge rate limiting, and logging with appropriate retention.
- Back up the append-only vote log and protect the database from public access.
- Replace the included basic vote cap with stronger abuse detection before a public launch.
