# backend/app.py
from flask import Flask, jsonify, request, send_from_directory, make_response
from flask_cors import CORS
from simulator import sim, TOTAL_LINK_Mbps
from ai_model.predictor import predictor
import jwt
import datetime
import io
import csv

SECRET = "supersecret-snb0"  # change for production
TOKEN_EXP_MIN = 720

app = Flask(__name__, static_folder="static", static_url_path="/static")
CORS(app)

# Serve index / dashboard
@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/dashboard")
def dashboard():
    return send_from_directory("static", "dashboard.html")

# simple login
@app.route("/api/login", methods=["POST"])
def login():
    data = request.json or {}
    username = data.get("username")
    password = data.get("password")
    # VERY simple auth for prototype
    if username == "admin" and password == "password":
        payload = {"user": username, "exp": datetime.datetime.utcnow() + datetime.timedelta(minutes=TOKEN_EXP_MIN)}
        token = jwt.encode(payload, SECRET, algorithm="HS256")
        return jsonify({"token": token})
    return jsonify({"error":"invalid credentials"}), 401

def check_auth(req):
    token = None
    hdr = req.headers.get("Authorization","")
    if hdr.startswith("Bearer "):
        token = hdr.split(" ",1)[1].strip()
    if not token:
        return False
    try:
        jwt.decode(token, SECRET, algorithms=["HS256"])
        return True
    except Exception:
        return False

# live flows snapshot
@app.route("/api/live", methods=["GET"])
def api_live():
    # optional simple auth
    # if not check_auth(request): return jsonify({"error":"unauthenticated"}), 401
    data = sim.snapshot()
    # remove internal raw fields
    for f in data:
        f.pop("allocated_share_raw", None)
    return jsonify({
        "total_link_mbps": TOTAL_LINK_Mbps,
        "flows": data
    })

# add a new flow (simulate new app)
@app.route("/api/add", methods=["POST"])
def api_add():
    body = request.json or {}
    # allow simple fields for a new flow
    flow = {
        "app_type": body.get("app_type", "video"),
        "usage_mbps": float(body.get("usage_mbps", 5.0)),
        "congestion": float(body.get("congestion", 0.2)),
        "latency_sensitivity": float(body.get("latency_sensitivity", 0.5)),
        "packet_loss": float(body.get("packet_loss", 0.0)),
        "active_users": int(body.get("active_users", 1))
    }
    f = sim.add_flow(flow)
    return jsonify(f)

# ad-hoc predict for arbitrary list of flows (good for UI)
@app.route("/api/predict", methods=["POST"])
def api_predict():
    body = request.json or {}
    flows = body.get("flows")
    if not flows:
        return jsonify({"error":"flows required"}), 400
    preds = predictor.predict_batch(flows)
    # now compute allocation using same controller as simulator (weights/normalize/min)
    weights = {"High":3.0, "Medium":2.0, "Low":1.0}
    raw_shares = []
    for p in preds:
        w = weights.get(p["priority_class"], 1.0)
        raw_shares.append(p["recommended_share"] * w)
    total_raw = sum(raw_shares) if raw_shares else 1.0
    scale = 1.0 / total_raw if total_raw > 1.0 else 1.0
    min_guarantee = 0.01
    allocated = []
    for raw in raw_shares:
        a = max(raw*scale, min_guarantee)
        allocated.append(a)
    # re-normalize if needed
    s = sum(allocated)
    if s > 1.0:
        allocated = [a/s for a in allocated]
    out = []
    for i, p in enumerate(preds):
        out.append({
            "priority_class": p["priority_class"],
            "recommended_share": p["recommended_share"],
            "allocated_share": allocated[i],
            "allocated_mbps": round(allocated[i] * TOTAL_LINK_Mbps, 2)
        })
    return jsonify(out)

# export CSV of current flows
@app.route("/api/report", methods=["GET"])
def api_report():
    data = sim.snapshot()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id","app_name","app_type","usage_mbps","congestion","latency_sensitivity","packet_loss","active_users","allocated_mbps"])
    for f in data:
        writer.writerow([f["id"], f["app_name"], f["app_type"], f["usage_mbps"], f["congestion"], f["latency_sensitivity"], f["packet_loss"], f["active_users"], f.get("allocated_mbps",0)])
    resp = make_response(output.getvalue())
    resp.headers["Content-Disposition"] = "attachment; filename=snbo_report.csv"
    resp.headers["Content-Type"] = "text/csv"
    return resp

if __name__ == "__main__":
    print("Starting SNBO backend (train-on-start). Visit http://localhost:5000/")
    app.run(host="0.0.0.0", port=5000, debug=True)
