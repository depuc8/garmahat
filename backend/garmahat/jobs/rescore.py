"""EventBridge entry point for the five-minute rescore sweep."""

from functools import partial

import boto3

from garmahat.services import rescore, workflow


def handler(event: dict, context: object) -> None:
    repo = workflow.repository()
    cloudwatch = boto3.client("cloudwatch")

    def record_lateness(milliseconds: int) -> None:
        cloudwatch.put_metric_data(
            Namespace="Garmahat",
            MetricData=[
                {
                    "MetricName": "OfferExpiryLatenessMs",
                    "Value": milliseconds,
                    "Unit": "Milliseconds",
                }
            ],
        )

    rescore.sweep(repo, partial(workflow.signal, repo=repo), record_lateness)
