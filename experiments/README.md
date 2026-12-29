# Five ways to answer the same catalogue questions

[Project](../README.md) · [Results](test-results.json) · [Predictions](test-predictions.json) · [Questions](test-questions.json) · [Reference](test-reference.json) · [Reproduce](#reproduce)

**What does the graph add once text retrieval is already strong?** With the same final reader, hybrid RAG passed 49 of 60 dialogues. Both graph configurations passed 59. They recovered six four-edge paths, three cross-language lookups and one bounded absence. The ten gains belong to the graph-assisted pipeline as a whole. The controller comparison isolates a different effect.

## Results

The test contains 20 dialogues per task family. The follow-up group has two turns per dialogue. Each of the other groups has one.

| System | Follow-ups / 20 | Evidence / 20 | Relations / 20 | Complete / 60 | Exact turns / 80 | Exact with source IDs / 80 |
|---|---:|---:|---:|---:|---:|---:|
| A · Model alone | 0 | 0 | 2 | 2 | 2 | 0 |
| B · Dense RAG | 0 | 0 | 2 | 2 | 4 | 1 |
| C · Hybrid RAG | 16 | 20 | 13 | 49 | 66 | 65 |
| D · Fixed GraphRAG | 19 | 20 | 20 | 59 | 79 | 77 |
| E · Agentic GraphRAG | 19 | 20 | 20 | 59 | 79 | 77 |

The first two systems passed the same two no-path questions without citing records. Their guesses happen to match the bounded reference. The source column makes that distinction visible. D and E verified both negative paths but the reader omitted citations for them.

| System | Graph reads | Logical model requests | Input tokens | Output tokens | Total tokens |
|---|---:|---:|---:|---:|---:|
| A | 0 | 80 | 21,207 | 910 | 22,117 |
| B | 0 | 80 | 33,229 | 1,060 | 34,289 |
| C | 0 | 80 | 40,980 | 1,720 | 42,700 |
| D | 176 | 170 | 99,089 | 5,519 | 104,608 |
| E | 197 | 160 | 92,584 | 5,199 | 97,783 |

Counts include planning and the common reader. Identical requests count once per logical use even when their response is reused. The archive contains 343 unique signatures for 570 logical requests. These counts exclude local embedding and reranking work. They measure neither wall-clock time nor billed cost.

## Why the controllers tie

[![Case N055. The fixed controller asks for clarification. The agent checks the condition. The shared reader receives the same three records and gives the same answer.](../docs/media/comparison.png)](../docs/agent.html#comparison)

The two controllers produced **identical final-reader inputs on all 80 turns**. The shared reader gets the same result when supplied the same request. The [paired diagnostic](compare.py) reveals two differences before that stage.

- **Ten fewer model requests.** On the second turns of N011–N020, the agent resolved a single field and a known ordinal directly from [working memory](../core/gallery/memory.py). That saved 6,825 logical tokens.
- **Twenty-one additional graph reads.** On N055–N060, both initial proposals and their reviews failed to produce valid conditional plans. The fixed controller requested clarification. The agent [recovered the complete condition locally](../core/gallery/intent.py), checked both objects and selected the correct branch. Three questions returned shared exhibitions. Three required a category comparison. Hybrid retrieval had already found both endpoints, so filling the remaining slots produced the same records in both conditions.

The controlled reader can answer from text even when the controller requests clarification. In the [visitor-facing evaluation](../docs/benchmarks.md#controller-comparison), the application’s own scope, evidence and clarification decisions count directly. That separate replay has 86 turns and a score of 56/60 for both controllers.

**Shared failure, N012.** Both controllers identified `2025.20` as the first work and read its material. The reader selected `ivory` from the second object, `1942.489`. Sorting cards by accession number removed the selection order. The recorded inputs show where the mismatch occurred. They do not establish its cause. A future experiment could preserve typed bindings at the reader boundary and evaluate on unseen questions.

## Why the simple baseline struggles

Forty-four of the 60 first turns specify one or two accession numbers. The remaining 16 use quotations or Chinese paraphrases. The [retrieval diagnostics](test-ranks.json) count first turns where **all requested target objects** occur in the first three records. Intermediaries are excluded from this diagnostic.

| Ranking | Explicit identifiers / 44 | Text clues / 16 |
|---|---:|---:|
| Dense only | 0 | 1 |
| Dense with exact identifiers first | 44 | 1 |
| BM25 + E5 fusion and cross-encoder, before exact matching | 27 | 13 |
| Hybrid with exact identifiers first | 44 | 13 |

The middle rows are retrieval-only controls. A literal accession lookup solves the identifier portion of this benchmark. Dense search on full Chinese questions over short English catalogue cards is a weak match for this task. The gap between B and C includes identifier handling, lexical matching and reranking. **C is the main text comparison.** Its weaknesses concentrate in indirect paths and cross-language clues. These scores cannot predict generic document QA performance.

## What was held constant

[The sampler](sample.py) uses a fixed seed and catalogue fields. It chooses distinct complete objects and rejects targets linked by parent record, identical normalized description or fun fact, or matching image digest across the new pools. It screens accession numbers and object IDs against the earlier question and reference files. This check covers explicit targets. The searchable catalogue, potential intermediate works and task styles can overlap earlier work.

The [six-dialogue pilot](pilot-questions.json) exposed repeated historical answers and inconsistent path formatting. I separated history from the active question and clarified the array format before the formal run. The [protocol manifest](protocol.json) fixes both splits, reference files, rankings, code and raw catalogue. Pilot results are [reported separately](pilot-results.json). The test set is now a regression fixture.

The 60 test dialogues use 90 distinct target objects. The set includes four manually phrased Chinese clues, six quotation follow-ups, ten ordinal follow-ups, twenty field and source checks, fourteen path questions and six conditional comparisons. Templates make related cases correlated. The set is small and task-specific.

### Pipeline

Every arm uses DeepSeek Flash with temperature zero, thinking disabled, JSON output and a 140-token limit for the shared reader. [The runner](run.py) passes the same prior user questions and current question. No answer key, task ID, reference answer or previous gold response enters a model request. A controller maintains its own bindings across turns.

| Arm | How records reach the shared reader |
|---|---|
| A | No records. The model may use prior knowledge or return unknown. |
| B | [Multilingual E5](retrieve.py) embeds the full user history and catalogue text. Rank objects by maximum cosine similarity across passages. Keep three. |
| C | Fuse the top 64 BM25 and E5 rankings with reciprocal rank fusion, using a constant of 60. A multilingual MiniLM cross-encoder reranks twelve candidates. Exact accession matches precede the reranked list. Keep three unique records. |
| D | Run the [fixed controller](../core/gallery/service.py) with the same graph tools, planner and TuGraph data as E. Give verified source IDs priority, then fill the three slots from C. |
| E | Enable working memory, independent intent checks and bounded recovery. Use the same source projection and fill rule as D. |

B–E expose the same [card fields](catalogue.py), including the accession number, title, original type, date, technique, formal exhibition IDs and short narrative excerpts. Cards are sorted by accession number before reading. D and E also supply a bounded absence flag only after a graph check finds no path within four edges. The experiment disables optional graph prose. The reader sees no rendered graph answer, planner explanation or reference path.

This design compares evidence pipelines under a shared output contract. The graph arms can use additional calls, more internal computation and a verified absence flag. It is an unequal-compute comparison. The application keeps its own writer, refusal policy and citation verifier in the separate [controller replay](../docs/benchmarks.md).

### Scoring

[The scorer](score.py) runs after prediction. It normalizes Unicode, case and whitespace, then requires the complete ordered value list on every turn. Additional or missing values fail. It independently recomputes two-edge and four-edge reachability over all 2,645 raw records. Any correctly ordered shortest path is accepted if every exhibition edge exists. A negative answer is correct only when neither length is possible.

The supplementary source check requires every needed accession number to appear in the citations and every citation to occur in the supplied cards. For a positive path it includes intermediate works. A negative path also requires the verified absence flag. This is record-level coverage. It does not test sentence-level entailment.

## Reproduce

Run from the repository root. The first three commands use only the Python standard library. They verify the sample split, recompute grades and display paired changes. They do not require a model key.

```sh
python3 -B -S experiments/sample.py
python3 -B -S experiments/score.py
python3 -B -S experiments/compare.py
```

After [local installation](../docs/deployment.md) with the model assets and TuGraph running, rebuild the rankings, repeat the graph reads and inspect the changed conditional branches.

```sh
core/.runtime/python/bin/python -B experiments/retrieve.py
core/.runtime/python/bin/python -B experiments/run.py
core/.runtime/python/bin/python -B experiments/compare.py --verify-branches
```

The first command recomputes and compares the local rankings. The second reuses those frozen rankings for the text arms, re-executes the graph controllers and checks ordered request signatures and complete predictions. The third verifies the locally recovered branches. Model inference reuses [recorded replies](test-replies.json.gz) keyed by the model, task, system prompt, input, temperature and output limit. Any missing signature stops replay. A new live draw may differ.

[Model sources and data attribution](../docs/resources.md) · [Full controller comparison](../docs/benchmarks.md) · [Runtime design](../docs/architecture.md#execution-model)
