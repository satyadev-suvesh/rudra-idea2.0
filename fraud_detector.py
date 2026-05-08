"""
Rudra - 5-Pattern Parallel Fraud Detector
Runs five specialized detectors on the live graph:
1. Layering (FraudGT-inspired path scoring)
2. Round-tripping (cycle enumeration)
3. Structuring (sliding-window threshold analysis)
4. Dormant reactivation (Z-score spike)
5. KYC-profile mismatch (behavioral delta)

Uses XGBoost for ensemble scoring on transaction features.
"""

import numpy as np
import xgboost as xgb
from sklearn.preprocessing import StandardScaler
from collections import defaultdict
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional
import json
import math


class FraudScorer:
    """
    XGBoost-based fraud scoring model.
    Trained on transaction features extracted by the graph engine.
    """

    FEATURE_NAMES = [
        "sender_txn_count_1h", "sender_txn_amount_1h", "sender_unique_counterparties_1h",
        "sender_txn_count_6h", "sender_txn_amount_6h", "sender_unique_counterparties_6h",
        "sender_txn_count_24h", "sender_txn_amount_24h", "sender_unique_counterparties_24h",
        "sender_txn_count_7d", "sender_txn_amount_7d", "sender_unique_counterparties_7d",
        "sender_amount_zscore",
        "receiver_txn_count_1h", "receiver_txn_amount_1h",
        "receiver_txn_count_6h", "receiver_txn_amount_6h",
        "receiver_txn_count_24h", "receiver_txn_amount_24h",
        "receiver_txn_count_7d", "receiver_txn_amount_7d",
        "receiver_amount_zscore",
        "amount_to_income_ratio",
        "sender_out_degree", "sender_in_degree",
        "receiver_out_degree", "receiver_in_degree",
        "sender_channel_count", "sender_counterparty_count",
    ]

    def __init__(self):
        self.model = None
        self.scaler = StandardScaler()
        self.is_trained = False

    def _features_to_array(self, features: dict) -> np.ndarray:
        """Convert feature dict to numpy array."""
        arr = []
        for name in self.FEATURE_NAMES:
            val = features.get(name, 0)
            if isinstance(val, bool):
                val = int(val)
            arr.append(float(val))
        return np.array(arr)

    def train(self, feature_list: List[dict], labels: List[int]):
        """Train the XGBoost model on labeled transaction features."""
        X = np.array([self._features_to_array(f) for f in feature_list])
        y = np.array(labels)

        # Handle class imbalance
        n_pos = sum(y)
        n_neg = len(y) - n_pos
        scale_pos_weight = max(n_neg / max(n_pos, 1), 1)

        X_scaled = self.scaler.fit_transform(X)

        self.model = xgb.XGBClassifier(
            n_estimators=100,
            max_depth=6,
            learning_rate=0.1,
            scale_pos_weight=scale_pos_weight,
            use_label_encoder=False,
            eval_metric="logloss",
            random_state=42,
        )
        self.model.fit(X_scaled, y)
        self.is_trained = True

    def predict(self, features: dict) -> Tuple[float, bool]:
        """Predict fraud probability for a transaction."""
        if not self.is_trained:
            return 0.0, False

        X = self._features_to_array(features).reshape(1, -1)
        X_scaled = self.scaler.transform(X)
        prob = float(self.model.predict_proba(X_scaled)[0][1])
        is_fraud = prob > 0.5
        return prob, is_fraud


