"""API tests. They use a temporary in-memory database, never the real one."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.schemas import MAX_TEXT_LENGTH
from app.settings import UNSURE_BELOW


@pytest.fixture
def client():
    """A test client with its own empty database for each test."""
    # StaticPool makes every session share one connection. Without it, each
    # connection to an in-memory SQLite would be a different empty database.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def get_test_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    # Tell FastAPI to use the test database instead of the real one
    app.dependency_overrides[get_db] = get_test_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


def test_health(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Me ha encantado, es excelente y lo recomiendo", "positivo"),
        ("Horrible, muy mala calidad y no lo recomiendo", "negativo"),
    ],
)
def test_predict(client, text, expected):
    response = client.post("/predict", json={"text": text})

    assert response.status_code == 200
    data = response.json()
    assert data["text"] == text
    assert data["prediction"] == expected
    assert UNSURE_BELOW <= data["confidence"] <= 1


def test_predict_answers_unsure_when_it_knows_no_words(client):
    # The model has never seen this "word", so it has nothing to decide with
    data = client.post("/predict", json={"text": "xyzxyz"}).json()

    assert data["prediction"] == "dudoso"
    assert data["confidence"] < UNSURE_BELOW


def test_predict_removes_extra_spaces(client):
    response = client.post("/predict", json={"text": "  muy bueno  "})

    assert response.json()["text"] == "muy bueno"


@pytest.mark.parametrize(
    "body",
    [
        {},  # Missing field
        {"text": ""},
        {"text": "   "},
        {"text": None},
        {"text": "a" * (MAX_TEXT_LENGTH + 1)},
    ],
    ids=["missing", "empty", "only-spaces", "null", "too-long"],
)
def test_predict_rejects_invalid_text(client, body):
    response = client.post("/predict", json=body)

    assert response.status_code == 422
    # Nothing must be saved when the input is not valid
    assert client.get("/history").json()["total"] == 0


def test_predict_accepts_text_of_maximum_length(client):
    response = client.post("/predict", json={"text": "a" * MAX_TEXT_LENGTH})

    assert response.status_code == 200


def test_history_is_empty_at_first(client):
    response = client.get("/history")

    assert response.status_code == 200
    assert response.json() == {"total": 0, "limit": 20, "offset": 0, "items": []}


def test_history_pagination(client):
    for number in range(1, 6):
        client.post("/predict", json={"text": f"texto {number}"})

    first_page = client.get("/history?limit=2").json()
    last_page = client.get("/history?limit=2&offset=4").json()

    # Newest first, and total counts every row, not only the page
    assert first_page["total"] == 5
    assert [item["text"] for item in first_page["items"]] == ["texto 5", "texto 4"]
    assert [item["text"] for item in last_page["items"]] == ["texto 1"]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "limit=abc"])
def test_history_rejects_invalid_pagination(client, query):
    assert client.get(f"/history?{query}").status_code == 422
