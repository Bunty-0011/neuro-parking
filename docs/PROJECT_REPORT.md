# Neuro Parking: AI/ML Smart Parking System

*Project report outline with content filled in. Edit names, guide and institute details before submission.*

## Abstract

Finding a parking bay wastes time and fuel, and operators struggle to price and manage capacity. Neuro Parking is a web-based smart parking platform that combines live bay monitoring with machine learning to forecast occupancy, price each hour according to expected demand, recommend the best free bay, and flag suspicious sessions. Drivers reserve a bay, receive a QR ticket, check in at the gate and pay only for the time used. Operators monitor lots, revenue and demand from one dashboard. The system is built with Flask, SQLite and scikit-learn, and is trained on simulated demand data that can be replaced with real sensor history.

## 1. Problem statement

1. Drivers do not know whether a lot has space until they arrive.
2. Flat pricing ignores demand, so busy hours are congested and quiet hours are empty.
3. Operators lack visibility into overstays, no-shows and unusual sessions.
4. Reserved, accessible and EV bays are often misused.

## 2. Objectives

- Show live availability per lot and per bay.
- Predict occupancy for any hour, including rain and events.
- Price dynamically and transparently.
- Recommend the best bay for the vehicle.
- Automate booking, check-in, billing and cancellation.
- Give operators analytics and anomaly detection.
- Provide an assistant that understands English and Hinglish.

## 3. System architecture

Browser (HTML, CSS, vanilla JS, Chart.js) talks JSON to a Flask application. Business rules live in `services.py`. A `ModelHub` loads four scikit-learn models for inference. SQLite stores users, lots, bays, bookings, occupancy log and settings. A background simulator plays the role of IoT sensors by moving walk-in occupancy toward the model's expectation, so the live view and the forecast stay coherent.

## 4. Database design

| Table | Key columns |
| --- | --- |
| users | id, name, email (unique), password_hash, role |
| lots | id, name, kind, rows, cols, base_rate, open_hour, close_hour |
| slots | id, lot_id, label, row, col, kind (standard, ev, accessible, compact), blocked, sensor |
| bookings | id, code, user_id, lot_id, slot_id, vehicle_no, start_at, end_at, status, rate, multiplier, fees, check-in and check-out times |
| occupancy_log | lot_id, ts, occupied, capacity, predicted |
| settings | key, value (rain mode, event mode) |

Relations: a lot has many slots; a user has many bookings; a booking belongs to one slot. Booking creation runs inside `BEGIN IMMEDIATE` so two drivers cannot take the same bay.

## 5. Machine learning methodology

| Model | Algorithm | Why this algorithm |
| --- | --- | --- |
| Occupancy forecast | Gradient boosting regressor | Handles non-linear daily and weekly patterns and interactions such as rain x lot type on small tabular data |
| Stay duration | Random forest regressor | Robust to skewed, noisy durations without much tuning |
| Anomaly detection | Isolation forest | No labelled fraud data exists, so unsupervised outlier detection fits |
| Intent classification | TF-IDF (character + word n-grams) + logistic regression | Character n-grams tolerate typos and mixed English-Hinglish spelling |

Hour and weekday are encoded as sine and cosine so 23:00 and 00:00 are neighbours. Predictions are linearly interpolated between whole hours to give a smooth curve. Models are evaluated on a held-out 20% split (regressors), on a separate synthetic set with injected anomalies (isolation forest) and with 4-fold cross-validation (intents).

### Results (seed 42)

| Model | Metric | Value | Baseline |
| --- | --- | --- | --- |
| Occupancy | MAE (percentage points) | 3.29 | 24.87 |
| Occupancy | R² | 0.977 | |
| Duration | MAE (minutes) | 60.8 | 133.9 |
| Duration | R² | 0.705 | |
| Anomaly | Precision / recall | 0.813 / 0.949 | |
| Intent | 4-fold CV accuracy | 0.776 | |

These measure the pipeline on simulated data, not real-world performance.

### Dynamic pricing

`multiplier = clip(0.85 + 1.25 x occupancy^2.2, 0.85, 2.0)`, rounded to 0.05. The occupancy input blends the live reading and the average forecast over the stay window. The price is locked at booking so the driver is never surprised.

### Bay recommendation

Score = 100 - 3 x walking distance, plus bonuses for matching bay type (EV charger for EVs, accessible bay for permit holders, compact bay for bikes), plus 4 per empty neighbouring bay, minus a penalty for occupying scarce bay types without needing them. The top three are shown with plain-language reasons.

## 6. Modules

1. Authentication and roles
2. Lot discovery and live map
3. Forecasting and what-if analysis
4. Booking engine and QR ticket
5. Billing, extension, cancellation, no-show release
6. Operator console: overview analytics, lot and bay management (add, edit, archive, delete), bookings desk, user management, anomaly alerts, pricing rules
7. Assistant (intent classifier + live-data answers)
8. Sensor simulator

## 7. Testing

26 automated tests exercise the whole stack through Flask's test client: page rendering, CSRF, authentication, open-redirect protection, the booking lifecycle, double-booking prevention, validation (plate format, bay permissions, time window), cross-user ticket access, admin endpoints, billing maths and model sanity checks. The interface was also checked in a headless browser on desktop, mobile and dark theme.

## 8. Security

Passwords are salted and hashed (Werkzeug). CSRF tokens on every state-changing request. Strict Content-Security-Policy with no inline scripts. Session cookies are HttpOnly and SameSite=Lax (Secure on HTTPS). Parameterised SQL everywhere. Login and chat rate limiting. Users can only open their own tickets.

## 9. Limitations

- Training data and sensors are simulated.
- Payment is a demonstration flow.
- SQLite supports a single application instance.

## 10. Future scope

- Real sensors (ultrasonic or camera) and ANPR for automatic plate capture at the gate.
- Live weather and event-calendar APIs as model features.
- Time-series models (LSTM, Prophet) and online learning from logged occupancy.
- Payment gateway integration, wallet, loyalty pricing.
- PostgreSQL, push notifications, native mobile app.
- Reinforcement-learning pricing optimised for revenue and congestion together.

## 11. Conclusion

Neuro Parking shows how machine learning can improve the whole parking journey: it tells drivers where and when to park, charges fairly, protects scarce bays and helps operators spot problems early, while remaining simple enough to deploy on a free hosting plan.