class PatternDetector:
    """
    Orchestrates the 5 parallel fraud pattern detectors.
    Combines graph-structural analysis with ML scoring.
    """

    def __init__(self, graph_engine):
        self.graph = graph_engine
        self.scorer = FraudScorer()
        self.alerts = []
        self.alert_id_counter = 0

        # Detection thresholds
        self.structuring_threshold = 1000000  # 10 lakh INR
        self.dormant_threshold_days = 90
        self.kyc_ratio_threshold = 5.0
        self.velocity_threshold = 10  # txns per hour
        self.zscore_threshold = 2.5

    def train_model(self, features_with_labels: List[Tuple[dict, int]]):
        """Train the fraud scoring model."""
        features = [f for f, _ in features_with_labels]
        labels = [l for _, l in features_with_labels]
        self.scorer.train(features, labels)

    def run_all_detectors(self) -> Dict[str, List[dict]]:
        """Run all 5 detectors and return consolidated results."""
        results = {
            "layering": self._detect_layering(),
            "round_tripping": self._detect_round_tripping(),
            "structuring": self._detect_structuring(),
            "dormant_reactivation": self._detect_dormant_reactivation(),
            "kyc_mismatch": self._detect_kyc_mismatch(),
        }

        # Generate alerts
        for fraud_type, detections in results.items():
            for detection in detections:
                self._create_alert(fraud_type, detection)

        return results

    def score_transaction(self, features: dict) -> dict:
        """Score a single transaction using the ML model + heuristics."""
        ml_score, ml_fraud = self.scorer.predict(features)

        # Heuristic scores
        heuristic_flags = []

        # Velocity check
        if features.get("sender_txn_count_1h", 0) > self.velocity_threshold:
            heuristic_flags.append("high_velocity")

        # Z-score check
        if abs(features.get("sender_amount_zscore", 0)) > self.zscore_threshold:
            heuristic_flags.append("amount_anomaly")

        # Income ratio check
        if features.get("amount_to_income_ratio", 0) > self.kyc_ratio_threshold:
            heuristic_flags.append("kyc_mismatch")

        # Dormant check
        if features.get("sender_is_dormant", False) and features.get("sender_txn_count_24h", 0) > 3:
            heuristic_flags.append("dormant_reactivation")

        # Combined score
        heuristic_score = min(len(heuristic_flags) * 0.2, 0.8)
        combined_score = max(ml_score, heuristic_score)

        return {
            "txn_id": features.get("txn_id", ""),
            "ml_score": round(ml_score, 4),
            "heuristic_score": round(heuristic_score, 4),
            "combined_score": round(combined_score, 4),
            "is_suspicious": combined_score > 0.5,
            "flags": heuristic_flags,
        }

    def _detect_layering(self) -> List[dict]:
        """Detect layering patterns using graph path analysis."""
        paths = self.graph.find_layering_paths(min_hops=3, max_hops=7)
        detections = []
        for p in paths:
            detections.append({
                "pattern": "layering",
                "severity": "HIGH",
                "accounts_involved": p["path"],
                "hops": p["hops"],
                "total_amount": p["total_amount"],
                "time_span_seconds": p["time_span_seconds"],
                "description": f"Rapid {p['hops']}-hop fund movement of Rs.{p['total_amount']:,.2f} in {p['time_span_seconds']/60:.0f} minutes",
            })
        return detections

    def _detect_round_tripping(self) -> List[dict]:
        """Detect round-tripping using cycle enumeration."""
        cycles = self.graph.find_cycles(max_length=6)
        detections = []
        for cycle in cycles:
            # Calculate total amount in cycle
            total = 0
            for i in range(len(cycle)):
                u = cycle[i]
                v = cycle[(i + 1) % len(cycle)]
                if self.graph.G.has_edge(u, v):
                    for _, data in self.graph.G[u][v].items():
                        total += data.get("amount", 0)

            if total > 50000:  # Only flag significant cycles
                detections.append({
                    "pattern": "round_tripping",
                    "severity": "HIGH",
                    "accounts_involved": cycle,
                    "cycle_length": len(cycle),
                    "total_amount": total,
                    "description": f"Circular fund flow of Rs.{total:,.2f} through {len(cycle)} accounts",
                })
        return detections

    def _detect_structuring(self) -> List[dict]:
        """Detect structuring patterns."""
        raw_alerts = self.graph.detect_structuring(
            threshold=self.structuring_threshold, window_hours=24
        )
        detections = []
        for alert in raw_alerts:
            detections.append({
                "pattern": "structuring",
                "severity": "MEDIUM",
                "accounts_involved": [alert["account_id"]],
                "txn_count": alert["txn_count"],
                "total_amount": alert["total_amount"],
                "max_single_txn": alert["max_single"],
                "description": f"Account {alert['account_id']} split Rs.{alert['total_amount']:,.2f} into {alert['txn_count']} sub-threshold transactions",
            })
        return detections

    def _detect_dormant_reactivation(self) -> List[dict]:
        """Detect dormant account reactivation."""
        raw_alerts = self.graph.detect_dormant_reactivation()
        detections = []
        for alert in raw_alerts:
            detections.append({
                "pattern": "dormant_reactivation",
                "severity": "MEDIUM",
                "accounts_involved": [alert["account_id"]],
                "txn_count": alert["txn_count"],
                "total_amount": alert["total_amount"],
                "description": f"Dormant account {alert['account_id']} reactivated with {alert['txn_count']} transactions totaling Rs.{alert['total_amount']:,.2f}",
            })
        return detections

    def _detect_kyc_mismatch(self) -> List[dict]:
        """Detect KYC profile mismatches."""
        raw_alerts = self.graph.detect_kyc_mismatch(self.kyc_ratio_threshold)
        detections = []
        for alert in raw_alerts:
            detections.append({
                "pattern": "kyc_mismatch",
                "severity": "HIGH",
                "accounts_involved": [alert["account_id"]],
                "name": alert["name"],
                "occupation": alert["occupation"],
                "monthly_income": alert["monthly_income"],
                "max_transaction": alert["max_transaction"],
                "ratio": alert["ratio"],
                "description": f"{alert['name']} ({alert['occupation']}, income Rs.{alert['monthly_income']:,.0f}) made transaction of Rs.{alert['max_transaction']:,.2f} ({alert['ratio']}x income)",
            })
        return detections

    def _create_alert(self, fraud_type: str, detection: dict):
        """Create a formal alert from a detection."""
        self.alert_id_counter += 1
        alert = {
            "alert_id": f"ALT{self.alert_id_counter:05d}",
            "timestamp": datetime.now().isoformat(),
            "fraud_type": fraud_type,
            "severity": detection.get("severity", "MEDIUM"),
            "status": "NEW",
            "accounts_involved": detection.get("accounts_involved", []),
            "description": detection.get("description", ""),
            "details": {k: v for k, v in detection.items() if k not in ["description", "accounts_involved", "severity", "pattern"]},
        }
        self.alerts.append(alert)
        return alert

    def get_alerts(self, status=None, severity=None) -> List[dict]:
        """Get alerts, optionally filtered."""
        alerts = self.alerts
        if status:
            alerts = [a for a in alerts if a["status"] == status]
        if severity:
            alerts = [a for a in alerts if a["severity"] == severity]
        return alerts

    def get_detection_summary(self) -> dict:
        """Get summary of all detections."""
        summary = {
            "total_alerts": len(self.alerts),
            "by_type": defaultdict(int),
            "by_severity": defaultdict(int),
            "total_suspicious_amount": 0,
        }
        for alert in self.alerts:
            summary["by_type"][alert["fraud_type"]] += 1
            summary["by_severity"][alert["severity"]] += 1
            details = alert.get("details", {})
            summary["total_suspicious_amount"] += details.get("total_amount", 0)

        summary["by_type"] = dict(summary["by_type"])
        summary["by_severity"] = dict(summary["by_severity"])
        return summary
