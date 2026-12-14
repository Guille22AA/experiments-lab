"""Loads the trained model and uses it to predict."""

from pathlib import Path

import joblib

MODEL_PATH = Path(__file__).parent / "sentiment_model.pkl"

# Loaded only once, when the API starts. Loading it on every request
# would be much slower.
model = joblib.load(MODEL_PATH)


def predict_sentiment(text: str) -> tuple[str, float]:
    """Return the predicted label and how sure the model is (0.5 to 1)."""
    # predict_proba gives one probability per class, in the same order as
    # model.classes_. We keep the class with the highest one.
    probabilities = model.predict_proba([text])[0]
    best = probabilities.argmax()
    return str(model.classes_[best]), round(float(probabilities[best]), 4)
