# Deployment Guide

## Part 1: How the API Key Works

### The Problem
An ESP wearable sends heart rate data. The server receives it. But whose heart rate is it? If 5 people are wearing wristbands, the server needs to know which readings belong to which person.

### The Solution
Every user gets a unique API key — a UUID like `a3f1b2c4-5d6e-7f8a-9b0c`. This key travels through the entire pipeline:

```
Step 1: User logs in on the website
        Server creates account, generates API key, shows it on screen

Step 2: You (the developer) copy that API key

Step 3: You paste it into the ESP32 firmware source code:
        const char* API_KEY = "a3f1b2c4-5d6e-7f8a-9b0c";

Step 4: You flash the firmware to the ESP32 over USB

Step 5: ESP32 boots up, connects to WiFi, and publishes MQTT messages to:
        topic: sensors/a3f1b2c4-5d6e-7f8a-9b0c
        payload: {"sensor_id":"wrist_01","heart_rate":72,"spo2":98}

Step 6: Pi forwarder is subscribed to sensors/#
        It sees the message, extracts the key from the topic name

Step 7: Pi forwarder POSTs to the server:
        {"api_key":"a3f1b2c4-5d6e-7f8a-9b0c","heart_rate":72,"spo2":98}

Step 8: Server looks up api_key in the database:
        SELECT * FROM user WHERE api_key = 'a3f1b2c4-...'
        Found: user_id=3, username="alice"

Step 9: Reading is saved under alice's account
        Other users never see it
```

The key only needs to be set once per wearable. After flashing, the ESP sends it automatically forever.


## Part 2: Docker Deployment on the Pi

### Prerequisites

Install Docker on the Pi:
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
# Log out and back in for the group to take effect
```

Install Docker Compose:
```bash
sudo apt install docker-compose -y
```

### File Structure

You should have:
```
smart-alarm-mvp/
├── Dockerfile
├── docker-compose.yml
├── app.py
├── classifier.py
├── requirements.txt
├── Procfile
├── exported_models/
│   ├── catboost_models.pkl    ← from Colab
│   └── rf_models.pkl          ← from Colab
├── static/
│   ├── index.html
│   └── test.html
└── pi/
    ├── forwarder.py
    ├── esp_simulator.py
    └── requirements.txt
```

### Step 1: Build and Run

```bash
cd smart-alarm-mvp
docker-compose up --build
```

That's it. This starts two containers:
- `web` — your Flask app on port 5000
- `db` — Postgres database

Open `http://<pi-ip>:5000` in a browser.

### Step 2: Run the Forwarder

The forwarder runs OUTSIDE Docker (it needs access to the local MQTT broker):

```bash
# Install Mosquitto if you haven't
sudo apt install mosquitto -y

# In a separate terminal
cd smart-alarm-mvp/pi
pip install -r requirements.txt
export SERVER_URL=http://localhost:5000
python forwarder.py
```

### Step 3: Verify

Open a third terminal and test:
```bash
# Simulated wearable (get your API key from the web UI first)
cd smart-alarm-mvp/pi
python esp_simulator.py YOUR_API_KEY
```

You should see:
- Terminal 1 (Docker): Flask logs showing incoming requests
- Terminal 2 (Forwarder): MQTT messages being relayed
- Terminal 3 (Simulator): Heart rate values being published
- Browser: Live heart rate and SpO2 on the clock

### Useful Docker Commands

```bash
# Run in background
docker-compose up -d

# Check logs
docker-compose logs -f web

# Stop everything
docker-compose down

# Stop and delete the database too
docker-compose down -v

# Rebuild after code changes
docker-compose up --build
```

### Making It Start on Boot

```bash
# Docker containers with restart: unless-stopped already restart on boot
# For the forwarder, create a systemd service:

sudo nano /etc/systemd/system/forwarder.service
```

Paste this:
```ini
[Unit]
Description=Smart Alarm MQTT Forwarder
After=network.target mosquitto.service

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/smart-alarm-mvp/pi
Environment=SERVER_URL=http://localhost:5000
ExecStart=/usr/bin/python3 forwarder.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Then:
```bash
sudo systemctl enable forwarder
sudo systemctl start forwarder
```

Now everything starts automatically when the Pi powers on.


## Part 3: Linking the ESP32 to the API Key

### What You Need

- ESP32 board
- MAX30102 heart rate / SpO2 sensor
- Arduino IDE or PlatformIO
- USB cable

### Step 1: Install Arduino Libraries

In Arduino IDE, go to Sketch → Include Library → Manage Libraries. Install:
- `PubSubClient` by Nick O'Leary (MQTT)
- `SparkFun MAX3010x Pulse and Proximity Sensor Library`

### Step 2: Get Your API Key

1. Open `http://<pi-ip>:5000` in your browser
2. Type a username, hit GO
3. The API key appears on screen — copy it
4. Click anywhere to continue to the clock

### Step 3: Edit the Firmware

Open `esp32/esp32_wearable.ino` in Arduino IDE. Change these four lines at the top:

```cpp
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASS     = "YOUR_WIFI_PASSWORD";
const char* MQTT_SERVER   = "192.168.1.50";        // your Pi's IP
const char* API_KEY       = "a3f1b2c4-5d6e-7f8a";  // from step 2
```

### Step 4: Find Your Pi's IP

On the Pi, run:
```bash
hostname -I
```

Use the first IP address (usually 192.168.x.x).

### Step 5: Flash

1. Connect ESP32 to your computer via USB
2. In Arduino IDE: Tools → Board → ESP32 Dev Module
3. Tools → Port → select the COM/serial port
4. Click Upload

### Step 6: Verify

After flashing, open Serial Monitor (115200 baud). You should see:
```
Connecting to YOUR_WIFI_NAME...
WiFi connected. IP: 192.168.1.42
MQTT connecting...connected
Sensor ready.
Published: HR=72 SpO2=97.0
Published: HR=68 SpO2=98.0
```

And in the forwarder terminal:
```
  → HR=72 SpO2=97.0 [200]
  → HR=68 SpO2=98.0 [200]
```

And on the clock UI, the heart rate and SpO2 values update live.

### If the Sensor Isn't Working

- Check wiring: SDA → GPIO 21, SCL → GPIO 22, VIN → 3.3V, GND → GND
- The MAX30102 needs a finger pressed firmly on it to get readings
- No finger = `irValue < 50000` = the code skips publishing (this is intentional)

### Multiple Wearables

Each wearable gets a different API key:
1. Log in as "alice" → get alice's API key → flash to ESP #1
2. Log in as "bob" → get bob's API key → flash to ESP #2

Both publish to the same Pi's MQTT broker, but to different topics:
- ESP #1: `sensors/alice-api-key-uuid`
- ESP #2: `sensors/bob-api-key-uuid`

The forwarder handles both. The server separates them by API key.
