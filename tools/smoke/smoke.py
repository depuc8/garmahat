"""Run the simulated reporter path with deployed API outputs supplied as env vars."""

import json
import os
from collections.abc import Callable
from datetime import datetime
from time import monotonic, sleep
from typing import Any
from urllib.request import Request, urlopen
from uuid import uuid4

import boto3

PHONES = "query { simPhones { id role } }"
THREAD = "query Thread($phoneId: ID!) { simThread(phoneId: $phoneId) { id direction at } }"
SEND = """
mutation Send($input: SimSendInput!) {
  simSend(input: $input) { id at }
}
"""
Graphql = Callable[[str, dict[str, Any], float], dict[str, Any]]


def run_smoke(
    graphql: Graphql,
    *,
    clock: Callable[[], float] = monotonic,
    pause: Callable[[float], None] = sleep,
) -> bool:
    reporters = [p for p in graphql(PHONES, {}, 10)["simPhones"] if p["role"] == "reporter"]
    # Prefer the dedicated smoke phone so demo threads stay clean.
    reporter = next(
        (p for p in reporters if p["id"] == "zz-smoke"), reporters[0] if reporters else None
    )
    if reporter is None:
        return False
    phone = {"phoneId": reporter["id"]}
    previous = {message["id"] for message in graphql(THREAD, phone, 10)["simThread"]}
    sent = graphql(
        SEND,
        {
            "input": {
                **phone,
                "kind": "text",
                "text": "another one: smoke test",
                "clientRequestId": str(uuid4()),
            }
        },
        10,
    )["simSend"]
    if not sent:
        return False
    sent_at = datetime.fromisoformat(sent["at"])
    deadline = clock() + 10
    while (remaining := deadline - clock()) > 0:
        messages = graphql(THREAD, phone, remaining)["simThread"]
        if clock() <= deadline and any(
            message["direction"] == "out"
            and message["id"] not in previous
            and datetime.fromisoformat(message["at"]) >= sent_at
            for message in messages
        ):
            return True
        pause(max(0, min(0.5, deadline - clock())))
    return False


def deployed_graphql() -> Graphql:
    session = boto3.Session(region_name=os.environ.get("AWS_REGION", "ap-south-1"))
    password = session.client("secretsmanager").get_secret_value(SecretId="garmahat/dev/test-bot")[
        "SecretString"
    ]
    token = session.client("cognito-idp").admin_initiate_auth(
        UserPoolId=os.environ["STAFF_USER_POOL_ID"],
        ClientId=os.environ["SMOKE_CLIENT_ID"],
        AuthFlow="ADMIN_USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": "test-bot", "PASSWORD": password},
    )["AuthenticationResult"]["IdToken"]
    endpoint = os.environ["APPSYNC_URL"]

    def graphql(query: str, variables: dict[str, Any], timeout: float) -> dict[str, Any]:
        request = Request(
            endpoint,
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"Content-Type": "application/json", "Authorization": token},
        )
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
        if result.get("errors"):
            raise RuntimeError("Smoke GraphQL request failed")
        return result["data"]

    return graphql


def main() -> int:
    try:
        passed = run_smoke(deployed_graphql())
    except Exception:  # noqa: BLE001
        passed = False
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
