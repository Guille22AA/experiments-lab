"""Shapes of the data that goes in and out of the API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_TEXT_LENGTH = 1000


class TextInput(BaseModel):
    """Body of POST /predict."""

    # Spaces are stripped before checking the length, so "   " counts as empty
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(
        min_length=1,
        max_length=MAX_TEXT_LENGTH,
        examples=["Me ha encantado, lo recomiendo"],
    )


class PredictionOut(BaseModel):
    """One prediction, as returned by the API."""

    # Lets Pydantic read the values from a SQLAlchemy object
    model_config = ConfigDict(from_attributes=True)

    id: int
    text: str
    prediction: Literal["positivo", "negativo", "dudoso"]
    confidence: float


class HistoryPage(BaseModel):
    """One page of GET /history."""

    total: int
    limit: int
    offset: int
    items: list[PredictionOut]


class HealthOut(BaseModel):
    """Response of GET /health."""

    status: str
