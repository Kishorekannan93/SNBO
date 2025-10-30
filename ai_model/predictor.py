# backend/model/predictor.py
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, GradientBoostingRegressor
from sklearn.preprocessing import OneHotEncoder
from sklearn.model_selection import train_test_split
import joblib
import os

# App types we'll support
APP_TYPES = ["video", "voip", "gaming", "file", "web"]

class Predictor:
    def __init__(self):
        self.enc = OneHotEncoder(sparse_output=False, handle_unknown="ignore")
        # train a synthetic dataset
        self._train_models()

    def _make_synthetic_row(self, n=10000, random_state=42):
        rng = np.random.RandomState(random_state)
        app_type = rng.choice(APP_TYPES, size=n, p=[0.35, 0.15, 0.1, 0.25, 0.15])
        usage_mbps = np.clip(rng.exponential(scale=10, size=n), 0.1, 200)
        congestion = rng.beta(2,5, size=n)  # 0..1
        latency_sensitivity = np.zeros(n)
        packet_loss = rng.beta(1,20,size=n)
        active_users = rng.poisson(2, size=n) + 1

        # heuristics for latency sensitivity:
        for i, t in enumerate(app_type):
            if t == "voip": latency_sensitivity[i] = 0.95
            elif t == "gaming": latency_sensitivity[i] = 0.9
            elif t == "video": latency_sensitivity[i] = 0.6
            elif t == "file": latency_sensitivity[i] = 0.2
            else: latency_sensitivity[i] = 0.3

        df = pd.DataFrame({
            "app_type": app_type,
            "usage_mbps": usage_mbps,
            "congestion": congestion,
            "latency_sensitivity": latency_sensitivity,
            "packet_loss": packet_loss,
            "active_users": active_users
        })
        # produce labels using heuristics + noise
        priority_score = (df.latency_sensitivity * 2.0 +
                          (df.usage_mbps / (df.usage_mbps.max()+1)) * 0.8 -
                          df.packet_loss * 1.2 -
                          df.congestion * 0.5 +
                          (1.0 / (df.active_users + 0.5)) * 0.2)
        # map to classes
        pri_numeric = priority_score + rng.normal(scale=0.1, size=n)
        bins = np.quantile(pri_numeric, [0.33, 0.66])
        priority_class = np.where(pri_numeric <= bins[0], "Low",
                          np.where(pri_numeric <= bins[1], "Medium", "High"))
        # recommended share (regressor target) - create in 0..1
        recommended_share = np.clip((priority_score - priority_score.min()) /
                                    (priority_score.max() - priority_score.min()), 0.01, 0.85)
        df["priority_class"] = priority_class
        df["recommended_share"] = recommended_share
        return df

    def _train_models(self):
        # create dataset
        df = self._make_synthetic_row(n=12000)
        X_cat = df[["app_type"]]
        X_num = df[["usage_mbps", "congestion", "latency_sensitivity", "packet_loss", "active_users"]]
        self.enc.fit(X_cat)
        X_cat_o = self.enc.transform(X_cat)
        X = np.hstack([X_cat_o, X_num.values])
        y_cls = df["priority_class"]
        y_reg = df["recommended_share"].values

        X_train, X_test, y_cls_train, y_cls_test, y_reg_train, y_reg_test = train_test_split(
            X, y_cls, y_reg, test_size=0.15, random_state=42)

        # classifier
        self.clf = RandomForestClassifier(n_estimators=100, random_state=42, n_jobs=1)
        self.clf.fit(X_train, y_cls_train)

        # regressor
        self.reg = GradientBoostingRegressor(n_estimators=100, random_state=42)
        self.reg.fit(X_train, y_reg_train)

    def _featurize(self, flows):
        # flows: list of dicts with keys: app_type, usage_mbps, congestion, latency_sensitivity, packet_loss, active_users
        df = pd.DataFrame(flows)
        # ensure columns exist
        for c in ["usage_mbps", "congestion", "latency_sensitivity", "packet_loss", "active_users"]:
            if c not in df.columns:
                df[c] = 0.0
        if "app_type" not in df.columns:
            df["app_type"] = "web"
        X_cat_o = self.enc.transform(df[["app_type"]])
        X_num = df[["usage_mbps", "congestion", "latency_sensitivity", "packet_loss", "active_users"]].values
        X = np.hstack([X_cat_o, X_num])
        return df, X

    def predict_batch(self, flows):
        # returns list of dicts with priority_class and recommended_share
        df, X = self._featurize(flows)
        pred_cls = self.clf.predict(X)
        pred_share = self.reg.predict(X)
        # sanitize
        pred_share = np.clip(pred_share, 0.01, 0.9)
        out = []
        for i in range(len(flows)):
            out.append({
                "priority_class": str(pred_cls[i]),
                "recommended_share": float(pred_share[i])
            })
        return out

# singleton predictor (train-on-import)
predictor = Predictor()
