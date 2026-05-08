"""
Rudra - Live Fund Flow Graph Engine
Builds and maintains a heterogeneous transaction graph.
Nodes: accounts, merchants, branches
Edges: transactions with amount, timestamp, channel metadata
Supports incremental updates (simulating Pathway streaming).
"""

import networkx as nx
import numpy as np
from collections import defaultdict
from datetime import datetime, timedelta
from typing import List, Dict, Tuple, Optional, Set
import json
import math


class FundFlowGraph:
    """
    Live heterogeneous graph for tracking fund flows.
    Updated incrementally per transaction.
    """

    def __init__(self):
        self.G = nx.MultiDiGraph()
        self.account_profiles = {}
        self.branch_data = {}

        # Temporal windows for feature engineering
        self.txn_history = defaultdict(list)  # account_id -> list of txns
        self.velocity_windows = {
            "1h": timedelta(hours=1),
            "6h": timedelta(hours=6),
            "24h": timedelta(hours=24),
            "7d": timedelta(days=7),
        }

        # Running stats for Z-score computation
        self.account_stats = defaultdict(lambda: {
            "txn_count": 0,
            "total_amount": 0.0,
            "amounts": [],
            "timestamps": [],
            "mean_amount": 0.0,
            "std_amount": 0.0,
            "last_active": None,
            "dormant_days": 0,
            "channels_used": set(),
            "counterparties": set(),
        })

        # Alert tracking
        self.alerts = []

    def add_account(self, account_data: dict):
        """Add or update an account node."""
        acc_id = account_data["account_id"]
        self.G.add_node(acc_id, **{
            "type": "account",
            "name": account_data.get("name", ""),
            "branch_id": account_data.get("branch_id", ""),
            "account_type": account_data.get("account_type", ""),
            "occupation": account_data.get("occupation", ""),
            "monthly_income": account_data.get("monthly_income", 0),
            "age": account_data.get("age", 0),
            "kyc_verified": account_data.get("kyc_verified", True),
            "is_dormant": account_data.get("is_dormant", False),
            "risk_label": account_data.get("risk_label", "clean"),
            "created_date": account_data.get("created_date", ""),
        })
        self.account_profiles[acc_id] = account_data

    def add_branch(self, branch_data: dict):
        """Add a branch node."""
        br_id = branch_data["id"]
        self.G.add_node(br_id, **{
            "type": "branch",
            "name": branch_data.get("name", ""),
            "city": branch_data.get("city", ""),
            "state": branch_data.get("state", ""),
        })
        self.branch_data[br_id] = branch_data

    def ingest_transaction(self, txn: dict) -> dict:
        """
        Ingest a single transaction and update the graph.
        Returns computed features for this transaction.
        """
        sender = txn["sender_account"]
        receiver = txn["receiver_account"]
        amount = txn["amount"]
        timestamp = txn["timestamp"]
        channel = txn["channel"]
        txn_id = txn["txn_id"]

        if isinstance(timestamp, str):
            ts = datetime.fromisoformat(timestamp)
        else:
            ts = timestamp

        # Add edge to graph
        self.G.add_edge(sender, receiver, key=txn_id, **{
            "amount": amount,
            "timestamp": timestamp,
            "channel": channel,
            "branch_id": txn.get("branch_id", ""),
            "txn_id": txn_id,
            "description": txn.get("description", ""),
        })

        # Update running stats for sender
        self._update_account_stats(sender, amount, ts, channel, receiver, "out")
        # Update running stats for receiver
        self._update_account_stats(receiver, amount, ts, channel, sender, "in")

        # Store in history
        self.txn_history[sender].append({
            "txn_id": txn_id, "amount": amount, "timestamp": ts,
            "counterparty": receiver, "direction": "out", "channel": channel
        })
        self.txn_history[receiver].append({
            "txn_id": txn_id, "amount": amount, "timestamp": ts,
            "counterparty": sender, "direction": "in", "channel": channel
        })

        # Compute features
        features = self._compute_features(sender, receiver, amount, ts, channel)
        features["txn_id"] = txn_id
        return features

    def _update_account_stats(self, account_id, amount, ts, channel, counterparty, direction):
        stats = self.account_stats[account_id]
        stats["txn_count"] += 1
        stats["total_amount"] += amount
        stats["amounts"].append(amount)
        stats["timestamps"].append(ts)
        stats["channels_used"].add(channel)
        stats["counterparties"].add(counterparty)

        # Update running mean/std
        n = len(stats["amounts"])
        stats["mean_amount"] = stats["total_amount"] / n
        if n > 1:
            variance = sum((a - stats["mean_amount"]) ** 2 for a in stats["amounts"]) / (n - 1)
            stats["std_amount"] = math.sqrt(variance)

        # Dormancy check
        if stats["last_active"]:
            stats["dormant_days"] = (ts - stats["last_active"]).days
        stats["last_active"] = ts

    def _compute_features(self, sender, receiver, amount, ts, channel) -> dict:
        """Compute windowed features for a transaction."""
        features = {}
        sender_stats = self.account_stats[sender]
        receiver_stats = self.account_stats[receiver]

        # Sender features
        sender_hist = self.txn_history[sender]
        for window_name, window_delta in self.velocity_windows.items():
            cutoff = ts - window_delta
            recent = [t for t in sender_hist if t["timestamp"] >= cutoff]
            features[f"sender_txn_count_{window_name}"] = len(recent)
            features[f"sender_txn_amount_{window_name}"] = sum(t["amount"] for t in recent)
            features[f"sender_unique_counterparties_{window_name}"] = len(set(t["counterparty"] for t in recent))

        # Z-score for this transaction amount (sender perspective)
        if sender_stats["std_amount"] > 0:
            features["sender_amount_zscore"] = (amount - sender_stats["mean_amount"]) / sender_stats["std_amount"]
        else:
            features["sender_amount_zscore"] = 0.0

        # Receiver features
        receiver_hist = self.txn_history[receiver]
        for window_name, window_delta in self.velocity_windows.items():
            cutoff = ts - window_delta
            recent = [t for t in receiver_hist if t["timestamp"] >= cutoff]
            features[f"receiver_txn_count_{window_name}"] = len(recent)
            features[f"receiver_txn_amount_{window_name}"] = sum(t["amount"] for t in recent)

        # Z-score for receiver
        if receiver_stats["std_amount"] > 0:
            features["receiver_amount_zscore"] = (amount - receiver_stats["mean_amount"]) / receiver_stats["std_amount"]
        else:
            features["receiver_amount_zscore"] = 0.0

        # KYC profile check
        sender_profile = self.account_profiles.get(sender, {})
        monthly_income = sender_profile.get("monthly_income", 50000)
        features["amount_to_income_ratio"] = amount / max(monthly_income, 1)
        features["sender_is_dormant"] = sender_profile.get("is_dormant", False)
        features["sender_dormant_days"] = sender_stats.get("dormant_days", 0)
        features["sender_kyc_verified"] = sender_profile.get("kyc_verified", True)

        # Graph structural features
        features["sender_out_degree"] = self.G.out_degree(sender)
        features["sender_in_degree"] = self.G.in_degree(sender)
        features["receiver_out_degree"] = self.G.out_degree(receiver)
        features["receiver_in_degree"] = self.G.in_degree(receiver)

        # Channel diversity
        features["sender_channel_count"] = len(sender_stats["channels_used"])
        features["sender_counterparty_count"] = len(sender_stats["counterparties"])

        return features

    def find_cycles(self, max_length=6) -> List[List[str]]:
        """Find cycles in the graph (round-tripping detection)."""
        cycles = []
        try:
            simple_G = nx.DiGraph()
            for u, v, data in self.G.edges(data=True):
                if simple_G.has_edge(u, v):
                    existing = simple_G[u][v].get("total_amount", 0)
                    simple_G[u][v]["total_amount"] = existing + data.get("amount", 0)
                    simple_G[u][v]["count"] = simple_G[u][v].get("count", 0) + 1
                else:
                    simple_G.add_edge(u, v, total_amount=data.get("amount", 0), count=1)

            for cycle in nx.simple_cycles(simple_G, length_bound=max_length):
                if len(cycle) >= 3:
                    cycles.append(cycle)
        except Exception:
            pass
        return cycles

    def find_layering_paths(self, min_hops=3, max_hops=7) -> List[dict]:
        """
        Detect rapid multi-hop fund movement (layering).
        Look for chains where money moves through multiple accounts quickly.
        """
        layering_paths = []
        simple_G = nx.DiGraph()
        edge_times = {}

        for u, v, key, data in self.G.edges(data=True, keys=True):
            ts = data.get("timestamp", "")
            amt = data.get("amount", 0)
            if not simple_G.has_edge(u, v):
                simple_G.add_edge(u, v)
                edge_times[(u, v)] = []
            edge_times[(u, v)].append({"timestamp": ts, "amount": amt, "txn_id": key})

        # Find paths of length >= min_hops
        account_nodes = [n for n, d in self.G.nodes(data=True) if d.get("type") == "account"]

        checked = set()
        for source in account_nodes:
            if source in checked:
                continue
            try:
                for target in account_nodes:
                    if source == target:
                        continue
                    paths = list(nx.all_simple_paths(simple_G, source, target, cutoff=max_hops))
                    for path in paths:
                        if len(path) >= min_hops + 1:
                            # Check if transactions happened in rapid succession
                            times = []
                            total_amount = 0
                            for i in range(len(path) - 1):
                                edge_key = (path[i], path[i + 1])
                                if edge_key in edge_times:
                                    for et in edge_times[edge_key]:
                                        times.append(et["timestamp"])
                                        total_amount += et["amount"]

                            if len(times) >= 2:
                                times_dt = sorted([datetime.fromisoformat(t) if isinstance(t, str) else t for t in times])
                                time_span = (times_dt[-1] - times_dt[0]).total_seconds()
                                # Rapid if all hops within 2 hours
                                if time_span < 7200 and total_amount > 100000:
                                    layering_paths.append({
                                        "path": path,
                                        "hops": len(path) - 1,
                                        "total_amount": total_amount,
                                        "time_span_seconds": time_span,
                                    })
                                    for node in path:
                                        checked.add(node)
            except (nx.NetworkXError, nx.NodeNotFound):
                continue
            if len(layering_paths) > 20:
                break

        return layering_paths

    def detect_structuring(self, threshold=1000000, window_hours=24) -> List[dict]:
        """
        Detect structuring: multiple transactions from same sender
        just below reporting threshold within a time window.
        """
        structuring_alerts = []

        for account_id, history in self.txn_history.items():
            outgoing = [t for t in history if t["direction"] == "out"]
            if len(outgoing) < 3:
                continue

            # Group by time windows
            outgoing.sort(key=lambda t: t["timestamp"])
            for i, txn in enumerate(outgoing):
                window_end = txn["timestamp"] + timedelta(hours=window_hours)
                window_txns = [t for t in outgoing if txn["timestamp"] <= t["timestamp"] <= window_end]

                if len(window_txns) >= 3:
                    total = sum(t["amount"] for t in window_txns)
                    max_single = max(t["amount"] for t in window_txns)
                    # Structuring: total above threshold but each individual below
                    if total > threshold and max_single < threshold * 0.95:
                        structuring_alerts.append({
                            "account_id": account_id,
                            "txn_count": len(window_txns),
                            "total_amount": total,
                            "max_single": max_single,
                            "window_start": txn["timestamp"].isoformat(),
                            "txn_ids": [t["txn_id"] for t in window_txns],
                        })
                        break  # One alert per account

        return structuring_alerts

    def detect_dormant_reactivation(self, dormant_threshold_days=90) -> List[dict]:
        """
        Detect dormant accounts that suddenly become active.
        """
        alerts = []
        for acc_id, stats in self.account_stats.items():
            profile = self.account_profiles.get(acc_id, {})
            if profile.get("is_dormant", False) and stats["txn_count"] > 2:
                recent_amounts = stats["amounts"][-5:] if len(stats["amounts"]) >= 5 else stats["amounts"]
                avg_recent = sum(recent_amounts) / len(recent_amounts) if recent_amounts else 0
                alerts.append({
                    "account_id": acc_id,
                    "txn_count": stats["txn_count"],
                    "total_amount": stats["total_amount"],
                    "avg_recent_amount": avg_recent,
                    "was_dormant": True,
                })
        return alerts

    def detect_kyc_mismatch(self, ratio_threshold=5.0) -> List[dict]:
        """
        Detect transactions inconsistent with KYC profile.
        """
        alerts = []
        for acc_id, stats in self.account_stats.items():
            profile = self.account_profiles.get(acc_id, {})
            monthly_income = profile.get("monthly_income", 50000)

            if stats["amounts"]:
                max_txn = max(stats["amounts"])
                ratio = max_txn / max(monthly_income, 1)
                if ratio > ratio_threshold:
                    alerts.append({
                        "account_id": acc_id,
                        "name": profile.get("name", "Unknown"),
                        "occupation": profile.get("occupation", "Unknown"),
                        "monthly_income": monthly_income,
                        "max_transaction": max_txn,
                        "ratio": round(ratio, 2),
                        "txn_count": stats["txn_count"],
                    })
        return alerts

    def get_subgraph(self, account_id: str, hops: int = 2) -> dict:
        """Extract a subgraph around an account for visualization."""
        if account_id not in self.G:
            return {"nodes": [], "edges": []}

        # BFS to get nodes within N hops
        visited = {account_id}
        frontier = {account_id}
        for _ in range(hops):
            next_frontier = set()
            for node in frontier:
                for neighbor in set(self.G.successors(node)) | set(self.G.predecessors(node)):
                    if neighbor not in visited:
                        visited.add(neighbor)
                        next_frontier.add(neighbor)
            frontier = next_frontier

        # Build subgraph data
        nodes = []
        for n in visited:
            node_data = dict(self.G.nodes[n])
            node_data["id"] = n
            nodes.append(node_data)

        edges = []
        for u, v, key, data in self.G.edges(data=True, keys=True):
            if u in visited and v in visited:
                edge_data = dict(data)
                edge_data["source"] = u
                edge_data["target"] = v
                edges.append(edge_data)

        return {"nodes": nodes, "edges": edges}

    def get_graph_stats(self) -> dict:
        """Get summary statistics of the graph."""
        account_nodes = [n for n, d in self.G.nodes(data=True) if d.get("type") == "account"]
        return {
            "total_nodes": self.G.number_of_nodes(),
            "total_edges": self.G.number_of_edges(),
            "account_nodes": len(account_nodes),
            "branch_nodes": len(self.branch_data),
            "avg_degree": sum(dict(self.G.degree()).values()) / max(self.G.number_of_nodes(), 1),
        }

    def get_money_trail(self, account_id: str) -> List[dict]:
        """Get complete money trail for an account."""
        trail = []
        hist = self.txn_history.get(account_id, [])
        for t in sorted(hist, key=lambda x: x["timestamp"]):
            trail.append({
                "txn_id": t["txn_id"],
                "timestamp": t["timestamp"].isoformat(),
                "amount": t["amount"],
                "counterparty": t["counterparty"],
                "direction": t["direction"],
                "channel": t["channel"],
            })
        return trail
