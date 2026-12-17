"""Cognito CUSTOM_AUTH triggers for volunteers: define, create and verify a one-time link token."""

import os
from typing import Any

import boto3

from garmahat.services.volunteer_links import redeem
from garmahat.testing.clock import Clock, SystemClock

CHALLENGE = "CUSTOM_CHALLENGE"


def define(event: dict) -> None:
    response = event["response"]
    session = event["request"].get("session") or []
    # Single attempt: the token is consumed by the first verification, so a failure is final.
    if session and session[-1].get("challengeResult") is True:
        response.update(issueTokens=True, failAuthentication=False)
    elif session and session[-1].get("challengeName") == CHALLENGE:
        response.update(issueTokens=False, failAuthentication=True)
    else:
        response.update(issueTokens=False, failAuthentication=False, challengeName=CHALLENGE)


def create(event: dict) -> None:
    # The token already exists (issued by a coordinator); nothing is sent or revealed here.
    response = event["response"]
    # Cognito rejects the attempt ("Incorrect username or password") when these maps are empty.
    response["publicChallengeParameters"] = {"kind": "volunteer_link"}
    response["privateChallengeParameters"] = {"kind": "volunteer_link"}
    response["challengeMetadata"] = "VOLUNTEER_LINK"


def verify(event: dict, ddb: Any, table: str, clock: Clock) -> None:
    answer = event["request"].get("challengeAnswer")
    ok = isinstance(answer, str) and bool(answer)
    event["response"]["answerCorrect"] = ok and redeem(
        answer, event["userName"], ddb=ddb, table=table, now=clock.now()
    )


def handler(event: dict, _context: object) -> dict:
    source = event["triggerSource"]
    if source == "DefineAuthChallenge_Authentication":
        define(event)
    elif source == "CreateAuthChallenge_Authentication":
        create(event)
    elif source == "VerifyAuthChallengeResponse_Authentication":
        verify(event, boto3.client("dynamodb"), os.environ["TABLE_NAME"], SystemClock())
    else:
        raise ValueError("Unsupported trigger")
    return event
