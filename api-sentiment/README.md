# Spanish Sentiment API

A small REST API that tells whether a Spanish review is positive or negative (or that it is not sure), how confident it is, and keeps a history of the results.

**Live demo:** https://spanish-sentiment-api.onrender.com/docs (free hosting: the first visit can take about a minute)

![Swagger UI showing a prediction](docs/swagger.png)

## Model

TF-IDF (words and word pairs) + logistic regression, trained on 5,577 real reviews and tested on 1,395 reviews it had never seen. The settings were chosen with cross-validation on the training reviews only.

| Test set | Accuracy | Macro F1 |
|---|---|---|
| **All reviews** | **93.1%** | **0.931** |
| Clothing reviews | 89.1% | 0.890 |
| Hotel reviews | 95.5% | 0.955 |

When the confidence is below 65%, the API answers `dudoso` (unsure) instead of guessing. That happens in 9.5% of the test reviews, and accuracy on the rest goes up to **95.7%**.

For comparison, the first version of this project, trained with 10 sentences, gets 69.8% on the same test.

**Limitations:** there is no neutral class, it works best with reviews, and it fails with some expressions such as *"no está nada mal"* (it weighs words, it does not understand sentences).

**What I tried to fix it:** replacing TF-IDF with a pretrained language model ([MiniLM](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)). It got 30 of 40 tricky sentences right instead of 21, but the score on real reviews was about the same (0.932 vs 0.929 macro F1 in cross-validation) and it needed 412 MB of memory out of the 512 MB of the free hosting. I kept the simple model.

**Data:** [clothing reviews](https://huggingface.co/datasets/alttal/SA_opiniones_indumentaria_ES_Espanya) by alttal (CC BY 2.0) and [Punta Cana hotel reviews](https://huggingface.co/datasets/beltrewilton/punta-cana-spanish-reviews) by beltrewilton (MIT). Neutral reviews were removed and the hotel ones were balanced.

## Run it

With Docker:

```bash
docker build -t api-sentiment .
docker run -p 8000:8000 api-sentiment
```

Or `docker compose up --build`, which also keeps the database between runs.

Without Docker (Python 3.13):

```bash
python -m venv venv
venv\Scripts\activate          # Linux/macOS: source venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Then open http://localhost:8000/docs.

```bash
pytest                  # run the tests
python train_model.py   # download the data, train again and update metrics.json
```

## Endpoints

| Method | Path | What it does |
|---|---|---|
| POST | `/predict` | Analyses a text (1 to 1000 characters) and saves the result |
| GET | `/history` | Saved predictions, newest first (`limit` 1-100, `offset`) |
| GET | `/health` | Checks that the API and the database work |

```bash
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"text": "Me ha encantado, lo recomiendo"}'
# {"id":1,"text":"Me ha encantado, lo recomiendo","prediction":"positivo","confidence":0.9786}

curl "http://localhost:8000/history?limit=10&offset=0"
# {"total":1,"limit":10,"offset":0,"items":[...]}

curl http://localhost:8000/health
# {"status":"ok"}
```

## Deploy for free on Render

1. Sign in at [render.com](https://render.com) with GitHub and click **New > Web Service**.
2. Choose this repository and the branch to deploy.
3. Set **Language** to `Docker` and **Root Directory** to `api-sentiment`.
4. Choose the **Free** plan (a paid one is selected by default) and click **Deploy web service**.
5. Open `https://<your-service>.onrender.com/docs`.

The free plan sleeps after 15 minutes without visits (waking up takes about a minute) and loses the SQLite data on every restart. `/history` is public, so do not send personal data to a public demo.

## Stack

Python 3.13 · FastAPI · scikit-learn · SQLAlchemy + SQLite · pytest · Docker · GitHub Actions

## What I learned

- A model is only as good as its data: going from 10 sentences to real reviews raised accuracy from 70% to 93%.
- Why to test with data the model has never seen, and why to remove duplicates and balance the classes first.
- How FastAPI dependencies open and close the database session, and how tests can replace it with a temporary one.
- How to build a Docker image that does not run as root.
- A more complex model is not always worth it: measure first, then decide.
