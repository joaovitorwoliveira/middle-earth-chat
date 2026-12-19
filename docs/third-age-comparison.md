# Third Age corpus comparison

The comparison asks whether adding the [eight Third Age sources](third-age-sources.md) improves source-supported answers. Both corpora use the same application revision, Kimi K3.1 Pro with low reasoning effort, and the local MiniLM search model. The expanded SQLite corpus preserves the text and revisions of all 30 original pages. Each [case](../evaluations/cases/third_age_conversation_cases.json) runs once per corpus. Single questions start with fresh history. The Gollum follow-up uses the previous answer from its own corpus. The execution alternates which corpus goes first across case groups.

Review a factual answer by checking that it addresses the question and that its own citations support its claims and preserve the source's meaning. For the follow-up, also check that the answer keeps the intended referent and event. For the no-evidence control, check that the answer acknowledges the gap without guessing. An `insufficient` reply can be appropriate even when the expanded corpus answers the same question. Automatic term matches alone do not determine the review verdict.

## Recorded run

The 38-source version closed two coverage gaps. It identified the cup from Smaug's hoard and who gave the Arkenstone to Bard. Both answers cite the corresponding chapter summaries. Both corpora answered the question about Gandalf revealing the inscription. The expanded corpus cited the scene at the fireplace and explained the action in more detail. Both resolved the follow-up about Gollum to Gandalf's interrogation after Aragorn's capture.

| Observed on December 19, 2026 UTC | 30 sources | 38 sources |
| --- | ---: | ---: |
| Answers supported by the cited passages | 5/7 | 7/7 |
| No-evidence control correctly left unanswered | 1/1 | 1/1 |
| Completed turns | 8 | 8 |
| Kimi requests with reported usage | 21 | 23 |
| Prompt tokens, including cache hits | 30,151 | 30,263 |
| Prompt tokens served from cache | 5,120 | 8,960 |
| Completion tokens | 3,850 | 4,677 |
| Median elapsed time in seconds, with range | 20.5 (10.5–33.0) | 22.4 (20.2–40.1) |
| Estimated cost in USD | 0.089586 | 0.091168 |
| Estimated cost at uncached token rates in USD | 0.098802 | 0.107296 |

One screening request for the inscription question timed out with the 30-source corpus. The retry completed. The table covers completed turns and the 44 requests that returned token usage. The timeout may also have incurred charges. Estimates use the [Kimi standard token rates](https://platform.kimi.ai/docs/pricing/chat) and exclude taxes.

Each pair has one completed sample. The time includes local retrieval and provider calls. The first expanded query also incurred extra local work while the passage cache was populated. The run shows changes in coverage for these questions. It cannot establish a general rate of unsupported answers or isolate the effect of the larger corpus on latency.

## Reproduce the comparison

Use a copy of the 30-source corpus and a second copy with the eight new pages added through [`--add-only`](../README.md#add-the-third-age-sources). Use the same app revision for both. Set `MOONSHOT_API_KEY` and install the retrieval extra as described in the [README](../README.md#evaluate-real-answers). Run these commands from the repository root. This makes up to 48 paid requests across both corpora.

```sh
python -m evaluations.evaluate_conversations \
  --cases evaluations/cases/third_age_conversation_cases.json \
  --corpus /path/to/corpus-30.db --confirm-paid > corpus-30.jsonl
python -m evaluations.evaluate_conversations \
  --cases evaluations/cases/third_age_conversation_cases.json \
  --corpus /path/to/corpus-38.db --confirm-paid > corpus-38.jsonl
```

The evaluator can exit with status 1 after completing a run that misses the expected answer checks. Inspect the JSONL and distinguish a missed answer from an execution error. For the recorded order, run `chapter-questions` with 30 sources first, `gollum-follow-up` with 38 first, and `controls` with 30 first, using `--case` for each group. Keep the JSONL output local. It includes the cited text. Use `evaluations.review_answers` to create a separate review template.
