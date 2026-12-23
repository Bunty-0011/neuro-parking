# Viva cheat sheet

**1. What problem does the project solve?**
Drivers don't know if a lot has space, prices ignore demand, and operators can't spot overstays. Neuro Parking forecasts occupancy, prices by demand, recommends a bay and flags unusual sessions.

**2. Which ML algorithms did you use and why?**
Gradient boosting for occupancy (non-linear time patterns on tabular data), random forest for stay duration (robust to skewed noise), isolation forest for anomalies (no labelled fraud data, so unsupervised), TF-IDF with logistic regression for chatbot intents (char n-grams handle typos and Hinglish).

**3. Where did the training data come from?**
It is simulated: demand curves per lot type (office, mall, station, airport, campus) with rain, events and noise. The pipeline is written so real sensor history can replace it by swapping one function in `ml/data.py`.

**4. How do you know the models are good?**
Held-out split for regressors (occupancy MAE 3.3 points vs 24.9 for a mean baseline), injected anomalies for the isolation forest (recall 0.95), 4-fold cross-validation for intents (77.6%). These are on simulated data, so they validate the pipeline, not real-world accuracy.

**5. Why sine and cosine for the hour?**
So 23:00 and 00:00 are close in feature space. A raw hour number would treat them as 23 apart.

**6. How does dynamic pricing work?**
`multiplier = clip(0.85 + 1.25 x occupancy^2.2, 0.85, 2.0)`. Occupancy blends the live sensor value with the forecast average over the stay. The multiplier is locked at booking.

**7. How do you prevent two people booking the same bay?**
Booking runs inside `BEGIN IMMEDIATE` (SQLite write lock). Inside the transaction the bay's availability for the window is re-checked before inserting.

**8. How does the bay recommendation work?**
A scoring function over free, permitted bays: walking distance, vehicle fit, empty neighbours and a penalty for taking scarce bay types unnecessarily. It returns the top three with reasons.

**9. What does the simulator do?**
It acts as the IoT sensors: every 20 seconds it nudges walk-in occupancy toward the model's expectation for the current hour, so live data and forecast stay consistent. In production it is replaced by real sensor messages.

**10. How is the system secured?**
Hashed passwords, CSRF tokens, strict CSP, HttpOnly SameSite cookies, parameterised SQL, rate limiting, ownership checks on tickets.

**11. What are the limitations?**
Simulated data, demo payments, single-instance SQLite. Future work: real sensors and ANPR, weather APIs, LSTM/Prophet, PostgreSQL, payment gateway.

**12. How would you scale it?**
Move to PostgreSQL, run several app workers behind a load balancer, put sensor events on a message queue (MQTT or Kafka), serve the models from a separate inference service and cache forecasts per lot per hour.

**13. How does the chatbot understand Hinglish?**
The training set contains Hinglish phrases, and character n-gram TF-IDF is tolerant to spelling variation. A small keyword check chooses a Hinglish reply template for some answers.
