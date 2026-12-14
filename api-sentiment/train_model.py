"""Trains the sentiment model with public reviews written in Spanish.

Usage: python train_model.py

1. Downloads two datasets from Hugging Face (only the first time).
2. Cleans them and splits them into train (80%) and test (20%).
3. Trains the model and prints accuracy and F1.
4. Saves the model in app/sentiment_model.pkl and the metrics in metrics.json.
"""

import json
from pathlib import Path
from urllib.request import urlretrieve

import joblib
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

from app.settings import UNSURE_BELOW

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
MODEL_PATH = ROOT / "app" / "sentiment_model.pkl"
METRICS_PATH = ROOT / "metrics.json"

# Same seed everywhere, so every run gives the same result
SEED = 42

# The long code in each URL is an exact version (commit) of the dataset.
# If the author changes the data later, we still download the same file.
HUGGING_FACE = "https://huggingface.co/datasets"
CLOTHING_URL = (
    f"{HUGGING_FACE}/alttal/SA_opiniones_indumentaria_ES_Espanya/resolve/"
    "266b0ca2c4c3f89010e214ca0b5a774da2cb08a9/ES-data-v2.txt"
)
HOTELS_URL = (
    f"{HUGGING_FACE}/beltrewilton/punta-cana-spanish-reviews/resolve/"
    "e4404ae54c02c1a53b9b3a5822b1fc2860a05fb1/punta_cana.csv"
)


def download(url: str, filename: str) -> Path:
    """Download a file into data/ unless it is already there."""
    path = DATA_DIR / filename
    if not path.exists():
        DATA_DIR.mkdir(exist_ok=True)
        print(f"Downloading {filename}...")
        # Download to a temporary name first, so an interrupted download
        # is not mistaken for a complete file the next time
        temporary = path.with_suffix(".part")
        urlretrieve(url, temporary)
        temporary.replace(path)
    return path


def load_clothing() -> pd.DataFrame:
    """Clothing reviews, already labelled as POS, NEG or NEU."""
    path = download(CLOTHING_URL, "clothing.txt")
    lines = path.read_text(encoding="utf-8").split("\n")[1:]  # Skip header

    # Each line is id;label;text. The text can contain ";" too, so we only
    # split on the first two.
    rows = [line.split(";", 2) for line in lines if line]
    df = pd.DataFrame(rows, columns=["id", "label", "text"])

    # Neutral reviews (NEU) become empty here and are removed by dropna
    df["label"] = df["label"].map({"POS": "positivo", "NEG": "negativo"})
    df["source"] = "clothing"
    return df.dropna(subset=["label"])


def load_hotels() -> pd.DataFrame:
    """Hotel reviews with 1 to 5 stars, which we turn into two labels."""
    df = pd.read_csv(download(HOTELS_URL, "hotels.csv"))
    df = df.rename(columns={"review_text": "text"}).drop_duplicates("text")

    # 3 stars is neither good nor bad, so we leave those reviews out
    negative = df[df["rating"] <= 2].assign(label="negativo")
    positive = df[df["rating"] >= 4].assign(label="positivo")

    # There are many more positive reviews. Without balancing them, the model
    # could get a high accuracy just by answering "positivo" every time.
    positive = positive.sample(len(negative), random_state=SEED)

    return pd.concat([negative, positive]).assign(source="hotels")


def load_data() -> pd.DataFrame:
    """Join both datasets and remove empty and repeated texts."""
    df = pd.concat([load_clothing(), load_hotels()])
    df = df[["text", "label", "source"]]
    df["text"] = df["text"].str.strip()
    df = df[df["text"] != ""]

    # The same text in train and test would be cheating: the model would
    # have already seen the answer
    repeated = df["text"].str.lower().duplicated()
    return df[~repeated].reset_index(drop=True)


def score(data: pd.DataFrame) -> dict:
    """Compare the real labels with the predicted ones."""
    # Macro F1 is the average of the F1 of each label
    f1 = f1_score(data["label"], data["predicted"], average="macro")
    return {
        "accuracy": round(accuracy_score(data["label"], data["predicted"]), 4),
        "f1_macro": round(f1, 4),
        "test_size": len(data),
    }


def main():
    df = load_data()

    # stratify keeps the same mix of labels and sources in train and test
    train, test = train_test_split(
        df, test_size=0.2, random_state=SEED, stratify=df["source"] + df["label"]
    )

    model = Pipeline([
        # Text -> numbers. Uses single words and pairs ("no recomiendo"),
        # ignores accents and drops terms that appear in only one review.
        ("vectorizer", TfidfVectorizer(
            ngram_range=(1, 2), min_df=2, sublinear_tf=True, strip_accents="unicode"
        )),
        # Numbers -> probability of each label. A lower alpha lets the model
        # fit the training data more closely (the default is 1).
        ("classifier", LogisticRegression(alpha=0.2, max_iter=1000)),
    ])
    model.fit(train["text"], train["label"])

    # Evaluate only with the test reviews, which the model has never seen
    test = test.assign(
        predicted=model.predict(test["text"]),
        confidence=model.predict_proba(test["text"]).max(axis=1),
    )
    sure = test[test["confidence"] >= UNSURE_BELOW]

    metrics = {
        "train_size": len(train),
        "overall": score(test),
        "clothing": score(test[test["source"] == "clothing"]),
        "hotels": score(test[test["source"] == "hotels"]),
        # The API answers "dudoso" to the rest
        "only_sure_answers": score(sure),
        "unsure_rate": round(1 - len(sure) / len(test), 4),
    }

    print(classification_report(test["label"], test["predicted"], digits=3))
    print(json.dumps(metrics, indent=2))

    METRICS_PATH.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    joblib.dump(model, MODEL_PATH, compress=3)
    print(f"Model saved in {MODEL_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
