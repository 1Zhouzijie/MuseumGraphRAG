# Evaluation and failure analysis

[Project](../README.md) · [Raw dialogue metrics](../benchmarks/results.json) · [Secondary evaluations](supplement.json) · [Deployment](deployment.md)

## What each experiment tests

| Question | Frozen inputs | What counts as success |
|---|---|---|
| [Which evidence helps a common model answer?](../experiments/README.md) | 60 new dialogues, 80 turns, five conditions | All ordered answers match the raw catalogue. Any shortest valid path is accepted. Source coverage is reported separately. |
| [What does changing the controller buy?](#controller-comparison) | 60 archived dialogues, 86 turns, two controllers | The visitor-facing service meets the full contract for scope, provenance, ordering and refusals. |
| [Can the reviewer restore omitted work?](#controlled-omissions) | 18 injected omissions | The missing field is recovered, existing evidence is preserved and no duplicate read occurs. |
| [Does the change break older questions?](#historical-regression) | Five earlier suites | Each suite uses its own frozen rubric. |

The two 60-dialogue tests have different questions, writers and grading rules. Keep their denominators separate. Image retrieval and extraction have their own [secondary evaluations](supplement.json).

## Controller comparison

Both controllers passed **56 of 60 dialogues** and missed the same four. The agent saved three logical model requests and 2,051 tokens with the same graph reads. The benefit in this test is a small reduction in model work. Accuracy tied and live latency was outside the protocol.

A pass requires the entire conversation to satisfy the reference, including all requested fields, order, scope, evidence and required abstentions. Extra claims can fail an otherwise correct answer. The score is 93.33%. A descriptive 95% Wilson interval over 60 binary outcomes is 84.07–97.38%. The questions were curated, so the interval describes finite-sample uncertainty under an independence assumption and does not estimate visitor success in production.

| Evaluation slice | Dialogues | Fixed passed | Agent passed |
|---|---:|---:|---:|
| Development | 18 | 15 | 18 |
| Held-out dialogue test | 60 | 56 | 56 |
| ↳ Context and follow-ups | 20 | 18 | 18 |
| ↳ Evidence checks | 20 | 18 | 18 |
| ↳ Relational analysis | 20 | 20 | 20 |
| Previously unregistered objects | 12 | 11 | 11 |
| Held-out task combinations | 10 | 9 | 9 |

The last two rows are overlapping slices of the 60-dialogue set. The test contains 86 turns. A separate 12-dialogue browser demonstration passed 9 conversations. The [guided tour](tour.html) includes a failure.

## Controls and leakage precautions

- **Fixed** uses the modular controller with the previous policy. It can use model-assisted planning and explanations. Comparing it with the agent isolates scheduling and memory changes.
- **Agent** adds explicit working memory, an independent request check and bounded repair. There were seven planning reviews, three accepted plan revisions and seven path expansions. None of the naturally occurring post-execution reviews triggered repair.
- Development, test and demonstration targets were partitioned by catalogue group. Repeated normalized text and image overlap were checked across splits. The full public catalogue remains searchable. A retrieval task must be able to find its target.
- **Exposure matters.** Forty-eight test dialogues involved target objects from earlier topic explorations. Twelve used previously unregistered targets. The latter is a small sample. These are frozen regression assets once viewed, and future claims should use a newly held-out set.
- The [runner](../benchmarks/replay.py) passes question text and previous dialogue context into the service. It loads the scoring reference after predictions are complete. IDs, task categories and answer keys are excluded from the runtime request.

## Evidence and computational cost

| Metric on the same 60 dialogues | Fixed | Agent |
|---|---:|---:|
| Required facts recovered | 119 / 127 | 119 / 127 |
| Output facts matching the request | 119 / 122 | 119 / 122 |
| Claims traced to evidence | 122 / 122 | 122 / 122 |
| Required refusals | 5 / 5 | 5 / 5 |
| Clue retrieval at rank 1 and within top 5 | 13 / 14 | 13 / 14 |
| Graph reads | 213 | 213 |
| Duplicate reads in a turn | 0 | 0 |
| Unexpected writes | 0 | 0 |
| Logical model requests | 128 | 125 |
| Logical tokens | 71,655 | 69,604 |

All emitted facts could be traced to records, yet eight requested facts were missing and three were extra. The checks assess catalogue consistency. They cannot establish whether the museum record itself is historically definitive. The [execution records](traces.json) show that 22 of 38 proposed explanations passed the support check. The writer also excludes summaries already covered by the evidence text. It used 20.

### Where the savings came from

Only two dialogues account for the workload difference. Both involve a follow-up that resolves to one prior object and one field. [Working memory](../core/gallery/memory.py) can resolve these directly while retaining the initial list order.

| Dialogue | Fixed requests → agent | Fixed tokens → agent | What changed |
|---|---:|---:|---|
| T035 | 2 → 0 | 1,367 → 0 | The date of the second work and the material of the first both resolve locally. |
| T047 | 3 → 2 | 1,607 → 923 | The final request returns to the category of the first work. |

The workload improvement is concentrated. It does not establish that routing will save tokens on an arbitrary workload. See the [paired outcomes](../benchmarks/test/outcomes.json) and [recorded memory case](agent.html#memory).

### Controlled omissions

The [fault log](repair.json) preserves an illustrative omitted category and a separate set of 18 single-field omissions. In all 18 variants the reviewer reused the completed task, added one missing task and preserved the evidence without duplicate graph reads. None of the 81 natural post-execution reviews called for an amendment. These checks demonstrate how repair behaves under an injected fault. They cannot estimate how often it will rescue a visitor conversation.

The [walkthrough](agent.html#repair) distinguishes this mechanism from the three accepted plan revisions before execution and the seven path expansions during execution.

## Where it fails

| Case | What happened | Design implication |
|---|---|---|
| T001 | A multi-object request lost scope before an ordinal follow-up. | Check bindings separately for each item. |
| T018 | The count was right, but an extra exhibition ID became a separate conclusion. | Separate supporting evidence from requested output. |
| T043 | A Chinese paraphrase missed the intended record, leaving the next turn unbound. | Evaluate cross-language retrieval independently of planning. |
| T050 | A literal comparison and the requested original wording did not both survive planning. | Track compound demands through execution. |

[Question texts](../benchmarks/test/questions.json) · [Reference facts](../benchmarks/test/reference.json) · [Per-dialogue outcomes](../benchmarks/test/outcomes.json) · [Grading code](../benchmarks/scoring.py)

## Historical regression

| Suite | Dialogues | Turns | Fixed | Agent | Previously passing cases lost |
|---|---:|---:|---:|---:|---:|
| [Legacy 1](../benchmarks/legacy-1/outcomes.json) | 84 | 118 | 79 | 81 | 0 |
| [Legacy 2](../benchmarks/legacy-2/outcomes.json) | 90 | 125 | 71 | 71 | 0 |
| [Legacy 3](../benchmarks/legacy-3/outcomes.json) | 63 | 87 | 58 | 58 | 0 |
| [Legacy 4](../benchmarks/legacy-4/outcomes.json) | 60 | 84 | 60 | 60 | 0 |
| [Legacy 5](../benchmarks/legacy-5/outcomes.json) | 60 | 84 | 58 | 59 | 0 |

I paired outcomes by suite and dialogue ID. Across 357 archived cases, the agent retained all 326 passes from the fixed controller and recovered three cases involving two conditional requests and one over-answer. Each suite has its own rubric, so I report retention instead of a pooled accuracy. A different serving configuration previously achieved 83/84 on the first suite. The current agent trails that result.

[The offline check](../examples/verify.py) validates checksums, pairs the archived cases and compares their counts with the [deployment record](validation.json). To test changes to the service itself, [rerun both controllers against TuGraph](#reproduce-the-comparison).

## Extraction and identity resolution

The [supplement](supplement.json) preserves the confusion counts behind the secondary evaluations. In 48 catalogue descriptions, two blinded AI annotations agreed on 45 complete records before adjudication. This is a model-derived reference with correlated errors. Expert labels would give a stronger ground truth.

| Extraction method | Precision | Recall | Micro F1 |
|---|---:|---:|---:|
| Rules | 95.06% | 75.49% | 84.15% |
| Model | 67.20% | 82.35% | 74.01% |
| Hybrid | 87.50% | 89.22% | 88.35% |

The paired document bootstrap interval for the hybrid-minus-rule F1 difference spans zero. On 60 separate context pairs, the resolver agreed with an independent text-only Qwen reference on 56 cases, with 32 true positives, 24 true negatives and four missed merges. Conservative clustering limits false joins on this sample.

## Image retrieval

| Test condition | Top 1 | Top 5 |
|---|---:|---:|
| Gallery image, same source | 12 / 12 | 12 / 12 |
| Fixed crop of the same 12 images | 12 / 12 | 12 / 12 |
| Different photograph of the object | 85 / 128 | 93 / 128 |
| Cropped alternate photograph | 82 / 128 | 92 / 128 |

The first pair checks whether image handling survived a change in the controller. The second pair measures a harder retrieval problem using an earlier independent protocol. On alternate crops, 82 top hits versus 79 for the reference system include five wins and two losses. The paired interval includes zero. A match is a lead for inspection, with no claim of authentication.

## Reproduce the comparison

Follow [deployment](deployment.md) first. Use a standard Python interpreter with assertions enabled.

```sh
python3 manage.py verify-db
python3 manage.py smoke
python3 manage.py replay --compare
python3 manage.py replay --compare --history
```

To check the [four recorded walkthroughs](traces.json) and their aggregate event counts, run `core/.runtime/python/bin/python -B examples/observations.py` after deployment. For the separate five-way study, `python3 -B -S experiments/score.py` verifies saved answers with the standard library. Its [reproduction guide](../experiments/README.md#reproduce) also covers re-embedding and actual graph reads.

The history command covers 435 dialogues and 609 turns per controller. It re-executes retrieval and graph reads against local TuGraph and reuses model outputs keyed by the exact model, task, prompt, input, temperature and response limit. Local reviewer outputs are also replayed. A missing request fails the comparison. The first legacy suite verifies turn fingerprints against archived grades. The other six suites are rescored. Logical model work counts reused requests, with no paid call during replay.

`smoke` exercises the real local image pipeline using one public image. The historical extraction and image experiments are reported separately in the [supplement](supplement.json). The dialogue replay does not regenerate their predictions. [Local installation checks](validation.json) document a fresh installation from the locked files.
