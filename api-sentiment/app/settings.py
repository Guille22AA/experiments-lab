"""Settings shared by the API and train_model.py."""

# If the model is less sure than this, the API answers "dudoso" instead of
# guessing. It was chosen with cross-validation on the training reviews.
UNSURE_BELOW = 0.65
