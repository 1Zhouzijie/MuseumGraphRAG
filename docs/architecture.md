# How an answer acquires its evidence

[Project](../README.md) · [Agent runtime](#execution-model) · [Walkthrough](agent.html) · [Evaluation](benchmarks.md) · [Data and models](resources.md)

The system uses one museum object ID across catalogue entries, graph traversals and image features. Source text and derived observations have different authority. Retrieval produces candidates. A typed graph read or a literal field check decides what the answer can claim.

[![System architecture with labelled control and data flows](media/architecture.png)](media/architecture.svg)

## 1. Extract searchable facts

[The snapshot reader](../core/data/raw/prepare.py) validates unique IDs, accession numbers and object URLs. [Structured extraction](../core/scripts/build_graph.py) retains roles, uncertain attribution and parent links. A legacy exhibition note can supply a venue string and dates. Only exhibition entries with a museum identifier support formal exhibition counts.

[Text extraction](../core/scripts/phase3_extract.py) combines rule matches with recorded DeepSeek Flash proposals. The 2,010 descriptions and fun facts reduce to 1,403 distinct texts. Results map back to the original object, field and character span. [Publication checks](../core/scripts/phase3_publish.py) withhold 150 of 5,620 added relationships from online answers. A mention of a person in a description carries no authorship assertion.

## 2. Link names conservatively

[Entity resolution](../core/studio/fusion.py) retrieves candidates for 809 entity profiles using E5, spelling and shared neighbours. A cross-encoder compares names and contexts in both directions. Pair decisions must survive quotation checks, date and geographic constraints. To join two groups, every cross-group pair must qualify.

The 69 proposed clusters remain in a separate graph. Each member keeps its source. [Authority links](../core/studio/identity.py) provide leads for verification. A name match cannot override a museum qualifier such as *attributed to*.

## 3. Materialize graphs and indexes

| TuGraph graph | Contents | Nodes | Edges | Tables |
|---|---|---:|---:|---:|
| `cma_catalogue` | Descriptive fields, relationships and textual evidence | 6,577 | 20,882 | 28 |
| `cma_identity` | Text anchors, entity groups and candidate name links | 1,115 | 1,074 | 7 |
| `cma_visual` | Object references, image assets and visual observations | 5,075 | 12,112 | 5 |
| `cma_regions` | Regions, detection labels and visual cues | 13,104 | 19,965 | 9 |

The same object occurs in multiple graphs. Counts stay separate. [Import and readback](../core/deploy/graph.py) check endpoints, properties and multiplicity. The search library also indexes 18,943 field texts, 2,143 narrative passages, image embeddings and local features. The [network projection](../core/advanced/network.py) supports Leiden communities and personalized PageRank.

## 4. Interpret the turn

The [HTTP adapter](../core/inquiry/server.py) reads local SQLite history. [Working memory](../core/gallery/memory.py) distinguishes the original ordered list, the current focus and unresolved candidates. A reference can select one item without overwriting the list. [Intent constraints](../core/gallery/intent.py) separate search clues, conditions and requested outputs. Ambiguity can stop a turn before any fact is asserted.

## 5. Find objects and verify relations

[The retrieval library](../core/conductor/library.py) tries exact identifiers, titles and quotes, then applies lexical and dense retrieval where appropriate. Reciprocal rank fusion combines rankings. Cross-encoder scoring narrows the candidate list. A literal query preserves the source field. A semantic match supplies a candidate to validate.

[Graph tools](../core/curator/graph.py) bind validated IDs to read-only queries. A shortest exhibition search tests a direct two-edge connection first. If empty, it can examine one intervening work. A direct four-edge query and the intersection of two neighbourhoods must agree. An empty result only rules out connections within that depth and edge type.

## 6. Schedule work and review omissions

[Open the walkthrough locally](agent.html) · [Recorded events](traces.json) · [Run the scheduler](../examples/trace.py) · [Contract tests](../tests/test_kernel.py)

### Execution model

The main design problem was letting a model suggest a plan while keeping the application in control of data access. I split each turn across two interfaces.

- **The application adapter owns the data.** It binds model proposals to catalogue IDs, translates goals into tasks, prepares batched reads and keeps evidence for publication. Photo search and collection-wide analysis use separate handlers.
- **The Python kernel owns execution.** It sees only task keys, tool names, dependencies and observations. It checks that each task was authorized and that completed work stays complete. The same kernel runs in the web service, in replay and with [CSV-backed tools](../examples/trace.py).

The [composition root](../core/gallery/assemble.py) supplies concrete stores, model clients and handlers to the [turn adapter](../core/gallery/service.py). The adapter passes request-scoped callbacks to the [kernel](../core/gallery/kernel.py). A scheduling policy can change how many ready tasks run together without gaining access to raw catalogue facts.

<details>
<summary><strong>Full control flow, including clarification and repair</strong></summary>

```mermaid
flowchart TD
    A[Question + reference order] --> B[Resolve focus and route]
    B -->|Text| C[Capture explicit requirements]
    B -->|Image or specialist| X[Separate handler]
    C --> D[Direct plan or model proposal]
    D --> E{Validate typed goals}
    E -->|One review if needed| V[Reconsider flagged issues]
    V --> E
    E -->|Unresolved| Z[Clarify or stop]
    E -->|Accepted| F[Build dependency graph]
    F --> G[Select ready tasks and group reads]
    G --> H[Locate · probe · project · expand]
    H --> I{Observe result}
    I -->|Next task or new dependency| G
    I -->|Conflict| Z
    I -->|All tasks complete| J{Check explicit requirements}
    J -->|One permitted addition| F2[Append the missing task]
    F2 --> G
    J -->|Satisfied| K[Check facts and citations]
    J -->|Unresolved| Z
    K --> L[Answer with sources]
```

</details>

| Decision | Implementation | Constraint |
|---|---|---|
| What did the visitor ask for? | [Working memory](../core/gallery/memory.py) and [intent](../core/gallery/intent.py) | Keep reference order separate from focus. Preserve explicit exclusions and claims before consulting the planner. |
| What is the plan allowed to do? | [Planner](../core/curator/plan.py) and [validator](../core/conductor/autonomous.py) | Bind handles to the request. Check operations, argument counts, direction, literal values and fallbacks. |
| Which work can run now? | [Policy](../core/orchestration/policy.py) and [task graph](../core/curator/graph.py) | Pick a prefix of ready tasks. Merge compatible reads. Leave unselected conditional branches untouched. |
| How does a tool affect the plan? | [Kernel](../core/gallery/kernel.py) and [adapter](../core/gallery/service.py) | `done` and `empty` complete an action. `extend` keeps it pending behind a new dependency. `stop` ends the turn. |
| What can be published? | [Graph ledger](../core/conductor/graph.py) and [answer builder](../core/curator/answer.py) | Compare witnesses with source fields. Withhold conflicting facts. Check optional prose separately. |

The planner has [12 catalogue operations](../core/conductor/interpret.py). The kernel has four executable tools. `locate` resolves clues, `probe` reads conditions, `project` collects requested facts and `expand` checks an indirect route. This separation keeps a model proposal from choosing a query string, a Python callable or a privileged handoff.

### One turn in the scheduler

In [T007](traces.json), the visitor requests the shortest exhibition path between two objects, within four edges, and asks whether the endpoint types match. The plan contains `bridge(n1, n2)` and `same(n1, n2)`. The scheduler creates three tasks at first. It adds the fourth only after the direct check returns no rows.

[![The path goal adds a prerequisite after the direct probe has returned empty. The independent comparison stays complete.](media/agent-runtime.svg)](media/agent-runtime.svg)

| Event | Observation | Effect |
|---|---|---|
| `probe:n1,n2` | `empty` | Complete the direct check. A longer path remains possible. |
| `goal:1` | `done` | Finish the independent type comparison. The endpoint types are Painting and Ceramic. |
| `goal:0` | `extend` | Keep the path goal pending and add `path:goal:0` as a prerequisite. |
| `path:goal:0` | `done` | A four-edge query and the intersection of two neighbourhoods return the same five nodes. |
| `goal:0` | `done` | Resume the original goal, verify sources and return the path. |

The two methods use the same museum records. Agreement checks the query logic. The path may change if the museum updates its catalogue. This turn used eight graph reads and two model requests, one for planning and one for the explanation.

[![A painting, a table and a dish connected through two exhibitions](media/agent.png)](agent.html)

Run `python3 -B -S -m examples.verify` to check the five events and the actual path against the service recording. The [offline verification](../examples/verify.py) also checks both directions for 14 additional object pairs with and without an injected omission.

### Three different ways the plan can change

| Mechanism | Trigger | Observed behavior |
|---|---|---|
| **Plan review** | The proposal conflicts with the input or fails validation before execution. | In T053 a review restored one conditional operation per object. Across 86 turns, seven proposals received a second reading and three revisions were accepted. |
| **Path expansion** | A direct probe returns no shared exhibition and the request allows a longer route. | Seven goals gained a prerequisite. The controller kept all completed work. |
| **Post-execution repair** | An explicit requirement is still missing after the tasks complete. | The reviewer ran 81 times and requested no repairs in the dialogue test. In [18 controlled omissions](repair.json), it recovered the missing field and retained the first result in all 18. |

The [repair code](../core/gallery/intent.py) validates any addition against the original ordering, lookups and claims. It can append a missing operation or restore a pending literal. It cannot overwrite a completed result. The [kernel](../core/gallery/kernel.py) rejects missing dependencies, cycles, duplicate keys, changed tool identities, forged completion and a second repair. The primary loop allows up to 32 tasks, 64 observations, eight model attempts and 24 graph reads per turn. Image and specialist routes have separate controls.

### What the boundary costs

A narrow intent parser can miss a request. T018 returned a correct count with a supporting ID, then listed the ID as another conclusion. Both statements had provenance. The separate listing failed the scope check. The [strict controller comparison](benchmarks.md#controller-comparison) keeps this failure visible. The [five-way evidence study](../experiments/README.md) tests a different question with a common final reader.

## 7. Search images locally

The visual route compares CLIP and DINOv2 features with a gallery of 2,516 public images. Grounding DINO and SAM 2.1 produced 8,029 valid regions across 2,500 works. The remaining 16 images still participate in whole-image matching. The [region index](../core/frontier/regions.py) and [geometric matcher](../core/frontier/matching.py) use feature grids, RootSIFT correspondences and RANSAC. A local Qwen3-VL model can compare three anonymized candidates after shortlisting.

Object restrictions, including formal co-exhibition, constrain candidate selection. Empty filters remain empty. Uploaded pixels stay on the local visual route. The visitor can inspect candidate records, request an indexed region or search for visually related works.

## 8. Publish claims and citations

[Answer construction](../core/curator/answer.py) checks the selected facts and references. When enabled, a remote writer can propose a short explanation. [Review](../core/frontier/critic.py) uses evidence checks and local models for eligible summaries. Unsupported prose is dropped. A turn can return a grounded answer, request clarification or decline a claim.

[The public response projection](../core/inquiry/public.py) includes visitor-facing text, citations, candidate images and diagrams. The [browser client](../core/inquiry/static/gallery.js) renders source cards and accessible SVG paths. Planning traces, internal graph names and billing data stay outside the visitor interface.

## Trade-offs

The bounded tool set makes reads reproducible and limits unsupported traversal. Unrecognized combinations of requests can still lose a field. In the held-out evaluation, post-execution repair did not fire naturally. Controlled omission tests demonstrate capability, with no measured improvement in overall dialogue score. The full visual stack raises startup and storage requirements. See [evaluation limits](benchmarks.md#where-it-fails).
