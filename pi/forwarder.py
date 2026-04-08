"""
Pi Forwarder — subscribes to MQTT, forwards to the Flask app.

Usage: python forwarder.py
Config via environment variables or edit the defaults below.
"""

import paho.mqtt.client as mqtt
import requests, json, os, time

# Where to forward data (Docker on this Pi by default)
SERVER_URL = os.environ.get("SERVER_URL", "http://localhost:5000") + "/api/sensor"

# Local MQTT broker
MQTT_BROKER = os.environ.get("MQTT_BROKER", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", 1883))
MQTT_TOPIC = "sensors/#"


def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        client.subscribe(MQTT_TOPIC)
        print(f"[forwarder] Listening on {MQTT_TOPIC}")
    else:
        print(f"[forwarder] MQTT connect failed: {rc}")


def on_message(client, userdata, msg):
    try:
        api_key = msg.topic.split("/")[-1]
        data = json.loads(msg.payload.decode())
        data["api_key"] = api_key

        r = requests.post(SERVER_URL, json=data, timeout=10)
        print(f"  -> HR={data.get('heart_rate')} SpO2={data.get('spo2')} [{r.status_code}]")

    except requests.ConnectionError:
        print(f"  x Can't reach {SERVER_URL}")
    except Exception as e:
        print(f"  x {e}")


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

print(f"[forwarder] MQTT {MQTT_BROKER}:{MQTT_PORT} -> {SERVER_URL}")

while True:
    try:
        client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
        client.loop_forever()
    except Exception as e:
        print(f"[forwarder] Reconnecting in 5s... ({e})")
        time.sleep(5)
