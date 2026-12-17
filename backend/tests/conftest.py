import os
from collections.abc import Iterator
from contextlib import closing
from time import monotonic, sleep
from urllib.parse import urlsplit

import boto3
import pytest
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import EndpointConnectionError


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "race: long concurrency run (500 iterations), make test only"
    )


@pytest.fixture(scope="session")
def ddb() -> Iterator[BaseClient]:
    endpoint = os.getenv("DYNAMODB_ENDPOINT", "http://localhost:8000")
    url = urlsplit(endpoint)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("DYNAMODB_ENDPOINT must point to DynamoDB Local on loopback")
    with pytest.MonkeyPatch.context() as env:
        env.delenv("AWS_PROFILE", raising=False)
        env.setenv("AWS_CONFIG_FILE", "/dev/null")
        env.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
        client = boto3.Session().client(
            "dynamodb",
            region_name="ap-south-1",
            endpoint_url=endpoint,
            aws_access_key_id="local",
            aws_secret_access_key="local",
            config=Config(proxies={}, retries={"max_attempts": 0}, connect_timeout=1),
        )
    deadline = monotonic() + 30
    with closing(client):
        while True:
            try:
                client.list_tables(Limit=1)
                break
            except EndpointConnectionError:
                if not os.getenv("CI"):
                    pytest.skip("DynamoDB Local unreachable, run make dev")
                if monotonic() >= deadline:
                    raise
                sleep(1)
        yield client


@pytest.fixture(autouse=True)
def require_ddb(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("ddb"):
        request.getfixturevalue("ddb")
