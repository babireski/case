"""Request and response schemas of the telemetry API."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)

from shared.alerts import Level
from shared.sensors import NUMERIC, SENSORS

SensorIdentifier = Literal[tuple(SENSORS)]  # type: ignore[valid-type]
NumericSensorIdentifier = Literal[NUMERIC]  # type: ignore[valid-type]
AlertLevel = Literal["WARNING", "CRITICAL"]
Value = float | int | bool | str | list[float]

DEFAULT_LIMIT = 100
MAXIMUM_LIMIT = 1000
DEFAULT_AGGREGATE_LIMIT = 60  # Minutes.
MAXIMUM_AGGREGATE_LIMIT = 1440  # One day of minutes.


def _require_iso_format(value: Any) -> Any:
    """Reject numbers and numeric strings, which Pydantic would read as Unix timestamps."""
    message = "must be an ISO 8601 date or date-time"
    if not isinstance(value, str):
        raise ValueError(message)
    try:
        float(value)  # Any notation: 10, -1.5, 1e-05, inf, nan, with spaces or sign.
    except ValueError:
        return value  # Not a number: let Pydantic parse it as ISO 8601.
    raise ValueError(message)


def _as_utc(value: datetime) -> datetime:
    """Treat naive datetimes as UTC and convert aware ones to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


Timestamp = Annotated[datetime, BeforeValidator(_require_iso_format), AfterValidator(_as_utc)]


class PeriodQuery(BaseModel):
    """Query parameters that bound a period. Naive datetimes are read as UTC."""

    # Unknown parameters are rejected so a typo such as `limt=5` fails instead of being ignored.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: Timestamp | None = Field(default=None, alias="from")
    to: Timestamp | None = None
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAXIMUM_LIMIT)

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.from_ is not None and self.to is not None and self.from_ > self.to:
            raise ValueError("from must not be after to")
        return self


class ReadingsQuery(PeriodQuery):
    """Query parameters of the readings endpoint."""

    sensor: SensorIdentifier | None = None


class AlertsQuery(PeriodQuery):
    """Query parameters of the alerts endpoint."""

    level: AlertLevel | None = None


class AggregateQuery(PeriodQuery):
    """Query parameters of the aggregate endpoint.

    `limit` is the maximum number of minutes returned. When neither `from` nor `to`
    is given, the period is the last `limit` minutes ending now.
    """

    sensor: NumericSensorIdentifier
    limit: int = Field(default=DEFAULT_AGGREGATE_LIMIT, ge=1, le=MAXIMUM_AGGREGATE_LIMIT)


class ReadingOut(BaseModel):
    """A sensor reading as returned by the API."""

    identifier: str
    value: Value
    timestamp: datetime
    level: Level

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> ReadingOut:
        """Build a reading from a MongoDB document, ignoring `_id`.

        Naive timestamps (as MongoDB returns them) are read as UTC.
        """
        return cls(
            identifier=document["identifier"],
            value=document["value"],
            timestamp=_as_utc(document["timestamp"]),
            level=document["level"],
        )


class AggregatePoint(BaseModel):
    """Average of a numeric sensor over one minute."""

    minute: datetime  # Start of the minute, in UTC.
    average: float
    count: int  # Number of readings in the minute.

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> AggregatePoint:
        """Build a point from an aggregation result. Naive minutes are read as UTC."""
        return cls(
            minute=_as_utc(document["minute"]),
            average=document["average"],
            count=document["count"],
        )


class ErrorOut(BaseModel):
    """Error body, used to document 5xx responses."""

    detail: str


class SettingsOut(BaseModel):
    """All sections of the simulation parameters and when they were last saved."""

    parameters: dict[str, Any]
    updated_at: datetime


class SectionOut(BaseModel):
    """One section of the simulation parameters and when the document was last saved."""

    section: str
    data: Any
    updated_at: datetime


SchemaOut = dict[str, dict[str, Any]]
