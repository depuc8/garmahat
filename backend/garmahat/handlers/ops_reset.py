"""Invoked by `make walkthrough-reset` only (IAM). Dev stage; returns counts."""

import os
from typing import Any

import boto3

from garmahat.adapters.dynamo import CaseRepository
from garmahat.services.ops_reset import OpsReset
from garmahat.testing.clock import SystemClock


def handler(event: dict, context: Any) -> dict[str, int]:
    repo = CaseRepository(boto3.client("dynamodb"), os.environ["TABLE_NAME"], SystemClock())
    return OpsReset(repo, boto3.client("stepfunctions"), os.environ["STATE_MACHINE_ARN"]).run()
