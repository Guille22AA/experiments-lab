"""Loads the trained model and uses it to predict."""

from pathlib import Path

import joblib

from app.settings import UNSURE_BELOW

MODEL_PATH = Path(__file__).parent / "sentiment_model.pkl"

# Loaded only once, when the API starts. Loading it on every request
# would be much slower.
model = joblib.load(MODEL_PATH)


def predict_sentiment(text: str) -> tuple[str, float]:
    """Return the label and how sure the model is (0.5 to 1).

    The label is "positivo", "negativo" or, if the model is not sure enough,
    "dudoso".
    """
    # predict_proba gives one probability per class, in the same order as
    # model.classes_. We keep the class with the highest one.
    probabilities = model.predict_proba([text])[0]
    best = probabilities.argmax()
    confidence = round(float(probabilities[best]), 4)

    if confidence < UNSURE_BELOW:
        return "dudoso", confidence
    return str(model.classes_[best]), confidence
