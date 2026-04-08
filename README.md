# Smart Alarm Clock — MVP

Wearable ESP sensor (heart rate + SpO2) → Pi (MQTT relay) → Docker (DB, classifier, UI).

## Architecture

```
┌────────────┐  MQTT         ┌─────────┐  HTTP POST     ┌──────────────────┐
│ ESP32      │ ────────────→ │  Pi     │ ─────────────→ │  Docker          │
│ Wearable   │  sensors/<key> │  relay   │  /api/sensor   │  (on the Pi)     │
│ (battery)  │  tiny packets  │  (wall   │  + api_key     │                  │
└────────────┘               │  power)  │               │  Postgres        │
                             └─────────┘               │  classifier.py   │
                              forwarder.py              │  alarm logic     │
                                                        │  clock UI :5000  │
                                                        └──────────────────┘
                                                          ↑
                                                         phone/browser
```

## Quick Start

```bash
# 1. Install Docker on the Pi
curl -fsSL https://get.docker.com | sh
sudo apt install docker-compose mosquitto -y

# 2. Start the app
cd smart-alarm-mvp
docker-compose up --build

# 3. Start the forwarder (separate terminal)
cd pi
pip install -r requirements.txt
python forwarder.py

# 4. Open http://<pi-ip>:5000
```

## Files

```
smart-alarm-mvp/
├── Dockerfile              # Builds Flask app container
├── docker-compose.yml      # Runs Flask + Postgres
├── app.py                  # Flask server (DB, classifier, API, UI)
├── classifier.py           # ML ensemble models
├── requirements.txt        # Python dependencies
├── exported_models/
│   ├── catboost_models.pkl # Trained models from Colab
│   └── rf_models.pkl
├── static/
│   ├── index.html          # Alarm clock UI
│   └── test.html           # Classifier test page
├── esp32/
│   └── esp32_wearable.ino  # Arduino sketch for ESP32
└── pi/
    ├── forwarder.py        # MQTT → HTTP relay
    ├── esp_simulator.py    # Fake sensor data for testing
    └── requirements.txt
```

## ESP32 Payload

Publishes to MQTT topic `sensors/<api_key>`:
```json
{"sensor_id": "wrist_01", "heart_rate": 72, "spo2": 98}
```

## Classifier

Three ensemble methods: `catboost_soft`, `rf_soft`, `catboost_hard`.
Threshold adjustable at top of `classifier.py`.
Test at `http://<pi-ip>:5000/test`.

## API

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/api/login` | POST | — | `{"username":"x"}` → api_key |
| `/api/logout` | POST | session | Clear session |
| `/api/sensor` | POST | api_key | Sensor data from forwarder |
| `/api/status` | GET | session | Alarm state |
| `/api/alarm/set` | POST | session | Set alarm time |
| `/api/alarm/dismiss` | POST | session | Dismiss |
| `/api/data/recent` | GET | session | Last 20 readings |
| `/api/data/export.csv` | GET | session | Download CSV for Colab |
| `/api/test/classify` | POST | — | Test classifier with raw features |

See DEPLOY_GUIDE.md for full setup instructions.
