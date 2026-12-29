# Data provenance and dependencies

[Project](../README.md) · [Architecture](architecture.md) · [Deployment](deployment.md)

## Collection snapshot

The [Cleveland Museum of Art Open Access API](https://openaccess-api.clevelandart.org/) supplied the Chinese Art catalogue on **11 December 2026** (UTC+8). Three requests with `department=Chinese Art`, `limit=1000` and offsets 0, 1000 and 2000 returned 1,000, 1,000 and 645 rows. Museum records can change over time.

- [Raw JSON Lines](../core/data/raw/chinese_art.jsonl.gz) contains the museum response fields, sorted by object ID. SHA-256 is `6ce1e7e9d9babf41387b88b6f0724c56bfb1b323a62911e0cd790ffc3896ae18`.
- [Quality counts](../core/graph/quality.json) distinguish 1,608 objects, 221 covers, 435 components and 381 parts. Accession, ID and museum URL are unique across the snapshot.
- [Photo inventory](../core/data/images/photos.json) lists 2,516 CC0 images with source URLs and digests. The visitor homepage uses a detail from [Spring Landscape, 1966.367](https://clevelandart.org/art/1966.367). Screenshots and recordings show the application working with these museum records.
- The [agent walkthrough](agent.html) uses three CC0 photographs from the same inventory. The works are [Children at Play](https://clevelandart.org/art/1915.110), [Low Table (kang zhuo) with Dragons in Clouds](https://clevelandart.org/art/1964.228) and [Dish with Zhang Guolao](https://clevelandart.org/art/1989.306). The middle caption is abbreviated. The [trace screenshot](media/agent.png) captures that walkthrough. The [system overview](media/system-overview.svg) and [scheduler diagram](media/agent-runtime.svg) are editable SVGs. The scheduler diagram groups the five events in [T007](traces.json) by the two questions the visitor asked. The exhibition IDs and catalogue numbers come from the recorded path.
- The museum publishes its [open access policy](https://www.clevelandart.org/open-access) and [collection data](https://github.com/ClevelandMuseumArt/openaccess). Consult the original object record for each work. This project’s annotations, model output and identification suggestions are independent interpretations.

To check the fixed data or make a separate download for comparison, run the following from the root. The optional second command contacts the museum. Its destination must be a new file outside the locked data directory.

```sh
python3 core/data/raw/prepare.py check
python3 core/data/raw/prepare.py fetch --path ../museum-new.jsonl.gz
```

Changing the catalogue requires a coordinated rebuild of graph tables, indexes and evaluation fixtures. Pointing a running service at a different snapshot can break source offsets.

## Reproducible transformations

| Input | Derived resource | Reproduction boundary |
|---|---|---|
| Raw catalogue and controlled terms | [Entity tables](../core/data/curation/records/), aliases, history and technique mappings | Deterministic parsing and normalization |
| [110 recorded batches](../core/data/knowledge/batches/) and rule matches | [Evidence records](../core/data/knowledge/records/), publication decisions and [main graph](../core/data/knowledge/tugraph/) | Reuse recorded model proposals, verify literal spans |
| [Entity profiles and decisions](../core/data/identity/resolution/) | [Reversible identity links](../core/data/identity/projection/) | Replay grouping constraints and authority checks |
| Visual observations and region records | [Image graph](../core/data/vision/projection/) and [region graph](../core/data/regions/projection/) | Regenerate projection tables from fixed observations |
| Frozen catalogue and photos | [Vector indexes](../core/data/vectors/), [passages](../core/data/passages/) and [region features](../core/data/regions/index/) | Validate the recorded artifacts. Full neural re-embedding and mask extraction are separate build operations. |

`python3 manage.py rebuild` runs the [offline checker](../core/deploy/offline.py) in a temporary directory. It does not retrain models or contact an external service. The source and runtime policy fingerprints for the visual pipeline are retained separately where module paths changed.

## Models and software

Model versions and digests live in the linked code and [asset manifest](../core/deploy/assets.json). The checkout excludes model weights, executables and the bulk photo cache. The three images above are included for the offline walkthrough. Follow each provider’s terms for downloads and redistribution.

| Role | Upstream project | Selection and version |
|---|---|---|
| Graph database | [TuGraph](https://github.com/TuGraph-family/tugraph-db) | [4.5.0 container](../compose.yaml) |
| Dense retrieval | [multilingual-e5-small](https://huggingface.co/Xenova/multilingual-e5-small) | [Quantized ONNX](../core/scripts/phase2_setup.py) |
| Reranking, entailment, coarse vision | [mMARCO MiniLM](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1), [multilingual NLI](https://huggingface.co/MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli), [CLIP](https://huggingface.co/Xenova/clip-vit-base-patch32) | [Revisions](../core/advanced/models.json) |
| Visual descriptors | [DINOv2 Small](https://huggingface.co/Xenova/dinov2-small), [DINOv2 Base with registers](https://huggingface.co/facebook/dinov2-with-registers-base) | [Small model](../core/studio/dino.py) and [high-resolution encoder](../core/data/regions/index/encoder.json) |
| Detection and segmentation | [Grounding DINO Tiny](https://huggingface.co/IDEA-Research/grounding-dino-tiny), [SAM 2.1 Hiera Tiny](https://huggingface.co/facebook/sam2.1-hiera-tiny) | [Checkpoint manifest](../core/data/regions/models.json) |
| Local visual reasoning and review | [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF), [llama.cpp](https://github.com/ggml-org/llama.cpp) | [Q4_K_M weights and projection](../core/studio/weights.py), [arm64 runtime](../core/studio/runtime.py) |
| Optional text provider | [DeepSeek API](https://api-docs.deepseek.com/) | [Flash adapter](../core/backend/model.py) and [local budget limits](../core/curator/cloud.py) |

The [main runtime](../requirements.txt) uses NumPy, ONNX Runtime, OpenCV, OpenCC, Pillow, igraph and leidenalg. The [vision worker](../requirements-vision.txt) uses PyTorch, torchvision, transformers and safetensors. [Playwright](https://playwright.dev/) and [FFmpeg](https://ffmpeg.org/) were used for demonstration capture and video preparation. They are unnecessary for serving the application.

The implementation and third-party data have separate ownership. No blanket software license is granted here for external models, data or libraries.
