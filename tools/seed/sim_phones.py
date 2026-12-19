"""Seed the simulated phones (fake +91 00000 0xxxx numbers only). Idempotent.

Writes both item shapes the simulator needs: SIMPHONES/PHONE#<id> (listing) and
SIMPHONE#<id>/META (role and number lookup). Run by the orchestrator: `make seed-sim`.
"""

import os
from typing import Any

import boto3

PHONES = [
    ("riya", "Deepak", "reporter", "+91 00000 00001", "hi-Latn"),
    ("aman", "Aman", "volunteer", "+91 00000 00002", "hi-Latn"),
    ("neha", "Neha", "volunteer", "+91 00000 00003", "en"),
    ("kabir", "Kabir", "volunteer", "+91 00000 00004", "hi-Deva"),
    ("caretaker", "Shelter caretaker", "shelter", "+91 00000 00005", "hi-Deva"),
    ("meera", "Meera", "reporter", "+91 00000 00006", "hi-Latn"),
    ("zz-smoke", "Smoke test", "reporter", "+91 00000 00099", "en"),
    ("zz-ui", "UI smoke", "reporter", "+91 00000 00098", "en"),
]


def seed_phones(table: Any) -> None:
    for pid, label, role, number, language in PHONES:
        assert number.startswith("+91 00000 0"), "fake range only"
        common = {"label": label, "role": role, "number": number, "language": language}
        rows = (
            {"PK": "SIMPHONES", "SK": f"PHONE#{pid}", **common},
            {"PK": f"SIMPHONE#{pid}", "SK": "META", "type": "SimPhone", **common},
        )
        for row in rows:
            put_new(table, row)


def put_new(table: Any, row: dict) -> None:
    try:
        table.put_item(Item=row, ConditionExpression="attribute_not_exists(PK)")
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        pass


def main() -> None:
    table = boto3.resource("dynamodb", region_name="ap-south-1").Table(
        os.environ.get("TABLE_NAME", "gm-dev-core")
    )
    seed_phones(table)
    print(f"Seeded {len(PHONES)} Simulated phone fixtures")


if __name__ == "__main__":
    main()
