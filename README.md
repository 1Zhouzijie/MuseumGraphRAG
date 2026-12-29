# MuseumGraphRAG

**An end-to-end AI application with a custom agent runtime, a knowledge graph and multimodal retrieval.**

I designed the Python runtime so a tool result can change one branch of a plan without restarting the rest. The application serves 2,645 Chinese art records from the Cleveland Museum of Art. Visitors can ask follow-up questions in Chinese, trace connections and search by photo.

[Run the scheduler](#run-the-scheduler) · [Read the kernel](core/gallery/kernel.py) · [Architecture](docs/architecture.md) · [Compare five systems](experiments/README.md) · [1:47 demo](docs/media/walkthrough.mp4) · [Deploy](docs/deployment.md)

[![System architecture. Questions pass through the agent, which calls text and graph tools. Photos take a separate local route. The interface presents evidence and matches.](docs/media/system-overview.svg)](docs/media/system-overview.svg)

## How the agent makes decisions

**Who controls execution?** Rules handle direct lookups. For complex requests, DeepSeek Flash can [propose a plan](core/curator/plan.py) using 12 catalogue operations. I built a [validator](core/conductor/autonomous.py) to check the objects, arguments and conditions. Only four registered tools can run in the scheduler. The application owns the [read-only query templates](core/conductor/graph.py).

**How does a plan adapt?** I represent the plan as a directed acyclic graph. The [scheduler](core/gallery/kernel.py) [batches compatible reads](core/curator/graph.py) as dependencies clear. In [turn T007](docs/architecture.md#one-turn-in-the-scheduler), a visitor requested an exhibition path and a type comparison. When the works shared no exhibition, the agent kept the comparison and expanded only the path search. A four-hop traversal and a search from both endpoints confirmed the same route.

[![Five recorded observations. A direct check finds no link. A separate comparison finishes. The path goal adds a dependency, verifies a four-edge path and resumes without repeating the comparison.](docs/media/agent-runtime.svg)](docs/media/agent-runtime.svg)

**When should it stop?** I capture explicit requirements before planning. After execution, an [independent review](core/gallery/intent.py) can add missing work once. The kernel rejects unknown tools, cycles and a second repair. The [answer builder](core/curator/answer.py) checks citations and drops [unsupported summaries](core/frontier/critic.py).

## Run the scheduler

I separated scheduling from [database and model access](core/gallery/service.py). This [demo](examples/trace.py) runs the application’s own kernel with a prepared plan and CSV tools. It needs only Python 3.9+.

```sh
python3 -B -S examples/trace.py
python3 -B -S examples/trace.py --repair
```

The second run deliberately omits the comparison. The reviewer adds one task and reuses three. Open the [interactive walkthrough](docs/agent.html) locally to inspect six cases, including a failed answer.

## How retrieval becomes evidence

**Catalogue and text.** I linked [extracted mentions](core/scripts/phase3_extract.py) to source passages and kept [candidate identities](core/studio/fusion.py) separate. A mention alone cannot establish authorship. [Search](core/conductor/library.py) matches IDs exactly. For descriptions, it combines keyword and semantic rankings before a cross-encoder reranks the shortlist. Read-only Cypher queries verify facts and paths across 6,577 nodes and 20,882 relationships in TuGraph.

**Photos.** I kept image processing local. The [visual matcher](core/frontier/matching.py) searches 2,516 images and 8,029 regions, then tests whether matching details align geometrically. Results link to the same catalogue IDs. [Image evaluation](docs/benchmarks.md#image-retrieval)

## What changed in testing?

The [five-system comparison](experiments/README.md) used the same final model on 80 turns. A dialogue passed only if every turn matched. The set favors exact lookup, with catalogue IDs in 44 of 60 dialogues.

| System | Dialogues passed | Model requests | Graph reads |
|---|---:|---:|---:|
| Model alone | 2 / 60 | 80 | 0 |
| Dense RAG | 2 / 60 | 80 | 0 |
| Hybrid RAG | 49 / 60 | 80 | 0 |
| GraphRAG with fixed control | 59 / 60 | 170 | 176 |
| **GraphRAG with the agent** | **59 / 60** | **160** | **197** |

**Both graph pipelines** solved ten more dialogues than hybrid RAG, including all six four-hop paths. They supplied [identical inputs to the final model](experiments/README.md#why-the-controllers-tie). The agent’s [working memory](core/gallery/memory.py) tracked result order separately from the current focus, saving **10 model requests** on follow-ups. Evaluating six conditions cost **21 extra graph reads**.

**A separate application test** checked scope, ordering and citations across 86 turns. [Both controllers passed 56/60 dialogues](docs/benchmarks.md#controller-comparison). A correct count with an extra ID failed. No turn triggered repair, so I tested it separately by [omitting one field in 18 runs](docs/benchmarks.md#controlled-omissions). All 18 recovered the field without duplicating a read.

## Engineering checks

[Offline checks](.github/workflows/checks.yml) run 27 [automated tests](tests/), compare [scheduler decisions](examples/verify.py) against a recorded service trace and rescore saved predictions. Across [five regression suites](docs/benchmarks.md#historical-regression), the agent retained all 326 cases the fixed controller passed and recovered three more.

```sh
python3 -B -S manage.py test
python3 -B -S -m examples.verify
python3 -B -S experiments/score.py
```

<details>
<summary><strong>Visitor interface and full local setup</strong></summary>

[![English guide to the Chinese visitor interface, with source records and interactive graph paths.](docs/media/tour.png)](docs/tour.html)

Open the [English tour](docs/tour.html) locally for twelve screens. The [tested setup](docs/validation.json) uses Apple Silicon macOS, Python 3.9 and 3.12, Docker Compose v2 and linux/amd64 emulation. The first installation downloads several GB of models and images. Read the [deployment guide](docs/deployment.md) before starting.

```sh
python3 tools/install.py --main-python python3.9 --vision-python python3.12
python3 manage.py assets
python3 manage.py up
python3 manage.py init
python3 manage.py smoke
python3 manage.py serve
```

On a fresh volume, `init` prompts privately for the initial database password and rotates it. Open the [local application](http://127.0.0.1:8091/). Remote text generation is [opt-in](docs/deployment.md#optional-text-model).

</details>

[Data and model versions](docs/resources.md) · [Replay the application](docs/benchmarks.md#reproduce-the-comparison) · [Maintenance](docs/maintenance.md)

Independent project using public records. No affiliation with the Cleveland Museum of Art.
