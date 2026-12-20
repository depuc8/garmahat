"""Provision a Cognito staff user (the test-bot or the public judge account) for the API stack."""

import json
from typing import Any
from urllib.request import Request, urlopen

import boto3
from botocore.exceptions import ClientError


def handler(event: dict[str, Any], _context: object) -> None:
    """Create the test account idempotently and return only CloudFormation metadata."""
    properties = event["ResourceProperties"]
    pool_id = properties["UserPoolId"]
    username = properties.get("Username", "test-bot")
    status = "SUCCESS"
    try:
        if event["RequestType"] != "Delete":
            password = boto3.client("secretsmanager").get_secret_value(
                SecretId=properties["SecretArn"]
            )["SecretString"]
            cognito = boto3.client("cognito-idp")
            user = {"UserPoolId": pool_id, "Username": username}
            try:
                cognito.admin_create_user(
                    **user, TemporaryPassword=password, MessageAction="SUPPRESS"
                )
            except ClientError as error:
                if error.response["Error"]["Code"] != "UsernameExistsException":
                    raise
            cognito.admin_set_user_password(**user, Password=password, Permanent=True)
            for group in properties.get("Groups", ["test-bot"]):
                cognito.admin_add_user_to_group(**user, GroupName=group)
    except Exception:  # noqa: BLE001
        status = "FAILED"

    body = json.dumps(
        {
            "Status": status,
            "Reason": "Test bot provisioning failed" if status == "FAILED" else "Complete",
            "PhysicalResourceId": f"{pool_id}/{username}",
            "StackId": event["StackId"],
            "RequestId": event["RequestId"],
            "LogicalResourceId": event["LogicalResourceId"],
        }
    ).encode()
    request = Request(event["ResponseURL"], data=body, method="PUT", headers={"Content-Type": ""})
    try:
        with urlopen(request, timeout=5):
            pass
    except Exception:  # noqa: BLE001
        raise RuntimeError("Could not signal test bot provisioning") from None
