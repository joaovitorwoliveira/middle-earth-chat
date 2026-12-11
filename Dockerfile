FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-search.txt requirements-retrieval.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-retrieval.txt \
    && useradd --create-home --uid 10001 guide \
    && mkdir /data \
    && chown guide:guide /data
COPY --chown=guide:guide guide ./guide
USER guide
EXPOSE 8000
CMD ["uvicorn", "guide.server:app", "--host", "0.0.0.0", "--port", "8000"]
