# Middle-earth Guide

Middle-earth Guide is a source-grounded Q&A web application in Portuguese about Tolkien's Middle-earth. It answers questions from 38 locally imported Tolkien Gateway pages covering *The Silmarillion*, *The Hobbit*, and *The Lord of the Rings*, checks every cited English excerpt against the local SQLite corpus, reviews paraphrases before displaying them, and streams responses over Server-Sent Events (SSE).

**Live demo:** [middle-earth-guide.jvwo.com.br](https://middle-earth-guide.jvwo.com.br)

The public deployment runs behind a Cloudflare Tunnel with a cap of 10 questions per visitor every 24 hours and a global request budget. The landing screen also includes three recorded example conversations that load locally without calling the model API or consuming the visitor quota.

| Landing screen with recorded examples | Answered turn with expanded source citation |
| --- | --- |
| ![Middle-earth Guide landing screen with Fellowship pixel sprites and three recorded example cards](docs/home.webp) | ![Middle-earth Guide conversation view with an expanded Fonte panel showing the original English excerpt and Portuguese translation](docs/chat.webp) |

## Architecture

Every question from the HTTP endpoint and the answer evaluators runs through the same LangChain Core pipeline in [`run_question`](src/guide/rag/pipeline.py). The web service adds IP rate limiting and a global budget slot before each provider call, while the evaluators attach token-usage callbacks for cost reporting. Automatic LangSmith tracing is disabled with `tracing_context(enabled=False)` so user questions and source text stay out of hosted trace payloads.

```mermaid
flowchart TD
    Web["POST /api/ask"] --> Routes["api/routes.py (rate limit & SSE)"]
    Routes --> Service["api/service.py (global budget)"]
    Service --> Pipeline["rag/pipeline.py (LangChain Core)"]
    Eval["evaluations/"] --> Pipeline
    Pipeline --> Screen["rag/screening.py"]
    Screen -->|Allowed| Retrieval["retrieval/ (BM25 + MiniLM RRF)"]
    Screen -->|Rejected or unclear| Stop["Refuse or ask for clarification"]
    Retrieval -->|Top 10 chunks| Answer["rag/answer.py (streamed JSON)"]
    Retrieval -->|No match| Missing["Report insufficient evidence"]
    Answer --> Citations["rag/citations.py (exact match + semantic review)"]
    Screen -.-> Kimi["llm/kimi.py (kimi-k3.1-pro)"]
    Answer -.-> Kimi
    Citations -.-> Kimi
    Pipeline -.-> OTLP["observability/telemetry.py (OTLP HTTP)"]
```

### How a question runs

1. **Screening and translation.** A `RunnableLambda` calls `kimi-k3.1-pro` with low reasoning effort to classify the input (`allow`, `reject`, or `clarify`), resolve follow-up pronouns from up to two prior answered exchanges, and translate allowed questions into English. Explicit follow-ups to exchanges that have already left the two-turn window are clarified locally without a provider call.
2. **Hybrid retrieval.** A `RunnableBranch` routes allowed questions to `GuideRetriever` (a LangChain `BaseRetriever`). Retrieval fuses English stemmed BM25 lexical ranking (weight 3) with local multilingual embeddings from `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` via FastEmbed (weight 1) using reciprocal rank fusion. It returns up to 10 chunks, each expanded by up to 160 adjacent characters on either side to preserve sentences crossing chunk boundaries.
3. **Grounded generation and streaming.** `answer_question` sends the original question and the retrieved chunks to Kimi as a streamed JSON response. As each citation completes, the server checks that its English excerpt appears verbatim in the selected source before emitting a `preview` event with the full Portuguese translation.
4. **Batched semantic review.** Before sending `final`, the server rechecks all excerpts against the corpus and sends distinct conversational paraphrases alongside their English excerpts to `review_with_kimi` in one batch. Accepted paraphrases replace the formal translations in the final reply. Rejected paraphrases, timeouts, invalid verdicts, false-premise warnings, partial answers, or insufficient review budget fall back to the full translations. Every citation remains expandable under **Fonte** with the original English excerpt, the full translation, and a link to the imported Tolkien Gateway revision.
5. **Limits and observability.** `rate_limit.py` stores HMAC-SHA256 hashes of visitor IP addresses in SQLite to enforce the 24-hour visitor cap, trusting `CF-Connecting-IP` only from loopback and private-network proxies when `GUIDE_TRUST_CLOUDFLARE_HEADER=1`. `budget.py` enforces the persistent global request cap. `telemetry.py` exports OpenTelemetry spans (`guide.question`, `guide.screening`, `guide.retrieval`, `guide.answer`, and `guide.review`) over OTLP HTTP or standard error without recording question text, answers, source passages, or exception details.

### Project layout

| Location | Responsibility |
| --- | --- |
| [main.py](src/guide/main.py) and [api/](src/guide/api) | Build the FastAPI app, validate inputs, stream SSE responses, serve `static/`, and wire budget and visitor rate limits. |
| [config.py](src/guide/config.py), [budget.py](src/guide/budget.py), and [rate_limit.py](src/guide/rate_limit.py) | Parse environment settings, enforce the persistent global request cap, and enforce per-visitor 24-hour limits with hashed IP addresses. |
| [rag/](src/guide/rag) | Run the LangChain Core pipeline, handle screening and expired follow-ups, generate answers, and validate excerpts and paraphrases. |
| [llm/](src/guide/llm) | Define prompts, wrap `kimi-k3.1-pro` in a LangChain `BaseChatModel`, stream deltas, and parse JSON output. |
| [retrieval/](src/guide/retrieval) | Split sources into chunks, compute local MiniLM passage embeddings, and combine lexical and semantic rankings with RRF. |
| [storage/](src/guide/storage) | Import and read the SQLite corpus and cache passage embeddings by model and text hash. |
| [observability/](src/guide/observability) | Emit OpenTelemetry spans to stderr or an OTLP HTTP endpoint and capture token usage for evaluations. |
| [static/](src/guide/static) | Serve the light neutral chat UI, pixel-art SVG sprites from `herdr-middle-earth`, and three local recorded conversations in `examples.js`. |
| [evaluations/](evaluations) | Run paid answer, conversation, screening, and retrieval evaluations from the case sets in [cases/](evaluations/cases). |
| [tests/](tests) | Verify every backend module offline with synthetic data and test the browser UI with Node. |

## Measured evaluations

Paid evaluations run on demand outside CI so pull requests never spend API credits. Two recorded evaluations shaped the current system.

### Corpus expansion (30 to 38 sources)

Adding four *The Hobbit* chapter summaries and four *The Lord of the Rings* chapter summaries to the original 30-source corpus (28 *Silmarillion* pages plus *The Council of Elrond* and *Fellowship of the Ring*) closed two coverage gaps on a paired 8-turn conversation run using the same application revision, `kimi-k3.1-pro` with low reasoning effort, and local MiniLM retrieval. See [Third Age corpus comparison](docs/third-age-comparison.md) for the full run and reproduction commands, and [Third Age source list](docs/third-age-sources.md) for the exact revision IDs.

| Observed on December 19, 2026 UTC | 30 sources | 38 sources |
| --- | ---: | ---: |
| Factual answers supported by cited passages | 5/7 | 7/7 |
| No-evidence control correctly left unanswered | 1/1 | 1/1 |
| Kimi requests with reported usage | 21 | 23 |
| Median elapsed time in seconds (range) | 20.5 (10.5 to 33.0) | 22.4 (20.2 to 40.1) |
| Estimated cost in USD | 0.089586 | 0.091168 |

### Semantic paraphrase review

To produce natural Portuguese replies without relaxing grounding, three paraphrase validators were compared on a development challenge set of 18 labeled excerpt-and-reply pairs (7 faithful rewrites and 11 unsupported rewrites), plus 6 additional cases (2 faithful and 4 unsupported) evaluated with the final reviewer. Because these cases were used to tune the prompt, they measure development behavior rather than unseen generalization.

| Validator on first 18 development pairs | Faithful accepted | False rejections | Unsupported accepted |
| --- | ---: | ---: | ---: |
| Previous word-order rules | 2/7 | 5 | 0/11 |
| Local quantized `mDeBERTa-v3-base-mnli-xnli` (CPU ONNX, 894 MiB peak RSS) | 4/7 | 3 | 0/11 |
| Batched Kimi semantic reviewer (final prompt) | 6/7 | 1 | 0/11 |

On the 6 additional cases, the final Kimi reviewer accepted 2/2 faithful pairs and 0/4 unsupported pairs. The batched review adds at most one extra Kimi request per answered turn and falls back to the full translation whenever a paraphrase is rejected or the review call cannot run.

### Automated offline test suite

Continuous integration runs on pull requests and pushes to `development` without paid APIs. At this revision, the suite runs 239 Python tests with `pytest` using a local fake provider, 3 browser UI tests with `node --test`, bytecode compilation checks, and an end-to-end Docker Compose smoke test verifying SQLite corpus and budget persistence across container restarts.

## Known limitations and failure modes

- **Observed failure mode in semantic review (intent versus completion).** While testing *"Quem criou os Sete Pais dos Anões?"*, the cited passage from *Of Aulë and Yavanna* stated only that Aulë *"secretly decided to create the Seven Fathers of the Dwarves"*. The initial semantic reviewer accepted the paraphrase *"Ele os criou em segredo"* ("He created them in secret"), turning a decision into a completed action. Adding an explicit rule distinguishing intent from completion caused the reviewer to reject that paraphrase and fall back to the full translation. That tightened precision, while also causing one false rejection of a cautious valid paraphrase on the 18-pair challenge set (6/7 instead of 7/7).
- **Exact excerpt checks do not verify translations or synthesis.** Substring verification proves only that each cited English excerpt occurs in the retrieved passage. Translations can still introduce subtle errors, false-premise warnings are model judgments that can be wrong, and the semantic reviewer checks each excerpt-and-reply pair independently without auditing cross-source reasoning.
- **Correlated generator and reviewer errors.** The same model family (`kimi-k3.1-pro`) generates answers and reviews paraphrases, so correlated mistakes remain possible.
- **Screening is not a security boundary.** Model-based screening filters unrelated requests and prompt-injection attempts on a best-effort basis. Attacks can still pass through, and legitimate questions can be rejected or distorted during translation.
- **Bounded corpus coverage.** The live demo indexes 38 imported Tolkien Gateway pages. Questions outside those pages return an insufficient-evidence notice or related passages rather than full legendarium coverage.

## Using the interface and streaming API

Press Enter to send a question or Shift+Enter for a new line. Click any of the three recorded examples on the landing screen to inspect multi-turn answers, citations, and insufficient-evidence handling without consuming the visitor quota. Expand **Fonte** under any reply to compare the original English excerpt, the full Portuguese translation, and the source revision link. The browser keeps the thread visible in the tab, sends only the last two answered exchanges as follow-up context, and clears both the thread and context when you choose **Nova conversa**.

The browser sends `POST /api/ask` with `Accept: text/event-stream`. Clients that omit this header receive a single JSON response. Each server-sent event contains a JSON object with `type` and `data`.

| Event `type` | Payload in `data` |
| --- | --- |
| `stage` | Active step (`screening`, `retrieval`, or `answer`). Unused steps are skipped. |
| `preview` | Answer built so far from complete citations whose English excerpts matched the retrieved sources. Replace the previous preview with this text. |
| `final` | Same result object returned by the JSON endpoint. Only an `answered` result enters conversation history. |
| `error` | Public error message in `data.error`. Discard any preview and keep the draft text for retry. |

Invalid input, rate-limit exhaustion (`429`), and missing configuration return HTTP JSON errors before streaming starts. Once streaming begins, a screening or generation failure emits an `error` event. Selecting **Nova conversa** aborts the in-flight browser request; the server checks for client disconnection at each progress update, though an upstream provider call already in flight can still consume its budget reservation.

## Run locally

Run all commands from the repository root.

### Run with Docker

Install Docker Engine and Docker Compose, then build and start the service:

```sh
docker compose up --build -d
```

Open `http://127.0.0.1:8000` (interactive OpenAPI docs live at `http://127.0.0.1:8000/docs`). The container listens on loopback only. The answer endpoint stays disabled until a local corpus, `MOONSHOT_API_KEY`, and `GUIDE_REQUEST_LIMIT` are configured. The `guide_data` Docker volume persists the SQLite corpus (`/data/corpus.db`), passage embedding cache (`/data/embeddings.db`), model cache (`/data/model`), and budget and rate-limit database (`/data/budget.db`) across restarts. Do not delete the volume if you rely on the persistent request counter.

Create the source JSON outside the repository and import it into the volume:

```sh
docker compose run --rm -v /absolute/path/to/sources.json:/tmp/sources.json:ro guide python -m guide.storage.corpus /tmp/sources.json /data/corpus.db
```

Keep the source JSON and API key outside the repository and image. Verify provider billing caps before enabling paid requests; `GUIDE_REQUEST_LIMIT` counts upstream calls made by this container and is not an account-wide monetary cap.

Configure a request limit and pass `MOONSHOT_API_KEY` from your shell without writing it to disk, then recreate the service:

```sh
export GUIDE_REQUEST_LIMIT=10
read -rs MOONSHOT_API_KEY
export MOONSHOT_API_KEY
docker compose up -d
unset MOONSHOT_API_KEY
```

One answered question uses up to three provider requests: screening and translation, answer generation, and optional batched paraphrase review. If only two reservations remain, the guide skips review and returns full translations. Rejected questions and questions with no matching passages use one request. Failed upstream calls also consume a reservation.

For public deployments, configure per-visitor limits and proxy IP handling with these environment variables:

| Variable | Default in `compose.yaml` | Purpose |
| --- | --- | --- |
| `GUIDE_VISITOR_LIMIT` | `10` | Maximum questions per visitor within the rolling window. |
| `GUIDE_VISITOR_WINDOW_SECONDS` | `86400` | Rolling window length in seconds (24 hours). |
| `GUIDE_RATE_LIMIT_SALT` | empty | Deployment-specific HMAC-SHA256 salt for hashing visitor IP addresses in `GUIDE_BUDGET_PATH`. |
| `GUIDE_TRUST_CLOUDFLARE_HEADER` | `0` | Set to `1` behind a local Cloudflare Tunnel (`127.0.0.1` or Docker bridge / RFC 1918 / ULA private proxy) to read `CF-Connecting-IP`. |

Stop the application while keeping the data volume:

```sh
docker compose down
```

### Run without Docker

Requires Python 3.12 or later:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[retrieval]'
python -m uvicorn guide.main:app --host 127.0.0.1 --port 8000
```

Set `MOONSHOT_API_KEY`, `GUIDE_CORPUS_PATH`, `GUIDE_BUDGET_PATH`, and `GUIDE_REQUEST_LIMIT` in the environment to enable `POST /api/ask`. On first search, FastEmbed downloads `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` to `GUIDE_MODEL_CACHE` (default `/data/model`) and caches passage vectors in `GUIDE_EMBEDDING_CACHE` (default `/data/embeddings.db`).

### Prepare the corpus

Obtain Tolkien Gateway pages through an authorized channel and save them outside the repository as a UTF-8 JSON array with unique `title` values. The following block is example structure, not source content:

```json
[
  {"title": "The Council of Elrond", "revision": 123, "text": "Example text."},
  {"title": "Fellowship of the Ring", "revision": 456, "text": "Example text."}
]
```

Import the JSON file into SQLite:

```sh
python3 -m guide.storage.corpus /path/to/sources.json /path/to/corpus.db
```

An import updates matching titles and keeps other previously imported titles in the database. Use a fresh SQLite path when building an independent corpus.

### Add the Third Age sources

Use the [Third Age source list](docs/third-age-sources.md) to prepare a JSON batch containing the eight additional chapter pages with `title`, `revision`, and `text` fields, then import them into a copy of the existing corpus:

```sh
python3 -m guide.storage.corpus --add-only /path/to/third-age-sources.json /path/to/corpus-copy.db
```

The `--add-only` flag skips identical pages and rejects the entire batch if any title already exists with a different revision or text.

## Observability

OpenTelemetry tracing is disabled by default. Every question reaching the pipeline creates a `guide.question` trace with child spans `guide.screening`, `guide.retrieval`, `guide.answer`, and nested `guide.review` when those stages run. Spans record screening decisions, retrieved chunk counts, result status, and error status only. They omit question text, answers, source passages, API keys, and exception messages.

### Console traces

Set `GUIDE_TRACE_CONSOLE=1` to write spans to standard error (keeping evaluation JSON on standard output):

```sh
export GUIDE_TRACE_CONSOLE=1
docker compose up -d
docker compose logs guide
```

### OTLP traces

Set `GUIDE_TRACE_OTLP=1` with standard OpenTelemetry environment variables to export spans over OTLP HTTP to [Langfuse Cloud](https://langfuse.com/integrations/native/opentelemetry) or another OTLP HTTP backend. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to the base URL (the guide appends `/v1/traces`) or `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to the full trace URL. Pass authentication headers in `OTEL_EXPORTER_OTLP_HEADERS` or `OTEL_EXPORTER_OTLP_TRACES_HEADERS` as comma-separated `key=value` pairs. Remote endpoints require `https`, `http` is permitted on loopback hosts only, redirects are disabled, and malformed endpoints or headers fail startup closed.

Example for Langfuse Cloud (use `https://us.cloud.langfuse.com/api/public/otel` for the US region or `https://cloud.langfuse.com/api/public/otel` for EU):

```sh
export GUIDE_TRACE_OTLP=1
export OTEL_EXPORTER_OTLP_ENDPOINT=https://us.cloud.langfuse.com/api/public/otel
read -rs OTEL_EXPORTER_OTLP_HEADERS
export OTEL_EXPORTER_OTLP_HEADERS
docker compose up -d
unset OTEL_EXPORTER_OTLP_HEADERS
```

Provide `OTEL_EXPORTER_OTLP_HEADERS` in the format `Authorization=Bearer sk-lf-...,langfuse-project-id=<project-id>,x-langfuse-ingestion-version=4`. Unset `GUIDE_TRACE_OTLP` and recreate the container to disable export.

## Test and evaluate

### Offline test suite

```sh
python3 -m pip install -e '.[test]'
python3 -m pytest tests -v
node --test tests/ui/chat.test.mjs
python3 -m compileall -q src/guide evaluations
```

All tests run offline with a fake model provider and synthetic fixtures.

### Evaluate real answers

The answer evaluator runs the same screening, hybrid retrieval, generation, and citation checks outside the demo HTTP budget. Install the `retrieval` extra, set `MOONSHOT_API_KEY`, and point `GUIDE_MODEL_CACHE` and `GUIDE_EMBEDDING_CACHE` to writable local paths. Pass `--confirm-paid` and select cases from `evaluations/cases/evaluation_cases.json` or `evaluations/cases/silmarillion_evaluation_cases.json`:

```sh
python -m evaluations.evaluate --corpus /path/to/corpus.db --case frodo-bearer --confirm-paid
```

Repeat `--case` to run multiple cases. Each answered case makes up to three paid Kimi calls (screening, answer, and review). The evaluator validates source revisions and expected chunks before calling the API, reports per-call token usage and estimated USD cost using `evaluations/cost.py`, and outputs JSONL. Save the output locally and prepare a human review file without extra API calls:

```sh
python -m evaluations.evaluate --corpus /path/to/corpus.db --case frodo-bearer --case wifi --confirm-paid > report.jsonl
python -m evaluations.review_answers report.jsonl > reviews.json
python -m evaluations.review_answers report.jsonl --reviews reviews.json
```

Replace each `null` check in `reviews.json` with `"pass"` or `"fail"` before running the summary command. Keep JSONL reports and review files local because they contain source excerpts.

### Evaluate conversations

Run multi-turn cases from `evaluations/cases/conversation_cases.json` or `evaluations/cases/third_age_conversation_cases.json` carrying forward up to two answered exchanges per conversation:

```sh
python -m evaluations.evaluate_conversations --corpus /path/to/corpus.db --case pronoun-and-reset --confirm-paid
```

Review saved JSONL outputs with `python -m evaluations.review_answers conversation.jsonl`, checking `natural_tone`, `context_preserved`, citation support, and translation fidelity separately.

### Screening and retrieval experiments

Run targeted screening checks (one paid Kimi call per selected case in `evaluations/cases/screening_cases.json`):

```sh
python -m evaluations.evaluate_screening --case bilbo --case override --confirm-paid
```

Run offline hybrid retrieval experiments comparing BM25, local MiniLM embeddings, equal-weight RRF, and the 3:1 lexical-to-semantic RRF used by the application (no paid API calls):

```sh
python -m evaluations.evaluate_retrieval --corpus /path/to/corpus.db --k 5
```

Pass `--cases evaluations/cases/retrieval_holdout_cases.json` for the holdout cases, `--cases evaluations/cases/silmarillion_evaluation_cases.json` for Silmarillion cases, `--model-cache /path/to/cache`, and `--embedding-cache /path/to/passage-embeddings.db` to reuse passage vectors across runs.

## Sources and credits

- **Editorial corpus.** Text is imported locally from [Tolkien Gateway](https://tolkiengateway.net/) pages under [CC BY-SA 4.0](https://tolkiengateway.net/wiki/Tolkien_Gateway:Copyrights), unless otherwise noted. Every citation links to the exact revision recorded at import time.
- **Pixel-art sprites.** Character sprites in `src/guide/static/sprites/` are adapted from [herdr-middle-earth](https://github.com/joaovitorwoliveira/herdr-middle-earth) under the MIT license.
