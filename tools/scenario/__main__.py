"""Prepare the dev-stage walkthrough as the orchestrator."""

import argparse
import os
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

import boto3
from botocore.config import Config
from tools.scenario import s2, s3, s5, s7
from tools.scenario.common import (
    RESET_HINT,
    Graphql,
    ScenarioError,
    check_quiet,
    config_writes,
    volunteer_writes,
)
from tools.smoke.smoke import deployed_graphql

from garmahat.adapters.dynamo import CaseRepository, ConditionFailed
from garmahat.testing.clock import SystemClock

ROSTERS = {"s2": s2.POSITIONS, "s3": s3.POSITIONS, "s5": {}, "s7": s7.POSITIONS, "timers": {}}


def stage_graphql() -> Graphql:
    keys = {
        "APPSYNC_URL": "GraphqlUrl",
        "STAFF_USER_POOL_ID": "StaffUserPoolId",
        "SMOKE_CLIENT_ID": "SmokeClientId",
    }
    if not all(os.getenv(key) for key in keys):
        cfn = boto3.client("cloudformation", config=CLIENT_CONFIG)
        stack = cfn.describe_stacks(StackName="Api")["Stacks"][0]
        outputs = {row["OutputKey"]: row["OutputValue"] for row in stack["Outputs"]}
        for key, output in keys.items():
            if not os.getenv(key):
                os.environ[key] = outputs[output]
    return deployed_graphql()


CLIENT_CONFIG = Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 2})


def main(
    argv: list[str] | None = None,
    *,
    repo: CaseRepository | None = None,
    sender: Callable[[], Graphql] = stage_graphql,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", metavar="{" + ",".join(ROSTERS) + "}")
    name = parser.parse_args(argv).name
    if name not in ROSTERS:
        print(f"NAME must be {', '.join(ROSTERS)}.")
        return 1
    default = "0.1" if name == "s3" else "1"
    try:
        scale = Decimal(os.getenv("SCALE") or default)
        if not scale.is_finite() or scale <= 0:
            raise InvalidOperation
    except InvalidOperation:
        print("SCALE must be a finite positive decimal.")
        return 1

    try:
        if repo is None:
            repo = CaseRepository(
                boto3.client("dynamodb", config=CLIENT_CONFIG),
                os.getenv("TABLE_NAME", "gm-dev-core"),
                SystemClock(),
            )
        check_quiet(repo, os.getenv("FORCE") == "1", "meera" if name == "s7" else None)
        if name == "s5":
            s5.prepare(repo, scale)
            print(s5.PROMPT)
            return 0
        config, writes = config_writes(repo, scale)
        if name != "timers":
            writes.extend(
                volunteer_writes(
                    repo, s2.roster(os.getenv("SPOT")) if name == "s2" else ROSTERS[name]
                )
            )
        # NOREPORT=1 on s2: place the race roster but leave the report to a person on Deepak's phone.
        manual = name == "s2" and os.getenv("NOREPORT") == "1"
        graphql = sender() if name in ("s2", "s3") and not manual else None
        repo.commit(*writes)
        if manual:
            where = (
                "Priya and Aman at Golghar Men Night Shelter"
                if os.getenv("SPOT") == "shelter"
                else "Volunteers placed around Patna Junction"
            )
            print(f"{where}. Send the report from Deepak's phone now.")
            print(s2.RACE_PROMPT)
            return 0
        if graphql is not None:
            prompt = s2.play(repo, graphql) if name == "s2" else s3.play(repo, graphql, config)
            print("Simulated phone report sent.")
            print(prompt)
        elif name == "s7":
            print(s7.PROMPT)
        else:
            print(f"City timer scale set to {config.timer_scale}.")
    except ScenarioError as exc:
        print(exc)
        return 1
    except ConditionFailed:
        print("Stage state changed during preparation. " + RESET_HINT)
        return 1
    except Exception:  # noqa: BLE001 - SDK error messages may contain sensitive values.
        print("Scenario preparation or delivery failed. Check stage setup and access.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
