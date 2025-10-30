# backend/simulator.py
import threading, time, random
from ai_model.predictor import predictor, APP_TYPES
import copy
import math

TOTAL_LINK_Mbps = 100.0  # simulated physical link capacity

class FlowSim:
    def __init__(self):
        self._lock = threading.Lock()
        self.flows = {}  # id -> flow dict
        self.next_id = 1
        self.alpha = 0.35  # smoothing factor for EWMA of allocated share
        # seed with some flows
        for _ in range(6):
            self._add_random_flow()

        # start updater thread
        self._stop = False
        self.t = threading.Thread(target=self._updater, daemon=True)
        self.t.start()

    def _add_random_flow(self):
        tid = str(self.next_id)
        self.next_id += 1
        t = random.choice(APP_TYPES)
        usage = round(max(0.5, random.expovariate(1/12)), 2)
        congestion = min(1.0, random.random()*0.7 + 0.1)
        latency_sensitivity = {"video":0.6,"voip":0.95,"gaming":0.9,"file":0.2,"web":0.3}[t]
        packet_loss = random.random()*0.05
        active_users = random.randint(1,4)
        flow = {
            "id": tid,
            "app_name": f"{t}_{tid}",
            "app_type": t,
            "usage_mbps": usage,
            "congestion": congestion,
            "latency_sensitivity": latency_sensitivity,
            "packet_loss": packet_loss,
            "active_users": active_users,
            "allocated_share": 0.0,
            "allocated_mbps": 0.0,
            "ewma_share": 0.0
        }
        self.flows[tid] = flow

    def add_flow(self, flow):
        with self._lock:
            tid = str(self.next_id)
            self.next_id += 1
            flow_copy = copy.deepcopy(flow)
            flow_copy.update({
                "id": tid,
                "app_name": f"{flow_copy.get('app_type','app')}_{tid}",
                "allocated_share": 0.0,
                "allocated_mbps": 0.0,
                "ewma_share": 0.0
            })
            self.flows[tid] = flow_copy
            return self.flows[tid]

    def remove_flow(self, id_):
        with self._lock:
            if id_ in self.flows:
                del self.flows[id_]

    def _updater(self):
        while not self._stop:
            try:
                self.step()
            except Exception as e:
                print("simulator error:", e)
            time.sleep(1.0)

    def step(self):
        with self._lock:
            # randomly add/remove flows
            if random.random() < 0.15 and len(self.flows) < 14:
                self._add_random_flow()
            if random.random() < 0.05 and len(self.flows) > 3:
                rid = random.choice(list(self.flows.keys()))
                del self.flows[rid]

            # jitter usage and other metrics
            for f in self.flows.values():
                jitter = random.uniform(-0.7, 0.7)
                f["usage_mbps"] = max(0.1, round(f["usage_mbps"] + jitter, 2))
                # small fluctuations
                f["congestion"] = min(1.0, max(0.0, f["congestion"] + random.uniform(-0.03, 0.03)))
                f["packet_loss"] = min(0.2, max(0.0, f["packet_loss"] + random.uniform(-0.01, 0.01)))

            # run prediction on current flows
            flows_list = []
            for f in self.flows.values():
                flows_list.append({
                    "app_type": f["app_type"],
                    "usage_mbps": f["usage_mbps"],
                    "congestion": f["congestion"],
                    "latency_sensitivity": f["latency_sensitivity"],
                    "packet_loss": f["packet_loss"],
                    "active_users": f["active_users"]
                })
            preds = predictor.predict_batch(flows_list)

            # controller: compute weighted raw shares
            weights = {"High":3.0, "Medium":2.0, "Low":1.0}
            raw_shares = []
            for i, key in enumerate(list(self.flows.keys())):
                p = preds[i]
                w = weights.get(p["priority_class"], 1.0)
                raw = p["recommended_share"] * w
                raw_shares.append(raw)

            total_raw = sum(raw_shares) if raw_shares else 1.0
            if total_raw <= 0:
                total_raw = 1.0
            scale = 1.0 / total_raw if total_raw > 1.0 else 1.0

            # assign allocated_share and apply min guarantee & smoothing
            min_guarantee = 0.01  # 1% minimum
            keys = list(self.flows.keys())
            for i, k in enumerate(keys):
                f = self.flows[k]
                raw = raw_shares[i]
                allocated = raw * scale
                allocated = max(allocated, min_guarantee)
                # normalize if sum exceeds 1 after min guarantees
                # we'll fix later
                f["allocated_share_raw"] = allocated

            # fix normalization if sum >1
            s = sum(f["allocated_share_raw"] for f in self.flows.values())
            if s > 1.0:
                for f in self.flows.values():
                    f["allocated_share"] = f["allocated_share_raw"] / s
            else:
                for f in self.flows.values():
                    f["allocated_share"] = f["allocated_share_raw"]

            # smoothing ewma
            for f in self.flows.values():
                prev = f.get("ewma_share", f["allocated_share"])
                new = prev * (1 - self.alpha) + f["allocated_share"] * self.alpha
                f["ewma_share"] = new
                f["allocated_share_smoothed"] = new
                f["allocated_mbps"] = round(new * TOTAL_LINK_Mbps, 2)

    def snapshot(self):
        with self._lock:
            return [dict(v) for v in self.flows.values()]

    def stop(self):
        self._stop = True
        self.t.join(timeout=1.0)


# single simulator
sim = FlowSim()
