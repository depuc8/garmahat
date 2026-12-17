"""AppSync direct Lambda resolver for Mutation.issueVolunteerLink (coordinator or admin)."""

import os

import boto3

from garmahat.services.volunteer_links import issue_link
from garmahat.testing.clock import SystemClock

DEFAULT_BASE_URL = "https://main.d2lai7t6jdi97c.amplifyapp.com/v/"


def handler(event: dict, _context: object) -> dict:
    return issue_link(
        event,
        ddb=boto3.client("dynamodb"),
        cognito=boto3.client("cognito-idp"),
        clock=SystemClock(),
        table=os.environ["TABLE_NAME"],
        pool_id=os.environ["VOLUNTEER_POOL_ID"],
        base_url=os.environ.get("VOLUNTEER_BASE_URL", DEFAULT_BASE_URL),
        default_cities=os.environ.get("STAFF_DEFAULT_CITIES", ""),
    )
