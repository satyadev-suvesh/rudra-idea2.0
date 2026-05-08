"""
Rudra - Synthetic Transaction Data Generator
Generates realistic banking transactions with embedded fraud patterns:
- Layering (rapid multi-hop fund movement)
- Round-tripping (circular transactions)
- Structuring (sub-threshold splitting)
- Dormant account reactivation
- KYC profile mismatches
"""

import random
import uuid
import json
import math
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from typing import List, Optional

random.seed(42)

BRANCHES = [
    {"id": "BR001", "name": "Mumbai Main", "city": "Mumbai", "state": "Maharashtra"},
    {"id": "BR002", "name": "Delhi Central", "city": "Delhi", "state": "Delhi"},
    {"id": "BR003", "name": "Bangalore Tech Park", "city": "Bangalore", "state": "Karnataka"},
    {"id": "BR004", "name": "Chennai Anna Nagar", "city": "Chennai", "state": "Tamil Nadu"},
    {"id": "BR005", "name": "Kolkata Park Street", "city": "Kolkata", "state": "West Bengal"},
    {"id": "BR006", "name": "Hyderabad Jubilee", "city": "Hyderabad", "state": "Telangana"},
    {"id": "BR007", "name": "Pune Koregaon", "city": "Pune", "state": "Maharashtra"},
    {"id": "BR008", "name": "Ahmedabad SG Highway", "city": "Ahmedabad", "state": "Gujarat"},
]

CHANNELS = ["UPI", "NEFT", "RTGS", "IMPS", "Branch", "ATM", "NetBanking", "MobileBanking"]

ACCOUNT_TYPES = ["Savings", "Current", "Salary", "NRE", "NRO"]

OCCUPATIONS = [
    "Software Engineer", "Business Owner", "Teacher", "Doctor",
    "Farmer", "Government Employee", "Student", "Retired",
    "Self-Employed", "Daily Wage Worker"
]


@dataclass
class Account:
    account_id: str
    name: str
    branch_id: str
    account_type: str
    occupation: str
    monthly_income: float
    age: int
    kyc_verified: bool
    pan: str
    phone: str
    created_date: str
    is_dormant: bool = False
    is_mule: bool = False
    risk_label: str = "clean"


@dataclass
class Transaction:
    txn_id: str
    timestamp: str
    sender_account: str
    receiver_account: str
    amount: float
    channel: str
    branch_id: str
    txn_type: str  # credit / debit
    description: str
    is_fraud: bool = False
    fraud_type: Optional[str] = None
    fraud_ring_id: Optional[str] = None


def generate_pan():
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return (
        "".join(random.choices(letters, k=5))
        + "".join(random.choices("0123456789", k=4))
        + random.choice(letters)
    )


def generate_phone():
    return "9" + "".join(random.choices("0123456789", k=9))


FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh",
    "Ayaan", "Krishna", "Ishaan", "Priya", "Ananya", "Diya", "Meera",
    "Riya", "Kavya", "Isha", "Nisha", "Pooja", "Sneha", "Rahul",
    "Amit", "Suresh", "Rajesh", "Vikram", "Deepak", "Manoj", "Kiran",
    "Sunita", "Geeta", "Ramesh", "Sunil", "Arun", "Vijay", "Prakash"
]

LAST_NAMES = [
    "Sharma", "Verma", "Gupta", "Singh", "Kumar", "Patel", "Reddy",
    "Nair", "Iyer", "Joshi", "Mehta", "Shah", "Das", "Bose", "Roy",
    "Mishra", "Tiwari", "Pandey", "Chauhan", "Yadav"
]


def generate_accounts(n=200):
    accounts = []
    base_date = datetime(2024, 1, 1)
    for i in range(n):
        name = f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"
        branch = random.choice(BRANCHES)
        occ = random.choice(OCCUPATIONS)

        if occ in ["Software Engineer", "Doctor"]:
            income = random.uniform(50000, 300000)
        elif occ in ["Business Owner", "Self-Employed"]:
            income = random.uniform(30000, 500000)
        elif occ in ["Student", "Daily Wage Worker"]:
            income = random.uniform(5000, 25000)
        else:
            income = random.uniform(20000, 100000)

        created = base_date - timedelta(days=random.randint(30, 1800))
        is_dormant = random.random() < 0.08

        acc = Account(
            account_id=f"ACC{i+1:04d}",
            name=name,
            branch_id=branch["id"],
            account_type=random.choice(ACCOUNT_TYPES),
            occupation=occ,
            monthly_income=round(income, 2),
            age=random.randint(18, 75),
            kyc_verified=random.random() > 0.05,
            pan=generate_pan(),
            phone=generate_phone(),
            created_date=created.strftime("%Y-%m-%d"),
            is_dormant=is_dormant,
        )
        accounts.append(acc)
    return accounts


