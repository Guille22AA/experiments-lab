# "slim" is a small version of the official Python image
FROM python:3.13-slim

# Show logs immediately and do not write .pyc files
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /code

# Copied before the code: if only the code changes, Docker reuses this step
# and does not install everything again
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run as a normal user instead of root. If someone broke into the API, they
# would have fewer permissions. This user can only write in /code/storage.
RUN useradd --create-home appuser \
    && mkdir storage \
    && chown appuser storage
USER appuser

# Four slashes = absolute path inside the container
ENV DATABASE_URL=sqlite:////code/storage/predictions.db

EXPOSE 8000

# Hosting services such as Render choose the port with the PORT variable.
# If it does not exist we use 8000.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
