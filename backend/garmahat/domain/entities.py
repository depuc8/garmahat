"""Case fields owned by the core. Other lanes' attributes survive targeted updates."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from garmahat.contracts import Need, Offer, Outcome

__all__ = ["Case", "Offer", "Outcome"]


class Case(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, frozen=True)
    case_id: str
    short_ref: str
    city_id: str | None = None
    mode: Literal["real", "drill"]
    state: str = "NEW"
    queue_rank: Literal[1, 2, 3, 4] = 2
    version: int = 1
    event_seq: int = 1
    dispatch_epoch: int = 1
    reporter_count: int = 1
    awaiting: Literal["LOCATION", "CONTENT"] | None = None
    created_at: AwareDatetime
    closed_at: AwareDatetime | None = None
    active_assignment: int | None = None
    assigned_volunteer_id: str | None = None
    outcomes: list[str] = []
    cancel_reason: Literal["REPORTER_CANCELLED", "COORDINATOR_CLOSED", "FALSE_REPORT"] | None = None
    merged_into: str | None = None
    needs: list[Need] = []
    flags: list[str] = []
