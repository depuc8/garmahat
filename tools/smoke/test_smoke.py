from typing import Any

import pytest
from smoke import PHONES, SEND, THREAD, run_smoke

AT = "2026-12-17T10:00:00Z"


@pytest.mark.parametrize("reply", [True, False])
def test_smoke_checks_for_new_outbound_message(reply: bool) -> None:
    elapsed = 0.0
    sent = False
    old_message = {"id": "old", "direction": "out", "at": AT}

    def pause(seconds: float) -> None:
        nonlocal elapsed
        elapsed += seconds

    def graphql(query: str, variables: dict[str, Any], timeout: float) -> dict[str, Any]:
        nonlocal sent
        assert 0 < timeout <= 10
        if query == PHONES:
            return {
                "simPhones": [
                    {"id": "fake-volunteer", "role": "volunteer"},
                    {"id": "fake-reporter", "role": "reporter"},
                ]
            }
        if query == SEND:
            assert variables["input"]["phoneId"] == "fake-reporter"
            assert variables["input"]["kind"] == "text"
            assert variables["input"]["clientRequestId"]
            sent = True
            return {"simSend": {"id": "sent", "at": AT}}
        assert query == THREAD
        assert variables == {"phoneId": "fake-reporter"}
        messages = [old_message]
        if sent and reply and elapsed >= 1:
            messages.append({"id": "new", "direction": "out", "at": AT})
        return {"simThread": messages}

    assert run_smoke(graphql, clock=lambda: elapsed, pause=pause) is reply
    assert sent
    assert elapsed == (1 if reply else 10)
