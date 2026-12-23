# # Neuro Parking 🚗

**Live Demo:** [https://neuro-parking-ov53.onrender.com](https://neuro-parking-ov53.onrender.com)

An AI-powered smart parking management system.

An AI/ML smart parking system. Drivers see live bay availability on a painted-bay map, get an occupancy forecast for the next hours, a fair dynamic price and an AI-picked bay, then book and enter with a QR ticket. Operators get live operations, revenue, demand heatmaps and a model that flags suspicious sessions.

Stack: **Flask + SQLite + scikit-learn**, vanilla JavaScript, Chart.js and fonts (Barlow, Barlow Condensed, Saira Stencil One, IBM Plex Mono) all bundled. No external CDN at runtime, no build step.

![Lot page](docs/screenshots/lot.png)

## What's inside

| Area | Features |
| --- | --- |
| Driver | Live lot list with segment bars, 6-hour sparkline forecast, filters and sorting. Bay map with EV, accessible and compact bays. AI "best bay" picks. What-if forecast (rain, event). Booking with plate validation, QR ticket, check-in, extend, cancel, check-out with itemised bill. Dashboard with history and spend. |
| AI / ML | Occupancy forecaster, stay-duration predictor, anomaly detector, intent classifier for the chatbot (English + Hinglish), dynamic pricing from forecast demand, rule + ML bay recommender. |
| Operator | A full Operations console with six sections: **Overview** (KPIs, revenue, actual vs forecast, demand heatmap), **Lots and bays** (add, edit, archive or delete parking locations; add, retype, close or delete individual bays or whole rows on a visual editor), **Bookings** (search, filter, open any ticket, cancel or check out for a driver), **Users** (promote operators, disable accounts), **Alerts** (flagged sessions from the isolation forest and a cloned-plate rule) and **Pricing and AI** (booking fee, price floor and cap with live preview, rain and event modes, model report, one-click retraining). |
| UX and design | A "garage level" theme with soft colours: an illustrated top-down car park with a boom barrier, a live gantry sign, paper-ticket booking panel and ticket page with a hand-stamped status, hazard-tape edges, a wayfinding board for the AI features and painted bay lines. Hover any control for a paper-tag tip, click bays and rows for pop-ups, and see a demo-logins pop-up on the login page. Arrow keys move across the bay map and admin tabs. |
| Engineering | CSRF protection, strict CSP, hashed passwords, login rate limiting, transactional double-booking protection, WAL-mode SQLite, health endpoint, 26 automated tests, dark mode, keyboard focus states, reduced-motion support, responsive down to phones. |

## Quick start (local)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                      # http://localhost:5000
```

First boot creates the database, seeds three weeks of demo history and trains the models if needed (takes a few seconds).

The login page opens a pop-up with these accounts (log in with one click, or just fill the form).

| Role | Email | Password |
| --- | --- | --- |
| Driver | `demo@neuroparking.app` | `Demo@12345` |
| Operator | `admin@neuroparking.app` | `Admin@12345` |

Change the operator password with the `ADMIN_PASSWORD` environment variable before going public. Operators land on the Operations console after login and don't see the driver "My bookings" page.

**Older database?** If you already ran an earlier version, the app adds the new columns automatically on start. To start fresh, delete the `data/neuro.db*` files.

## Deploy

### Option 1: Render (free, about 5 minutes)

1. Push this folder to a GitHub repository.
2. On Render choose **New > Blueprint**, select the repo. `render.yaml` does the rest: installs packages, trains models, sets a random `SECRET_KEY` and `ADMIN_PASSWORD` (read the generated admin password in the service's Environment tab).
3. Open the URL Render gives you. Done.

The free plan has no persistent disk, so the database re-seeds on every restart. That is ideal for a demo. For real data use a paid plan with a disk and set `DATABASE_PATH=/var/data/neuro.db`.

### Option 2: Railway, Heroku, Koyeb or any Procfile host

Build command `pip install -r requirements.txt && python -m ml.train`, start command is in `Procfile`. Set `SECRET_KEY`, `ADMIN_PASSWORD`, `TRUST_PROXY=1` and `SESSION_COOKIE_SECURE=1`.

### Option 3: Docker

```bash
docker build -t neuro-parking .
docker run -p 8000:8000 -e SECRET_KEY=$(openssl rand -hex 32) -e ADMIN_PASSWORD=ChangeMe123 -v neuro-data:/app/data neuro-parking
```

### Deploy kaise karein (short, Hinglish)

1. Folder ko GitHub pe push karo.
2. Render.com pe jao, *New > Blueprint*, apna repo select karo.
3. 3-4 minute baad link mil jayega. Admin password Render ke *Environment* tab mein `ADMIN_PASSWORD` mein dikhega.
4. Demo ke liye driver login: `demo@neuroparking.app` / `Demo@12345`.

Important: **sirf 1 worker** chalao (Procfile mein already hai) kyunki sensor simulator ek hi process mein chalna chahiye. Multi-worker par bhi file lock se ek hi simulator chalega.

## How it works

```mermaid
flowchart LR
  B[Browser UI] -->|JSON + CSRF| F[Flask app.py]
  F --> S[services.py<br/>pricing, availability,<br/>booking, billing]
  F --> C[chatbot.py]
  S --> H[(ml/predict.py<br/>ModelHub)]
  C --> H
  H --> M[(ml/models/*.joblib)]
  S --> D[(SQLite)]
  SIM[simulator.py<br/>IoT digital twin] --> D
  SIM --> H
```

```
app.py            routes, API, security hooks
services.py       availability, quote, recommendation, booking lifecycle, admin analytics
chatbot.py        intent -> entity -> answer from live data
simulator.py      background sensor simulator (replace with real MQTT/HTTP feed)
db.py             schema, seeding
ml/
  data.py         synthetic demand/duration/session generators
  train.py        trains and evaluates every model (python -m ml.train)
  predict.py      inference hub, auto-retrains if models are missing or stale
  intents.py      chatbot training phrases (add yours here)
templates/ static/    UI (self-hosted fonts and Chart.js)
tests/test_app.py     end-to-end tests
docs/                 project report, viva Q&A, screenshots
```

### The models

| Model | Algorithm | Inputs | Output | Used for | Result on held-out data |
| --- | --- | --- | --- | --- | --- |
| Occupancy forecast | Gradient boosting regressor | lot type, hour and weekday (cyclic), weekend, rain, event | fraction of bays full | forecast chart, best time, prices, bot answers | MAE 3.3 points (baseline 24.9), R² 0.977 |
| Stay duration | Random forest regressor | lot type, hour, weekend, vehicle type | minutes parked | suggested booking length, anomaly features | MAE 61 min (baseline 134), R² 0.71 |
| Anomaly detector | Isolation forest (unsupervised) | duration, fee per hour, overstay, hour, duration residual | unusual or not | admin flagged sessions | recall 0.95, precision 0.81 on injected anomalies |
| Intent classifier | TF-IDF (char + word) + logistic regression | user text | one of 19 intents | chatbot (English and Hinglish) | 77.6% 4-fold CV accuracy |

**Dynamic price** = `base_rate x multiplier(expected occupancy)`, where `multiplier = clip(0.85 + 1.25 x occ^2.2, 0.85, 2.0)` rounded to 0.05. Expected occupancy blends the live sensor reading with the forecast averaged over the stay (live matters more when you arrive soon). The multiplier is locked at booking.

**Bay recommender** scores every free, permitted bay: walking distance from the gate, vehicle fit (EV charger, accessible, compact), free neighbours (door-ding risk), and a penalty for using scarce bay types you don't need. Top three are shown with reasons.

**Billing**: 15-minute blocks, 30-minute minimum, pay only for the time used, overstay at 1.5x, small booking fee. Free cancellation until 30 minutes before start. Reservations are released 30 minutes after start if nobody checks in.

> **Honest note on data.** There is no public dataset bundled, so the models train on simulated demand curves (office rush hours, mall evenings, airport all-day load, rain and event effects, noise) and the sensors are simulated. The numbers above show how the pipeline behaves, not real-world accuracy. To use real data, replace `generate_occupancy()` in `ml/data.py` with a loader returning the same `(X, y)` arrays, and replace `simulator.tick()` with your sensor feed. Everything else stays the same.

## API

All mutating requests need the `X-CSRF-Token` header (value in `<meta name="csrf">`).

| Method and path | Purpose |
| --- | --- |
| `GET /api/lots` | All lots with live counts, price, 6 h forecast |
| `GET /api/lots/<id>` | One lot plus suggested start time |
| `GET /api/lots/<id>/forecast?hours=18&rain=0&event=0` | Forecast curve, best and peak hour (what-if flags) |
| `GET /api/lots/<id>/slots?start=&hours=&vehicle_type=&accessible=` | Bay states for the window, AI picks, quote, suggested stay |
| `POST /api/bookings` | Create a booking (login required) |
| `GET /api/bookings`, `GET /api/bookings/<code>` | My bookings, one ticket |
| `POST /api/bookings/<code>/checkin \| checkout \| cancel \| extend` | Lifecycle |
| `POST /api/chat` | Assistant |
| `GET /api/ml/info` | Model report |
| `GET /api/admin/overview \| anomalies \| bookings` | Operator data (admin only) |
| `GET /api/admin/lots/<id>/history` | Actual vs forecast |
| `GET \| POST /api/admin/lots`, `PATCH \| DELETE /api/admin/lots/<id>` | List, add, edit, archive or delete parking locations |
| `GET /api/admin/lots/<id>/bays`, `POST /api/admin/lots/<id>/slots \| rows` | Bay layout, add bays (by spot or count) or a whole row |
| `PATCH \| DELETE /api/admin/slots/<id>` | Retype, close for maintenance or delete a bay |
| `GET /api/admin/bookings?q=&status=&offset=` | Search and page through all bookings |
| `GET /api/admin/users`, `PATCH /api/admin/users/<id>` | Search users, change role, enable or disable |
| `GET \| POST /api/admin/settings` | Booking fee, price floor and cap, rain and event modes |
| `POST /api/admin/lots/<id>/burst \| retrain` | Rush simulator, model retraining |
| `GET /health` | Health check |

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `SECRET_KEY` | dev key | Session signing key. **Set this in production.** |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | `admin@neuroparking.app`, `Admin@12345` | Operator account created on first boot |
| `DATABASE_PATH` | `data/neuro.db` | SQLite file |
| `APP_TZ` | `Asia/Kolkata` | Time zone for all times and opening hours |
| `CURRENCY_SYMBOL` | `₹` | Shown in prices |
| `SEED_DEMO_DATA` | `1` | `0` starts with empty history and hides demo logins |
| `ENABLE_SIMULATOR`, `SIM_INTERVAL` | `1`, `20` | Sensor simulator on/off and tick seconds |
| `TRUST_PROXY` | `0` | `1` behind a reverse proxy so HTTPS and client IPs are read correctly |
| `SESSION_COOKIE_SECURE` | `0` | `1` on HTTPS |

## Tests

```bash
python -m unittest discover -s tests -v
```

Covers pages, CSRF, auth, open-redirect protection, booking lifecycle (create, double-booking, check-in, extend, check-out, cancel), validation rules, ownership checks, the whole admin console API (lots, bays, users, bookings, pricing settings) and model sanity.

## Retrain or extend the models

```bash
python -m ml.train          # retrains everything and prints metrics
```

Add phrases to `ml/intents.py` to teach the assistant new questions, then retrain. Operators can also retrain from the Operations page.

## Limitations and next steps

- Payments are a demo flow (no gateway). Plug in Razorpay or Stripe at `services.check_out`.
- SQLite is perfect for a single instance; move to PostgreSQL to scale horizontally.
- Add real hardware: ultrasonic or camera sensors posting to the DB, ANPR cameras for plate reading at the gate.
- Forecast improvements: real weather and event calendar APIs, LSTM or Prophet comparison, per-lot fine-tuning.
