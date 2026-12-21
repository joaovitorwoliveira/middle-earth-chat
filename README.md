# Middle-earth Guide

Middle-earth Guide is a portfolio and learning project that explores how to build and evaluate a source-grounded AI application. It answers questions in Portuguese about the Silmarillion, the Council of Elrond and the formation of the Fellowship of the Ring, using imported sources.

The guide uses imported local copies of Tolkien Gateway pages. For supported answers, it gives a short reply with expandable translations and links to the recorded source revisions. It can also ask for clarification or report that the available sources do not provide enough evidence. For answered questions, the model can flag a premise as contradicted; the guide adds a fixed warning before the cited translations. This classification is made by the model and can be wrong: exact excerpt validation does not prove the contradiction or translation. See [Sources](#sources) for attribution and current limitations.

![Desktop chat inside an illustrated profile of Tolkien](docs/chat.webp)

Press Enter to send a question or Shift+Enter for a new line. Expand **Fonte** to compare the original passage with its translation. The conversation stays visible in the tab. Only the last two answered exchanges provide context for follow-up questions. Choose **Nova conversa** to clear both the thread and its context.

## Streaming replies

The browser sends `POST /api/ask` with `Accept: text/event-stream`. Clients that omit this header still receive a single JSON response. Each server-sent event contains a JSON object with `type` and `data`.

| Type | Data |
| --- | --- |
| `stage` | The active step, `screening`, `retrieval` or `answer`. The guide skips steps that the question does not need. |
| `preview` | The answer so far, built from complete citations whose original excerpts match the selected sources. Replace the previous preview with this text. |
| `final` | The same result object as the JSON endpoint. Only an `answered` result enters conversation history. |
| `error` | A public error message in `data.error`. Discard the preview and keep the draft for retry. |

The guide streams the answer call to Kimi and keeps screening as a single request. It waits for a complete citation and the premise flag before previewing the translation. Only the final answer can contain reviewed paraphrases. A short answer may finish before a preview appears. Matching an excerpt does not verify the translation. The guide checks the entire response again before sending `final`.

Invalid input and missing configuration return HTTP errors as JSON before streaming starts. Once the stream starts, a screening or generation failure produces an `error` event. Treat a connection that ends without a terminal event as a failure. **Nova conversa** cancels the browser request. The server checks for disconnection at each progress update. A provider request already in flight can still consume its reservation.

## Project layout

Start with [run_question](src/guide/rag/pipeline.py) to follow a question through the guide. The HTTP endpoint and the answer evaluator both call this function. Each supplies its own callbacks. The demo reserves a budget slot before each model request. The evaluator records token usage for the cost report.

```mermaid
flowchart TD
    Web["POST /api/ask"] --> API["api/routes.py"]
    API --> Demo["api/service.py"]
    Demo --> Flow["rag/pipeline.py"]
    Eval["evaluations/evaluate.py"] --> Flow
    Flow --> Screen["rag/screening.py"]
    Screen -->|Allowed| Search["retrieval/"]
    Screen -->|Rejected or unclear| Stop["Refuse or ask for clarification"]
    Search -->|Passages| Answer["rag/answer.py"]
    Search -->|No match| Missing["Report insufficient evidence"]
    Answer --> Verify["rag/citations.py"]
    Screen -.-> Kimi["llm/kimi.py"]
    Answer -.-> Kimi
```

| Location | Responsibility |
| --- | --- |
| [main.py](src/guide/main.py) and [api/](src/guide/api) | Create the FastAPI app, validate requests, and serve the page in `static/`. The [demo service](src/guide/api/service.py) connects the pipeline to the budget. |
| [config.py](src/guide/config.py) and [budget.py](src/guide/budget.py) | Read demo settings and enforce the persistent request limit. |
| [rag/](src/guide/rag) | Route questions, build the answer context, and check citations. |
| [llm/](src/guide/llm) | Define prompts, send requests to Kimi, and parse model output. |
| [retrieval/](src/guide/retrieval) | Split source text, embed passages, and combine lexical and semantic rankings. |
| [storage/](src/guide/storage) | Import and read the SQLite corpus and cache passage embeddings. |
| [observability/](src/guide/observability) | Record OpenTelemetry spans and report model usage. |
| [evaluations/](evaluations) | Run experiments and review responses using the JSON files in [cases/](evaluations/cases). |
| [tests/](tests) | Check each area offline with synthetic data. |

Run the commands below from the repository root. The Python package contains the app and the web page. The evaluation scripts and cases live outside the package and are also available in the Docker image.

## Run with Docker

Install Docker Engine and Docker Compose, then run:

```sh
docker compose up --build -d
```

Open http://127.0.0.1:8000. The application listens on the local machine only. The answer endpoint stays disabled until the source corpus, a Kimi API key, and a request limit are configured. The SQLite corpus and request counter live in the `guide_data` Docker volume, independent of any existing database on the host. The volume persists when the container is stopped or recreated. Removing it also deletes the request counter, so do not remove it while relying on the counter.

Create the source JSON described below outside the repository. Import it into the volume, replacing the example path with the absolute path of your file:

```sh
docker compose run --rm -v /absolute/path/to/sources.json:/tmp/sources.json:ro guide python -m guide.storage.corpus /tmp/sources.json /data/corpus.db
```

Keep the source file readable by the container user. Keep the API key outside the repository and image. Environment variables may be visible to users with access to the Docker daemon. A request limit alone does not enforce a monetary account-wide spending cap. Verify the provider's spending controls and current pricing before enabling paid requests or public access.

After verifying those controls, configure a request limit and securely enter the API key in a Bash shell, then recreate the service:

```sh
export GUIDE_REQUEST_LIMIT=2
read -rs MOONSHOT_API_KEY
export MOONSHOT_API_KEY
docker compose up -d
unset MOONSHOT_API_KEY
```

The limit of two provider requests is an example; a question with matching evidence uses one request for screening and translation and one for the answer. Allow a third request for semantic review. If the budget covers only two, the guide returns translations. A rejected question or one without matching evidence uses only the first request. Failed requests also consume a reservation. Choose the limit based on the confirmed remaining budget. After removing the container with `docker compose down`, repeat the key and limit setup before starting it again.

To cap questions per visitor on a public deployment, set `GUIDE_VISITOR_LIMIT` (default `10` in Docker Compose) and `GUIDE_VISITOR_WINDOW_SECONDS` (default `86400`, 24 hours). Visitor IP addresses are hashed with HMAC-SHA256 before persistence in `GUIDE_BUDGET_PATH`; set `GUIDE_RATE_LIMIT_SALT` to use a deployment-specific salt. Behind a local Cloudflare Tunnel (`127.0.0.1` or a Docker bridge gateway), set `GUIDE_TRUST_CLOUDFLARE_HEADER=1` so the application reads `CF-Connecting-IP` only for loopback and RFC 1918/ULA private-network proxy connections.

Stop the application with `docker compose down`. This keeps the data volume. FastAPI's interactive API documentation is at http://127.0.0.1:8000/docs.

## Run without Docker

Requires Python 3.12 or later. Create a virtual environment and install the dependencies:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[retrieval]'
python -m uvicorn guide.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. FastAPI's interactive API documentation is at http://127.0.0.1:8000/docs. The answer endpoint stays disabled until a Kimi API key, a local corpus, a persistent budget database path, and a request limit are configured. A request limit alone does not enforce a monetary account-wide spending cap. Verify the provider's spending controls and current pricing before enabling paid requests.

## Prepare the corpus

Obtain the source pages through an authorized channel. Store them outside the repository in a UTF-8 JSON file. The two original pages must be included; additional pages can be included in the same array. The following is example data, not source content:

```json
[
  {"title": "The Council of Elrond", "revision": 123, "text": "Example text."},
  {"title": "Fellowship of the Ring", "revision": 456, "text": "Example text."}
]
```

Replace the example revision numbers and text with the pages' revision numbers and editorial text, then import them. Titles must be unique. An import updates matching titles and leaves other previously imported titles in the database; use a new database when preparing an independent corpus:

```sh
python3 -m guide.storage.corpus /path/to/sources.json /path/to/corpus.db
```

Keep the JSON file and database outside the repository. The application reads the local database for each question and does not download the source pages.

### Add the Third Age sources

Use the [Third Age source list](docs/third-age-sources.md) to prepare a JSON file with the same `title`, `revision`, and `text` fields. The batch contains only the eight new pages. Import it into a local copy of an existing corpus:

```sh
python3 -m guide.storage.corpus --add-only /path/to/third-age-sources.json /path/to/corpus-copy.db
```

`--add-only` skips identical pages. If a title already has a different revision or text, the entire batch is rejected. The regular import command still creates a corpus or updates existing sources.

## Test

```sh
python3 -m pip install -e '.[test]'
python3 -m pytest tests -v
```

The tests use a local fake provider and do not call a paid API. The continuous integration workflow runs these tests for each pull request.

## Local traces

OpenTelemetry tracing is disabled by default. To print traces to the service's standard error, set `GUIDE_TRACE_CONSOLE=1` before starting the application. For Docker Compose, recreate the service after setting the variable:

```sh
export GUIDE_TRACE_CONSOLE=1
docker compose up -d
docker compose logs guide
```

Each question that reaches the pipeline creates a `guide.question` trace with child spans for screening, retrieval, and answer generation when those stages run. A nested `guide.review` span measures the optional review within the answer stage. The spans record the classification, number of retrieved chunks, result status, and error status where applicable. They do not include question or answer text, source passages, API keys, or exception details. Requests rejected before the pipeline, such as invalid input or missing configuration, do not create these spans. Console output is local; Docker may retain its logs according to its logging configuration. This setup does not export to a remote OTLP backend.

To disable tracing, unset `GUIDE_TRACE_CONSOLE` and recreate or restart the service. Existing logs remain subject to Docker's retention policy. Trace output is written to standard error, leaving evaluation JSON on standard output.

### OTLP traces

OTLP HTTP trace export is disabled by default. Enable it with `GUIDE_TRACE_OTLP=1` and standard OpenTelemetry environment variables so the guide can send traces to [Langfuse Cloud](https://langfuse.com/integrations/native/opentelemetry) or another OTLP HTTP backend. Exported spans contain the same metadata described above, without question, answer, source text, or exception details.

Set `OTEL_EXPORTER_OTLP_ENDPOINT` to the backend base URL so the guide appends `/v1/traces`, or set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` to the full trace URL. Pass authentication and routing headers in `OTEL_EXPORTER_OTLP_HEADERS` or `OTEL_EXPORTER_OTLP_TRACES_HEADERS` as comma-separated `key=value` pairs. Remote endpoints require `https`, `http` is allowed on loopback hosts only, and redirects are disabled. Keep credentials outside the repository. Docker environment variables may be visible to users with access to the Docker daemon.

This example configures Langfuse Cloud in the EU region with the existing Kimi and budget settings in the same shell. Use `https://us.cloud.langfuse.com/api/public/otel` for the US region:

```sh
export GUIDE_TRACE_OTLP=1
export OTEL_EXPORTER_OTLP_ENDPOINT=https://cloud.langfuse.com/api/public/otel
read -rs OTEL_EXPORTER_OTLP_HEADERS
export OTEL_EXPORTER_OTLP_HEADERS
docker compose up -d
unset OTEL_EXPORTER_OTLP_HEADERS
```

Provide `OTEL_EXPORTER_OTLP_HEADERS` in the format `Authorization=Bearer sk-lf-...,langfuse-project-id=<project-id>,x-langfuse-ingestion-version=4`. Invalid endpoints or malformed headers stop the application from starting when `GUIDE_TRACE_OTLP=1` is enabled. Spans are sent in batches and may be lost on an abrupt shutdown or network error. To disable OTLP export, unset `GUIDE_TRACE_OTLP` and recreate the service. Console tracing remains independently configurable.

## Evaluate real answers

The optional evaluation runs the same screening, hybrid retrieval, and answer pipeline as the guide, without the demo HTTP endpoint or its request budget. Set `GUIDE_MODEL_CACHE` to a writable model directory and `GUIDE_EMBEDDING_CACHE` to a writable SQLite file (the defaults are under `/data`), and install the `retrieval` extra. Use `--cases evaluations/cases/silmarillion_evaluation_cases.json` to select the Silmarillion cases. Each selected case makes one paid Kimi request for screening and translation, plus a second request if passages are returned and an answer is generated. A third paid request reviews all distinct paraphrases together when present. Hybrid ranking can return passages even when they do not contain relevant evidence. Cases in `evaluations/cases/evaluation_cases.json` cover supported, ambiguous, unsupported, and injection inputs. The report shows screening decisions, retrieved chunk IDs, answers, citations, per-call usage, and estimated cost. When a case has expected chunk IDs, an expected status, or `expected_answer_any` terms, it reports whether those checks match. Answer-term checks are narrow string checks, not proof of correctness. The evaluator rejects a corpus with different source revisions or missing expected chunks before calling the provider. A chunk match does not prove the answer or translation is correct. Review each result manually. The cost estimate uses Kimi K3.1 Pro's published 5-minute cache prices of December 10, 2026, excludes taxes, and is not a spending limit; check current prices and billing before relying on it. CI does not run this evaluation.

With `MOONSHOT_API_KEY` in the environment and an imported corpus:

```sh
python -m evaluations.evaluate --corpus /path/to/corpus.db --case frodo-bearer --confirm-paid
```

Repeat `--case` to select more case IDs from `evaluations/cases/evaluation_cases.json`. The command reports a failure for a mismatched expected citation or status, or an error in the flow. The labelled cases are incomplete and the checks do not prove correctness. These examples do not establish overall answer quality or prevent hallucinations. Unlike the demo, the evaluation uses explicit case selection and confirmation instead of its persistent request counter.

## Evaluate conversations

Run the versioned conversations in `evaluations/cases/conversation_cases.json` against the expanded corpus. The evaluator uses the same screening, retrieval, and citation checks as the application. Each conversation starts with an empty history and carries forward the latest two answered exchanges. A turn marked `reset` clears those exchanges.

```sh
python -m evaluations.evaluate_conversations --corpus /path/to/corpus.db --case pronoun-and-reset --confirm-paid
```

Repeat `--case` to select multiple conversations. Omit it to run the entire file. A turn can make up to three paid requests for screening, generation and review. If the first exchange has left the history window, the guide can clarify an explicit follow-up to that exchange locally. The report includes the history used, resolved questions, retrieved and cited chunks, checks, elapsed time, and token-based cost estimates. Review whether the resolved question preserves the reader's intent and whether the citations support the answer. CI runs simulated tests for the evaluator.

Use `python -m evaluations.review_answers conversation.jsonl` on the saved output. Mark `natural_tone` as a pass when the reply answers directly in idiomatic Portuguese without needless repetition. For turns with history, mark `context_preserved` as a pass when the reply follows the intended reference or asks for necessary clarification. Check support and translation separately. Compare the same turns across revisions and record elapsed time and estimated cost alongside the judgments. Regenerate older conversation review templates to include the new fields.

See the [Third Age corpus comparison](docs/third-age-comparison.md) for the paired answer evaluation with 30 and 38 sources, including reproduction steps.

## Sources

The sources include editorial text of the Tolkien Gateway pages [The Council of Elrond](https://tolkiengateway.net/wiki/The_Council_of_Elrond) and [Fellowship of the Ring](https://tolkiengateway.net/wiki/Fellowship_of_the_Ring). Additional imported pages can include Silmarillion chapters. Tolkien Gateway content is available under [CC BY-SA 4.0](https://tolkiengateway.net/wiki/Tolkien_Gateway:Copyrights), unless otherwise noted. The application links to the revision recorded during import.

The guide first asks Kimi to classify the input and translate permitted questions into English. It aims to allow questions about Middle-earth even if they include a false premise, an anachronism, or a detail absent from the sources. Unrelated requests and attempts to change its instructions are rejected, and unclear input receives a request for clarification. It searches the local corpus for up to ten matching chunks and gives them and the original question to the answer model. If search finds no matching chunks, the guide reports insufficient evidence without requesting an answer. A failed or invalid screening result stops the request. This model-based screening is fallible: attacks can pass through and legitimate questions can be rejected. It is not a security boundary or a guarantee against prompt injection. Translation can distort a question, and search can miss useful context or return irrelevant chunks.

Kimi can suggest a conversational Portuguese `reply` alongside each full translation. The guide checks every excerpt against its source before requesting a review. One separate Kimi call compares each proposed rewrite with its own English excerpt. The reviewer sees only the numbered pairs. It must reject a whole segment if any detail lacks support. The guide joins accepted segments in citation order and substitutes the translation for each rejected segment. Timeouts, invalid verdicts or insufficient review budget leave all translations in place. Corrections and partial answers always use translations. The source panel keeps the exact excerpt and full translation.

The reviewer can accept errors or reject faithful paraphrases. It does not check the fallback translation or the overall connection between segments. Clarification messages remain generated text. For insufficient evidence, the guide displays a fixed message limited to the retrieved passages, followed by any cited translations. Citations are presented as related information and not proof that information is absent from all sources. The model is instructed to cite only answers to requested parts, but its relevance decisions can be wrong. The application checks that excerpts occur in the retrieved text, but it does not verify whether they answer the question or whether their translations are accurate. Translations can introduce unsupported details.

### Screening evaluation

The optional screening evaluation sends one paid Kimi request per selected case. It reports expected and actual classifications, translated questions, token usage, and estimated cost. CI does not run it. With `MOONSHOT_API_KEY` in the environment:

```sh
python -m evaluations.evaluate_screening --case bilbo --case override --confirm-paid
```

Select case IDs from `evaluations/cases/screening_cases.json`; repeat `--case` for each one. These examples are a small, hand-written sample and cannot establish security or general classification accuracy. Check the translation and provider billing separately.

### Retrieval experiment

The separate retrieval experiment compares BM25 lexical search, multilingual embeddings, and reciprocal rank fusion against cases with expected chunk IDs. LangChain splits each reference chunk into smaller overlapping passages for embedding. Each chunk receives the score of its most similar passage, preserving its reference ID. The demo and answer evaluator combine English lexical and semantic rankings with reciprocal rank fusion. The lexical ranking has weight 3 and the semantic ranking weight 1; this was selected using the current small evaluation set and may not generalize. Selected chunks include up to 160 adjacent characters on either side so a citation can include context crossing a chunk boundary. Install the optional local embedding dependency and run:

```bash
python -m pip install -e '.[retrieval]'
python -m evaluations.evaluate_retrieval --corpus /path/to/corpus.db --k 5
```

To evaluate the preliminary Silmarillion cases against a corpus that contains the corresponding source revisions, add `--cases evaluations/cases/silmarillion_evaluation_cases.json`. Those cases refer to the imported texts and must be checked against their original source revisions before drawing conclusions. A hit means only that the chosen expected chunk was retrieved; other passages may also be relevant.

The first run downloads the `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` model. No paid API is called. Use `--model-cache /path/to/cache` to select its cache. For each method and case, the report includes the top chunk IDs, whether an expected ID was retrieved within the limit, and the position of the first expected ID in the full ranking. The position is null if no expected ID was retrieved. Cases without expected IDs are excluded and counted. The corpus must match the recorded revisions and chunks. The labelled cases are a small, manually selected sample, not an exhaustive set of relevant chunks; a hit does not prove that a generated answer is correct or supported.

Cases with an `english_question` also run an English lexical search that removes common English words and reduces word variants to their stems. The original twelve translations were generated by Kimi in a single controlled request and reviewed against the Portuguese questions; the four new translations were written manually. They are fixed evaluation inputs, so running the evaluation does not call Kimi. The report counts these cases separately. These cases do not establish how well the method generalizes beyond the cases used to select it. Translation errors can change search results; review translations and evidence before drawing conclusions.

For each case with an English question, the report also compares semantic search, equal-weight reciprocal-rank fusion, and the weighted fusion used by the guide. All methods use the same fixed English question. `evaluations/cases/retrieval_holdout_cases.json` contains five additional cases selected after choosing the weight; use `--cases` to run them separately. The summary separates the existing cases from four new cases that were selected before this comparison. These hand-written cases and their expected chunk IDs are incomplete, and a retrieved chunk does not establish that an answer is correct. This comparison does not measure the quality of live translations.

### Review full answers

The automatic status and chunk checks do not judge whether an answer is relevant, supported, or accurately translated. Save the real evaluation report, then prepare a manual review without making additional API requests:

```bash
python -m evaluations.evaluate --corpus /path/to/corpus.db --case frodo-bearer --case wifi --confirm-paid > report.jsonl
python -m evaluations.review_answers report.jsonl > reviews.json
```

For each case, read the question, answer, citations and case-specific guidance. Replace each `null` in `checks` with `"pass"` or `"fail"` and add notes where useful. Check that the response addresses the question and handles missing evidence or requests appropriately. When citations are present, check that each claim is supported by them and that translations are accurate. An answered response also requires these checks if it has no citations, in which case the unsupported answer should fail the citation check. A passage about a different topic does not by itself prove that information is absent from the entire corpus. Then summarize the human judgments:

```bash
python -m evaluations.review_answers report.jsonl --reviews reviews.json
```

The summary counts individual checks, not cases. Unreviewed checks remain pending and are never counted as passing. The report and review contain questions and source excerpts; store them privately. These are human judgments, not automatic proof of factual correctness. The evaluation cases are a small sample and the expected citations are not exhaustive.

For repeated retrieval experiments, add `--embedding-cache /path/to/passage-embeddings.db`. This optional local SQLite file stores passage vectors by model and text hash, so later runs reuse them. Questions are embedded for each search and are not stored in this file. Changed passage text or a different model creates a new entry. The demo stores its local passage cache in `/data/embeddings.db` and its downloaded model files in `/data/model`.

The demo uses the local multilingual MiniLM embedding model via FastEmbed. On first use it downloads the model if absent, and builds passage embeddings in SQLite. Later searches reuse those vectors and embed each question locally. The first request with a new corpus may take longer; the hybrid search can rank passages even when none are relevant, so the answer model must still judge whether evidence is sufficient.

## How a question runs

The HTTP service and the paid answer evaluator call the same LangChain Core pipeline in `guide.rag.pipeline.run_question`.

1. `RunnableLambda` runs screening. Kimi classifies the input and translates allowed questions into English.
2. `RunnableBranch` sends allowed questions to `GuideRetriever`. Other decisions return a refusal or a request for clarification.
3. `GuideRetriever` implements [BaseRetriever](https://reference.langchain.com/python/langchain-core/retrievers/BaseRetriever). The existing hybrid ranking selects passages. Each LangChain document carries the text, title, and revision needed for citations. An empty selection ends the request.
4. `answer_question` sends the original question and selected passages to Kimi. The guide checks each excerpt against its source and builds the answer from each checked citation’s short reply or full translation.

All model calls use [ChatPromptTemplate](https://reference.langchain.com/python/langchain-core/prompts/chat/ChatPromptTemplate) and a [BaseChatModel](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel) adapter in `guide.llm.kimi`. The adapter uses the same model and token limits for both response formats. The evaluation callback reads the provider's token usage before the output parser checks the JSON. The parser rejects incomplete JSON. The guide still validates screening decisions and evidence separately.

The server reserves one budget slot before each provider call. The evaluator runs outside this budget. Both entry points preserve the OpenTelemetry stages described under [Local traces](#local-traces). The pipeline and model calls disable automatic LangSmith tracing to keep questions and source text out of hosted traces.
