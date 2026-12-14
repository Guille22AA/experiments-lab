"""API endpoints."""

from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import Base, Prediction, engine, get_db
from app.model import predict_sentiment
from app.schemas import HealthOut, HistoryPage, PredictionOut, TextInput


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the API starts: creates the table if it is missing."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Spanish Sentiment API",
    description=(
        "Classifies Spanish reviews as `positivo` or `negativo`, "
        "or `dudoso` when the model is not sure."
    ),
    version="1.1.0",
    lifespan=lifespan,
)

# Shortcut: any endpoint with a `db: DbSession` parameter gets a session
# from get_db, and FastAPI closes it when the request ends.
DbSession = Annotated[Session, Depends(get_db)]


@app.get("/", include_in_schema=False)
def root():
    """Send visitors straight to the interactive docs."""
    return RedirectResponse("/docs")


@app.get("/health", response_model=HealthOut)
def health(db: DbSession):
    """Check that the API is running and can reach the database."""
    # If the database is down this fails and the response is a 500 error
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/predict", response_model=PredictionOut)
def predict(data: TextInput, db: DbSession):
    """Analyse a text and save the result."""
    label, confidence = predict_sentiment(data.text)

    row = Prediction(text=data.text, prediction=label, confidence=confidence)
    db.add(row)
    db.commit()
    db.refresh(row)  # Read the id that the database has just assigned

    return row


@app.get("/history", response_model=HistoryPage)
def history(
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """List saved predictions, newest first, one page at a time."""
    query = db.query(Prediction)
    items = query.order_by(Prediction.id.desc()).offset(offset).limit(limit).all()
    return {"total": query.count(), "limit": limit, "offset": offset, "items": items}
