"""
Wearable Simulator — publishes fake HR + SpO2 to MQTT like a real ESP would.

Usage: python esp_simulator.py <api_key> [broker_host]
"""

import paho.mqtt.client as mqtt
import time, random, json, sys

if len(sys.argv) < 2:
    print("Usage: python esp_simulator.py <api_key> [broker_host]")
    sys.exit(1)

API_KEY = sys.argv[1]
BROKER = sys.argv[2] if len(sys.argv) > 2 else "localhost"
TOPIC = f"sensors/{API_KEY}"

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.connect(BROKER, 1883, keepalive=60)
client.loop_start()

print(f"Publishing to {TOPIC} on {BROKER}")

while True:
    data = {
        "sensor_id": "wrist_band_01",
        "heart_rate": round(random.gauss(68, 8), 1),
        "spo2": round(min(100, random.gauss(97, 1.5)), 1),
    }
    client.publish(TOPIC, json.dumps(data))
    print(f"  HR={data['heart_rate']}  SpO2={data['spo2']}")
    time.sleep(2)
