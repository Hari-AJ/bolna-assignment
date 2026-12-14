FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Test deps are included so `docker compose run --rm app pytest` works.
# pgserver is not: in Docker the database is the `db` service.
COPY requirements.txt requirements-test.txt ./
RUN pip install -r requirements.txt -r requirements-test.txt

RUN useradd --create-home appuser && chown appuser /srv
COPY --chown=appuser . .
USER appuser

EXPOSE 8000
CMD ["python", "run.py"]
