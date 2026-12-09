# Middle-earth Guide

A personal Python project that answers questions in Portuguese about the Council of Elrond and the Fellowship of the Ring, with sources.

## Run locally

Requires Python 3.12 or later. Create a virtual environment and install the dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn guide.server:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. FastAPI's interactive API documentation is at http://127.0.0.1:8000/docs. The answer endpoint stays disabled until a Kimi API key, a local corpus, a persistent budget database path, and a request limit are configured. A request limit alone does not enforce a monetary account-wide spending cap. Verify the provider's spending controls and current pricing before enabling paid requests.

## Prepare the corpus

Obtain the two pages through an authorized channel. Store them outside the repository in a UTF-8 JSON file. The following is example data, not source content:

```json
[
  {"title": "The Council of Elrond", "revision": 123, "text": "Example text."},
  {"title": "Fellowship of the Ring", "revision": 456, "text": "Example text."}
]
```

Replace the example revision numbers and text with the pages' revision numbers and editorial text, then import them:

```sh
python3 -m guide.corpus /path/to/sources.json /path/to/corpus.db
```

Keep the JSON file and database outside the repository. The application reads the local database for each question and does not download the source pages.

## Test

```sh
python3 -m unittest discover -s tests -v
```

The tests use a local fake provider and do not call a paid API. The continuous integration workflow runs these tests for each pull request.

## Sources

The intended sources are the editorial text of the Tolkien Gateway pages [The Council of Elrond](https://tolkiengateway.net/wiki/The_Council_of_Elrond) and [Fellowship of the Ring](https://tolkiengateway.net/wiki/Fellowship_of_the_Ring). Tolkien Gateway content is available under [CC BY-SA 4.0](https://tolkiengateway.net/wiki/Tolkien_Gateway:Copyrights), unless otherwise noted. The application links to the revision recorded during import.

Each answer includes source excerpts and translations when evidence is found. The application checks that excerpts occur in the retrieved text, but this check does not guarantee that the answer or translation is correct.
