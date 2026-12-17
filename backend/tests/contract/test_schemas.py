import json
from pathlib import Path

import pytest
from graphql import assert_valid_schema, build_schema
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from garmahat import contracts

ROOT = Path(__file__).resolve().parents[3] / "contracts"
SCHEMAS = [json.loads(path.read_text()) for path in sorted(ROOT.glob("*.schema.json"))]
REGISTRY = Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in SCHEMAS)


@pytest.mark.parametrize("schema", SCHEMAS, ids=[s["title"] for s in SCHEMAS])
def test_examples(schema: dict) -> None:
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, registry=REGISTRY, format_checker=FormatChecker())
    model = getattr(contracts, schema["title"])
    assert schema["examples"]
    for example in schema["examples"]:
        validator.validate(example)
        parsed = model.model_validate(example)
        validator.validate(parsed.model_dump(mode="json", exclude_unset=True))


def test_appsync_schema() -> None:
    builtins = """
    scalar AWSDateTime
    scalar AWSJSON
    scalar AWSDate
    scalar AWSPhone
    directive @aws_cognito_user_pools(cognito_groups: [String!]) on OBJECT | FIELD_DEFINITION
    directive @aws_iam on OBJECT | FIELD_DEFINITION
    directive @aws_subscribe(mutations: [String!]!) on FIELD_DEFINITION
    """
    assert_valid_schema(build_schema(builtins + (ROOT / "graphql/schema.graphql").read_text()))
