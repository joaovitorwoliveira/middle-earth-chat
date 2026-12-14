FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY src/guide ./src/guide
RUN pip install --no-cache-dir '.[retrieval]' \
    && useradd --create-home --uid 10001 guide \
    && mkdir /data \
    && chown guide:guide /data
COPY --chown=guide:guide evaluations ./evaluations
USER guide
EXPOSE 8000
CMD ["uvicorn", "guide.main:app", "--host", "0.0.0.0", "--port", "8000"]
