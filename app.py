"""
Smart Alarm — Flask Server
Receives sensor data from Pi forwarder, runs classifier, serves clock UI.
"""

from flask import Flask, request, jsonify, session, send_from_directory, Response
from flask_sqlalchemy import SQLAlchemy
import os, csv, io, subprocess, json, uuid
from datetime import datetime
from threading import Lock

app = Flask(__name__, static_folder="static")
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")

db_url = os.environ.get("DATABASE_URL", "sqlite:///alarm.db")
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = db_url

db = SQLAlchemy(app)
CLASSIFIER = os.path.join(os.path.dirname(__file__), "classifier.py")


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    api_key = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    alarm_time = db.Column(db.String(5), default="")
    alarm_enabled = db.Column(db.Boolean, default=False)


class Reading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    sensor_id = db.Column(db.String(50))
    heart_rate = db.Column(db.Float)
    spo2 = db.Column(db.Float)


# Per-user alarm state (in-memory)
_alarms = {}
_lock = Lock()

def get_alarm(user_id):
    with _lock:
        if user_id not in _alarms:
            _alarms[user_id] = {"active": False, "reason": "", "last_classification": ""}
        return _alarms[user_id]


# ---------------------------------------------------------------------------
# Sensor ingestion — Pi forwarder POSTs here
# ---------------------------------------------------------------------------
@app.route("/api/sensor", methods=["POST"])
def receive_sensor():
    data = request.get_json(force=True)
    api_key = data.get("api_key")
    if not api_key:
        return jsonify({"error": "missing api_key"}), 400

    user = User.query.filter_by(api_key=api_key).first()
    if not user:
        return jsonify({"error": "invalid api_key"}), 403

    reading = Reading(
        user_id=user.id,
        sensor_id=data.get("sensor_id", "unknown"),
        heart_rate=data.get("heart_rate"),
        spo2=data.get("spo2"),
    )
    db.session.add(reading)
    db.session.commit()

    classification = run_classifier(user.id)
    decide_alarm(user, classification)
    return jsonify({"status": "ok", "classification": classification})


# ---------------------------------------------------------------------------
# Classifier bridge
# ---------------------------------------------------------------------------
def run_classifier(user_id):
    if not os.path.exists(CLASSIFIER):
        return {"label": "normal", "confidence": 0.0}

    readings = Reading.query.filter_by(user_id=user_id).order_by(Reading.id.desc()).limit(50).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["timestamp", "sensor_id", "heart_rate", "spo2"])
    for r in reversed(readings):
        writer.writerow([r.timestamp, r.sensor_id, r.heart_rate, r.spo2])

    tmp_path = f"/tmp/sensor_{user_id}.csv"
    with open(tmp_path, "w") as f:
        f.write(buf.getvalue())

    try:
        result = subprocess.run(
            ["python3", CLASSIFIER, tmp_path],
            capture_output=True, text=True, timeout=30,
        )
        return json.loads(result.stdout.strip().splitlines()[-1])
    except Exception as e:
        print(f"[classifier] {e}")
        return {"label": "error", "confidence": 0.0}


# ---------------------------------------------------------------------------
# Alarm logic
# ---------------------------------------------------------------------------
def decide_alarm(user, classification):
    label = classification.get("label", "normal")
    alarm = get_alarm(user.id)
    now = datetime.now().strftime("%H:%M")

    with _lock:
        alarm["last_classification"] = label
        if label == "wake":
            alarm["active"] = True
            alarm["reason"] = f"Classifier: {label}"
        elif user.alarm_enabled and user.alarm_time == now:
            alarm["active"] = True
            alarm["reason"] = "Scheduled alarm"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
@app.route("/api/login", methods=["POST"])
def login():
    username = request.get_json().get("username", "").strip().lower()
    if not username:
        return jsonify({"error": "need a username"}), 400
    user = User.query.filter_by(username=username).first()
    if not user:
        user = User(username=username)
        db.session.add(user)
        db.session.commit()
    session["user_id"] = user.id
    return jsonify({"username": user.username, "api_key": user.api_key})


@app.route("/api/me")
def me():
    uid = session.get("user_id")
    if not uid:
        return jsonify({"logged_in": False}), 401
    user = db.session.get(User, uid)
    if not user:
        return jsonify({"logged_in": False}), 401
    return jsonify({"logged_in": True, "username": user.username, "api_key": user.api_key})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"status": "ok"})


# ---------------------------------------------------------------------------
# Frontend API
# ---------------------------------------------------------------------------
def require_login():
    uid = session.get("user_id")
    if not uid:
        return None, (jsonify({"error": "not logged in"}), 401)
    return uid, None


@app.route("/api/status")
def status():
    uid, err = require_login()
    if err: return err
    user = db.session.get(User, uid)
    alarm = get_alarm(uid)
    return jsonify({
        **alarm,
        "alarm_time": user.alarm_time,
        "alarm_enabled": user.alarm_enabled,
        "server_time": datetime.now().isoformat(),
    })


@app.route("/api/alarm/set", methods=["POST"])
def set_alarm():
    uid, err = require_login()
    if err: return err
    data = request.get_json()
    user = db.session.get(User, uid)
    user.alarm_time = data.get("time", "")
    user.alarm_enabled = data.get("enabled", False)
    db.session.commit()
    return jsonify({"status": "ok"})


@app.route("/api/alarm/dismiss", methods=["POST"])
def dismiss_alarm():
    uid, err = require_login()
    if err: return err
    alarm = get_alarm(uid)
    with _lock:
        alarm["active"] = False
        alarm["reason"] = ""
    return jsonify({"status": "dismissed"})


@app.route("/api/data/recent")
def recent_data():
    uid, err = require_login()
    if err: return err
    readings = Reading.query.filter_by(user_id=uid).order_by(Reading.id.desc()).limit(20).all()
    return jsonify([{
        "timestamp": r.timestamp.isoformat(),
        "sensor_id": r.sensor_id,
        "heart_rate": r.heart_rate,
        "spo2": r.spo2,
    } for r in reversed(readings)])


@app.route("/api/data/export.csv")
def export_csv():
    uid, err = require_login()
    if err: return err
    readings = Reading.query.filter_by(user_id=uid).order_by(Reading.id).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["timestamp", "sensor_id", "heart_rate", "spo2"])
    for r in readings:
        writer.writerow([r.timestamp, r.sensor_id, r.heart_rate, r.spo2])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=sensor_data.csv"})


# ---------------------------------------------------------------------------
# Test classification endpoint
# ---------------------------------------------------------------------------
@app.route("/api/test/classify", methods=["POST"])
def test_classify():
    """Pass raw features + method + threshold, get classification back."""
    from classifier import classify_features
    data = request.get_json(force=True)
    result = classify_features(
        osat=float(data.get("osat", 0)),
        hrExpandZ=float(data.get("hrExpandZ", 0)),
        hrExpandResid=float(data.get("hrExpandResid", 0)),
        hrRollVar_500=float(data.get("hrRollVar_500", 0)),
        method=data.get("method", None),
        threshold=float(data["threshold"]) if "threshold" in data else None,
    )
    return jsonify(result)


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/test")
def test_page():
    return send_from_directory("static", "test.html")


with app.app_context():
    db.create_all()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
