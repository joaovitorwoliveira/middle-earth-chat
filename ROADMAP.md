# Roadmap

Middle-earth Guide is a portfolio and learning project. This roadmap records intended outcomes, not completed features or fixed deadlines. Work should be delivered in small, reviewable pull requests.

## 1. Evaluation baseline

- Build a versioned set of questions covering supported answers, ambiguity, missing evidence, and known failures.
- Review answer correctness, whether citations support the answer, and translation accuracy separately.
- Produce a reproducible report. Keep paid model calls out of CI and use manual review where automated checks cannot establish correctness.

## 2. Observability and cost

- Trace each request and record model, duration, outcome, token usage, and estimated cost when available.
- Compare estimates with provider billing and document missing usage data.
- Evaluate LangWatch and Langfuse for integration effort, hosting, costs, privacy, and data retention before selecting a tool.

## 3. Public demo security

- Review abuse controls, request and input limits, secret handling, dependencies, and error messages.
- Document residual risks and operational procedures. A request counter is not a monetary spending cap.

## 4. Sources and retrieval

- Add sources with verified provenance, licensing, and revision information.
- Evaluate retrieval of relevant passages against the baseline before replacing the current full-context approach.
- Consider LangChain for source ingestion and retrieval when it improves the implementation. Compare answer quality, latency, and cost.

## 5. Model comparison and portfolio documentation

- Compare selected models on the same evaluation cases, recording quality, latency, and estimated cost.
- Document architecture, decisions, setup, evaluation results, limitations, and a real failure and its resolution.
