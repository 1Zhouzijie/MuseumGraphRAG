# MuseumGraphRAG

**I designed and implemented a custom AI agent execution engine that dynamically schedules tasks, invokes tools, and adapts execution plans based on intermediate results.**

Built on this engine, MuseumGraphRAG integrates knowledge graphs, hybrid retrieval, and multimodal search to support complex question answering and relationship analysis across museum collections.

[Run the scheduler](#run-the-scheduler) · [Read the code](core/gallery/kernel.py) · [System design](docs/architecture.md) · [Experiments](experiments/README.md) · [Watch the demo](docs/media/walkthrough.mp4) · [Deploy locally](docs/deployment.md)

[![The agent checks a proposed plan, calls graph and text tools, and uses the evidence to answer. Photo searches run locally.](docs/media/system-overview.svg)](docs/media/system-overview.svg)

## How the agent changes a plan

I tested the engine on 2,645 Chinese art records from the Cleveland Museum of Art. [One test question](docs/architecture.md#one-turn-in-the-scheduler) gave the agent two catalogue numbers. It asked whether the works belonged to the same category and how their exhibition histories connected within four hops.

[![The agent finishes the type comparison, then looks for a work that shared an exhibition with each object. A low table connects the painting to the dish through two shows.](docs/media/agent-runtime.svg)](docs/media/agent-runtime.svg)

The catalogue identified a painting and a ceramic dish. That settled the comparison. The works had no exhibition in common, so the agent **expanded only the exhibition search**. It found a low table that appeared with the painting in one show and with the dish in another. Each of the four links above counts as one hop.

## How I built the engine

**Planning.** Rules handle direct lookups. For complex requests, DeepSeek Flash can [propose a plan](core/curator/plan.py) using 12 catalogue operations. I built a [validator](core/conductor/autonomous.py) to check each object, argument and condition before a tool runs.

**Scheduling.** I represent tasks and their dependencies as a directed acyclic graph. The [scheduler](core/gallery/kernel.py) calls registered tools and [batches compatible reads](core/curator/graph.py). It can add a prerequisite to one branch while preserving completed work.

**Recovery.** I record the visitor’s requirements before planning. After execution, an [independent check](core/gallery/intent.py) can add missing work once. If evidence is still missing, the agent can ask for clarification or decline to answer.

## Run the scheduler

I separated scheduling from [database and model access](core/gallery/service.py). You can run the web application's scheduler with a [prepared plan and CSV files](examples/trace.py) using only Python 3.9 or later.

```sh
python3 -B -S examples/trace.py
python3 -B -S examples/trace.py --repair
```

The first command reproduces the search above. The second deliberately omits the comparison from the plan. The engine adds that one task and reuses three completed results. Open the [interactive walkthrough](docs/agent.html) locally to explore six cases, including a failed answer.

## How the system verifies answers

**Text and graph search.** The [retrieval layer](core/conductor/library.py) matches catalogue IDs exactly. For descriptions, it combines keyword and semantic rankings, then reranks candidates with a cross-encoder. [Read-only Cypher queries](core/conductor/graph.py) verify facts and paths in TuGraph across 6,577 nodes and 20,882 relationships.

**Photo search.** Uploaded photos stay local. The [image matcher](core/frontier/matching.py) searches 2,516 images and 8,029 regions. It checks whether local features line up geometrically and links matches to catalogue records. [Image retrieval results](docs/benchmarks.md#image-retrieval)

**Evidence.** I kept [possible identity matches](core/studio/fusion.py) separate from catalogue facts. The system can [extract a person’s name](core/scripts/phase3_extract.py) from a description without crediting that person as the artist. The [answer builder](core/curator/answer.py) checks citations and discards [unsupported summaries](core/frontier/critic.py).

## What the experiments show

I compared [five systems](experiments/README.md) using the same model to write the final answers. The test covered 80 turns across 60 dialogues. A dialogue passed only if every turn was correct. Exact catalogue IDs appeared in 44 dialogues.

| System | Dialogues passed | Model requests | Graph reads |
|---|---:|---:|---:|
| Model alone | 2 / 60 | 80 | 0 |
| Dense RAG | 2 / 60 | 80 | 0 |
| Hybrid RAG | 49 / 60 | 80 | 0 |
| GraphRAG with a fixed controller | 59 / 60 | 170 | 176 |
| **GraphRAG with the agent** | **59 / 60** | **160** | **197** |

**Graph retrieval.** Both graph systems solved ten more dialogues than hybrid RAG, including all six four-hop searches. They [sent identical inputs to the final model](experiments/README.md#why-the-controllers-tie), which explains the tie.

**Agent scheduling.** [Working memory](core/gallery/memory.py) preserves the order of earlier results even when the visitor changes focus. Resolving follow-ups locally saved **10 model requests**. Checking conditions in six questions required **21 extra graph reads**.

**Full application.** In a [separate test of 86 turns](docs/benchmarks.md#controller-comparison), both controllers passed 56 of 60 dialogues. A correct count with an unrequested ID failed the scope check. No turn triggered a repair. When I [deliberately omitted a field in 18 runs](docs/benchmarks.md#controlled-omissions), the engine restored it every time without repeating a read.

## Reproduce the checks

The [automated workflow](.github/workflows/checks.yml) runs 27 tests, [compares scheduler decisions](examples/verify.py) with a recorded conversation and rescores saved predictions. Across [five regression suites](docs/benchmarks.md#historical-regression), the agent retained all 326 cases the fixed controller passed and solved three more.

```sh
python3 -B -S manage.py test
python3 -B -S -m examples.verify
python3 -B -S experiments/score.py
```

<details>
<summary><strong>Explore the interface and run the full application</strong></summary>

[![An English guide to the Chinese interface, including source records and interactive graph paths.](docs/media/tour.png)](docs/tour.html)

Open the [English tour](docs/tour.html) locally to explore twelve screens. I [tested the full application](docs/validation.json) on Apple Silicon macOS with Python 3.9 and 3.12, Docker Compose v2 and linux/amd64 emulation. The first installation downloads several gigabytes of models and images. Read the [deployment guide](docs/deployment.md) before starting.

```sh
python3 tools/install.py --main-python python3.9 --vision-python python3.12
python3 manage.py assets
python3 manage.py up
python3 manage.py init
python3 manage.py smoke
python3 manage.py serve
```

On a fresh volume, `init` prompts for the initial database password without displaying it, then rotates it. Open the [local application](http://127.0.0.1:8091/). [Remote text generation](docs/deployment.md#optional-text-model) is optional.

</details>

[Data and models](docs/resources.md) · [Replay the application tests](docs/benchmarks.md#reproduce-the-comparison) · [Maintenance](docs/maintenance.md)

This independent project uses public collection records and has no affiliation with the Cleveland Museum of Art.