def generate_legitimate_transactions(accounts, n=2000):
    """Generate normal, non-fraudulent transactions."""
    txns = []
    base_time = datetime(2025, 5, 1, 8, 0, 0)

    for _ in range(n):
        sender = random.choice(accounts)
        receiver = random.choice(accounts)
        while receiver.account_id == sender.account_id:
            receiver = random.choice(accounts)

        # Amount based on sender income
        max_amt = sender.monthly_income * 0.3
        amount = round(random.uniform(100, max(500, max_amt)), 2)

        ts = base_time + timedelta(
            hours=random.randint(0, 168),  # over a week
            minutes=random.randint(0, 59),
            seconds=random.randint(0, 59),
        )

        channel = random.choice(CHANNELS)
        desc_options = [
            "Salary transfer", "Rent payment", "Utility bill",
            "Online purchase", "EMI payment", "Fund transfer",
            "Grocery payment", "Medical expense", "Education fee",
            "Insurance premium"
        ]

        txn = Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=sender.account_id,
            receiver_account=receiver.account_id,
            amount=amount,
            channel=channel,
            branch_id=sender.branch_id,
            txn_type="debit",
            description=random.choice(desc_options),
        )
        txns.append(txn)
    return txns


def generate_layering_fraud(accounts, ring_id=None):
    """
    Layering: Rapid multi-hop fund movement through multiple accounts
    to obscure the origin. A -> B -> C -> D -> E in quick succession.
    """
    if ring_id is None:
        ring_id = f"RING_LAY_{uuid.uuid4().hex[:6].upper()}"

    # Pick 4-7 accounts for the chain
    chain_len = random.randint(4, 7)
    chain_accounts = random.sample(accounts, chain_len)

    # Mark mule accounts
    for acc in chain_accounts[1:-1]:
        acc.is_mule = True
        acc.risk_label = "mule"

    txns = []
    base_amount = random.uniform(200000, 1000000)
    base_time = datetime(2025, 5, random.randint(2, 7), random.randint(9, 17), 0, 0)

    for i in range(chain_len - 1):
        # Each hop takes a small cut and happens within minutes
        amount = round(base_amount * (1 - 0.02 * i), 2)
        ts = base_time + timedelta(minutes=random.randint(2, 15) * (i + 1))

        txn = Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=chain_accounts[i].account_id,
            receiver_account=chain_accounts[i + 1].account_id,
            amount=amount,
            channel=random.choice(["NEFT", "RTGS", "IMPS"]),
            branch_id=chain_accounts[i].branch_id,
            txn_type="debit",
            description="Fund transfer",
            is_fraud=True,
            fraud_type="layering",
            fraud_ring_id=ring_id,
        )
        txns.append(txn)
    return txns


def generate_round_tripping_fraud(accounts, ring_id=None):
    """
    Round-tripping: Circular transactions where money flows back
    to the originator. A -> B -> C -> A
    """
    if ring_id is None:
        ring_id = f"RING_RT_{uuid.uuid4().hex[:6].upper()}"

    cycle_len = random.randint(3, 5)
    cycle_accounts = random.sample(accounts, cycle_len)

    for acc in cycle_accounts:
        acc.risk_label = "suspicious"

    txns = []
    base_amount = random.uniform(100000, 500000)
    base_time = datetime(2025, 5, random.randint(2, 7), random.randint(10, 16), 0, 0)

    for i in range(cycle_len):
        next_idx = (i + 1) % cycle_len
        amount = round(base_amount * random.uniform(0.95, 1.05), 2)
        ts = base_time + timedelta(hours=random.randint(1, 6) * (i + 1))

        txn = Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=cycle_accounts[i].account_id,
            receiver_account=cycle_accounts[next_idx].account_id,
            amount=amount,
            channel=random.choice(["NEFT", "RTGS"]),
            branch_id=cycle_accounts[i].branch_id,
            txn_type="debit",
            description="Business payment",
            is_fraud=True,
            fraud_type="round_tripping",
            fraud_ring_id=ring_id,
        )
        txns.append(txn)
    return txns


def generate_structuring_fraud(accounts, ring_id=None):
    """
    Structuring: Breaking large amounts into smaller transactions
    below the reporting threshold (typically 10 lakh in India).
    """
    if ring_id is None:
        ring_id = f"RING_STR_{uuid.uuid4().hex[:6].upper()}"

    sender = random.choice(accounts)
    sender.risk_label = "suspicious"
    receivers = random.sample([a for a in accounts if a != sender], random.randint(3, 6))

    txns = []
    total_amount = random.uniform(1500000, 5000000)  # 15L - 50L
    threshold = 900000  # Just under 10 lakh
    remaining = total_amount
    base_time = datetime(2025, 5, random.randint(2, 6), 9, 0, 0)
    i = 0

    while remaining > 10000:
        amount = min(round(random.uniform(400000, threshold), 2), remaining)
        remaining -= amount
        receiver = random.choice(receivers)
        ts = base_time + timedelta(hours=random.randint(1, 8), minutes=random.randint(0, 59))
        base_time = ts

        txn = Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=sender.account_id,
            receiver_account=receiver.account_id,
            amount=amount,
            channel=random.choice(CHANNELS),
            branch_id=sender.branch_id,
            txn_type="debit",
            description="Payment",
            is_fraud=True,
            fraud_type="structuring",
            fraud_ring_id=ring_id,
        )
        txns.append(txn)
        i += 1
    return txns


