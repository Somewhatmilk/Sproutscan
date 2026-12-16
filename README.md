<div align="center">

<h1>SproutScan</h1>

<p><b>A farm-operations web app for small growers: farm &amp; zone registry, crop growth stages, pest/maintenance logs, and IT/equipment technical reports. Hardened against the OWASP Top 10.</b></p>

![Python](https://img.shields.io/badge/Python-3-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest%2013%20%2B%20node%208%20passing-2ea44f)
![License](https://img.shields.io/badge/license-MIT-blue)

[Quickstart](#quickstart) · [Features](#features) · [Security](#security) · [Structure](#project-structure) · [Timeline](#timeline)

<img src="docs/screenshots/farms.png" alt="SproutScan farm registry" width="760">

</div>

## Quickstart

```bash
git clone https://github.com/Somewhatmilk/Sproutscan.git && cd Sproutscan
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                               # set SECRET_KEY (and optional FERNET_KEY / ADMIN_INIT_PASSWORD)
python app.py                                        # http://127.0.0.1:5500
```

On first local run, SproutScan creates `plantations.db`, seeds `admin` / `jane` / `john` with random one-time passwords (or `ADMIN_INIT_PASSWORD` for `admin` if set), and prints the initial local dev credentials to the console. `SESSION_COOKIE_SECURE` defaults to `false` for local HTTP development — set `SESSION_COOKIE_SECURE=true` behind HTTPS.

## Features

- **Farm registry:** zones with GPS location, weather widget, map view, and area; soft delete with a recycle bin
- **Crop stages:** plantings, stage progression, and days-to-harvest estimates
- **Pest & maintenance logs:** dated log folders, encrypted incident tickets, and active maintenance hub (`/maintenance`)
- **Technical reports:** IT and equipment incident registry (Hardware, Software, Network) with allowlist-sanitized rich text and PDF export
- **Camera zones:** live OpenCV webcam preview using Haar-cascade demo detection (not a trained crop ML model) and logged confidence status (`Normal` / `Needs to be checked`)
- **Accounts:** role-based access (`admin`, `expert`, `farmer`), optional TOTP two-factor login, and MFA-gated role switching

| Sign in | Dashboard |
|---|---|
| ![Sign in](docs/screenshots/login.png) | ![Dashboard](docs/screenshots/dashboard.png) |

## Security

Hardened as my own continuation of the project, against the OWASP Top 10:

- CSRF tokens on every form and `fetch` request (Flask-WTF `CSRFProtect`)
- Role-based access control (`@admin_required` returns HTTP 403 on destructive delete/restore routes and `/api/admin/audit` for non-admins)
- TOTP multi-factor auth (Fernet-encrypted at rest), required for login and role switching
- Stored XSS protection: allowlist HTML sanitization for rich-text reports, Jinja auto-escaping, and `CropUtils.escapeHtml` on dynamic DOM templates
- Parameterised SQL everywhere; foreign keys enforced
- Login & role-switch rate limiting and lockout (11th attempt gets HTTP 429)
- Security headers: CSP, `X-Frame-Options: DENY`, `nosniff`
- Fail-loud secrets: `SECRET_KEY` required on startup; `FERNET_KEY` loaded from env (dev fallback to local `secret.key`)

## Tests

```bash
python -m pytest tests -q            # Flask smoke & security tests (isolated throwaway SQLite DB)
node --test tests/crop-utils.test.js # front-end logic, no install needed
```

## Project structure

```
app.py          Flask routes, RBAC, security headers, auth
database.py     SQLite access layer (parameterised queries, isolated DB path)
forms.py        WTForms definitions (farms, incidents, IT/equipment reports)
security.py     Fernet encryption and allowlist HTML sanitization helpers
reset_mfa.py    admin tool: reset a user's MFA
templates/      Jinja2 pages        static/   CSS, JS, images
tests/          pytest + node tests  docs/     project outline, screenshots
```

## Status and limitations

Runs locally; not hosted in production. `python app.py` is the development server on port `5500`; for production, run behind a WSGI server (Waitress or Gunicorn) over HTTPS with `SESSION_COOKIE_SECURE=true` and `FERNET_KEY` set in the environment. The camera preview uses OpenCV Haar-cascade demo detection rather than a trained crop-disease model, and confidence metrics are simulated/logged for demonstration.

## Timeline

| When | Stage |
|---|---|
| Dec 2025 – Feb 2026 | School team project (web development module): first Flask + SQLite version, then called AgriScan. |
| Oct 2026 | My continuation: OWASP Top 10 hardening, testable JS, pytest + Node tests, docs. |
| Nov 2026 | Tidy-up: unused imports removed, CSP fixed so icons and PDF export load, one product name across pages, `requirements.txt`, screenshots. |

See [`docs/PROJECT_OUTLINE.md`](docs/PROJECT_OUTLINE.md) for pages, data model and the camera/AI flow.

## License

MIT, see [LICENSE](LICENSE). Original team project credits: NYP web development module, 2025/26.