def generate_dormant_reactivation_fraud(accounts):
    """
    Dormant account suddenly starts receiving/sending high-value transfers.
    """
    ring_id = f"RING_DORM_{uuid.uuid4().hex[:6].upper()}"
    dormant_accounts = [a for a in accounts if a.is_dormant]
    if not dormant_accounts:
        # Force one to be dormant
        acc = random.choice(accounts)
        acc.is_dormant = True
        dormant_accounts = [acc]

    dormant = random.choice(dormant_accounts)
    dormant.risk_label = "dormant_reactivated"
    partners = random.sample([a for a in accounts if a != dormant], 4)

    txns = []
    base_time = datetime(2025, 5, random.randint(3, 6), 10, 0, 0)

    for i, partner in enumerate(partners):
        amount = round(random.uniform(200000, 800000), 2)
        ts = base_time + timedelta(hours=i * 2)

        # Incoming
        txns.append(Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=partner.account_id,
            receiver_account=dormant.account_id,
            amount=amount,
            channel="RTGS",
            branch_id=partner.branch_id,
            txn_type="debit",
            description="Fund transfer",
            is_fraud=True,
            fraud_type="dormant_reactivation",
            fraud_ring_id=ring_id,
        ))

        # Outgoing shortly after
        ts2 = ts + timedelta(minutes=random.randint(20, 60))
        out_partner = random.choice([a for a in accounts if a != dormant and a != partner])
        txns.append(Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts2.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=dormant.account_id,
            receiver_account=out_partner.account_id,
            amount=round(amount * 0.95, 2),
            channel="NEFT",
            branch_id=dormant.branch_id,
            txn_type="debit",
            description="Transfer",
            is_fraud=True,
            fraud_type="dormant_reactivation",
            fraud_ring_id=ring_id,
        ))
    return txns


def generate_kyc_mismatch_fraud(accounts):
    """
    Transactions inconsistent with declared KYC profile.
    e.g. Student sending lakhs, farmer doing SWIFT transfers.
    """
    ring_id = f"RING_KYC_{uuid.uuid4().hex[:6].upper()}"

    low_income = [a for a in accounts if a.monthly_income < 30000]
    if not low_income:
        low_income = accounts[:5]

    sender = random.choice(low_income)
    sender.risk_label = "kyc_mismatch"

    txns = []
    base_time = datetime(2025, 5, random.randint(2, 6), 11, 0, 0)

    for i in range(random.randint(3, 5)):
        receiver = random.choice([a for a in accounts if a != sender])
        # Amount way beyond what profile suggests
        amount = round(random.uniform(500000, 2000000), 2)
        ts = base_time + timedelta(days=i, hours=random.randint(0, 8))

        txns.append(Transaction(
            txn_id=f"TXN{uuid.uuid4().hex[:10].upper()}",
            timestamp=ts.strftime("%Y-%m-%dT%H:%M:%S"),
            sender_account=sender.account_id,
            receiver_account=receiver.account_id,
            amount=amount,
            channel=random.choice(["RTGS", "NEFT"]),
            branch_id=sender.branch_id,
            txn_type="debit",
            description="Business transfer",
            is_fraud=True,
            fraud_type="kyc_mismatch",
            fraud_ring_id=ring_id,
        ))
    return txns


def generate_full_dataset():
    """Generate the complete dataset with all fraud types."""
    accounts = generate_accounts(200)

    all_txns = generate_legitimate_transactions(accounts, 2000)

    # Generate multiple instances of each fraud type
    for _ in range(4):
        all_txns.extend(generate_layering_fraud(accounts))
    for _ in range(3):
        all_txns.extend(generate_round_tripping_fraud(accounts))
    for _ in range(3):
        all_txns.extend(generate_structuring_fraud(accounts))
    for _ in range(2):
        all_txns.extend(generate_dormant_reactivation_fraud(accounts))
    for _ in range(2):
        all_txns.extend(generate_kyc_mismatch_fraud(accounts))

    # Sort by timestamp
    all_txns.sort(key=lambda t: t.timestamp)

    return accounts, all_txns, BRANCHES


if __name__ == "__main__":
    accounts, txns, branches = generate_full_dataset()
    print(f"Generated {len(accounts)} accounts and {len(txns)} transactions")
    fraud_txns = [t for t in txns if t.is_fraud]
    print(f"Fraud transactions: {len(fraud_txns)}")
    for ft in set(t.fraud_type for t in fraud_txns):
        count = len([t for t in fraud_txns if t.fraud_type == ft])
        print(f"  {ft}: {count}")
