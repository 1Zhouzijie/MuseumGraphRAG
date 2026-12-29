# Local deployment

[Project](../README.md) · [Data and models](resources.md) · [Evaluation](benchmarks.md) · [Maintenance](maintenance.md)

Run every command from the repository root. One checkout owns its model cache, Python environments, graph volume and local conversation store. There is no dependency on another checkout.

## Platform

The full reference build was exercised on Apple Silicon macOS. It uses arm64 CPython 3.9 for the main application, arm64 CPython 3.12 for the vision worker, and the macOS arm64 build of llama.cpp. Both interpreters must support `venv` and `pip`. Use current Docker Desktop with Compose v2 and linux/amd64 emulation, plus `curl`, `tar` and Git. Allow at least 12 GB of free space for installation and extra space for Docker. The wheel hashes target this platform. Linux, Windows and Intel Macs need separate binaries and dependency locks.

## Start a fresh installation

1. Run the lightweight checks and install the two isolated environments. Replace the interpreter names with executable paths if necessary.

```sh
python3 -B -S manage.py check
python3 -B -S manage.py test
python3 tools/install.py --main-python python3.9 --vision-python python3.12
```

2. Restore the indexes, public weights and museum photos. The installer checks a pinned release of llama.cpp, 31 model/runtime files, five vector archives and 2,516 image digests. Network access is required for missing resources. No text provider key is needed. The checkout already contains the graph tables. `rebuild` independently regenerates and checks them in a temporary directory.

```sh
python3 manage.py assets
python3 manage.py verify-assets
python3 manage.py rebuild
```

3. Start the dedicated database and load the four graphs. On the first run, supply the initial TuGraph admin password for the 4.5.0 image at the hidden prompt. Use the credentials provided with the image or by the administrator. The installer checks the container, loopback mapping, label inventory and empty default graph before rotating the initial credential.

```sh
python3 manage.py up
python3 manage.py init
python3 manage.py verify-db
python3 manage.py smoke
python3 manage.py serve
```

4. Open [the visitor interface](http://127.0.0.1:8091/). Ask questions in Chinese. Use museum accession numbers or literal English quotations as search anchors. The [guided tour](tour.html) pairs the original interface with English annotations. Stop the web process with Ctrl+C. Use `python3 manage.py stop` to stop the database and retain its volume.

On later starts, run `python3 manage.py up --offline` followed by `python3 manage.py serve`. The image must already exist locally. Use `python3 manage.py serve --port 8099` for a temporary HTTP override. [instance.json](../instance.json) sets the persistent application port (8091), database REST port (17081) and Compose project (`museum-graph`). Select a different project and unused port pair before initializing a second deployment.

## Offline installation

An installed checkout can export a verified selection of public assets into an empty external folder. The tool copies only the 31 pinned model and runtime files and 2,516 approved JPEGs. Review the applicable upstream terms before moving model files to another machine.

```sh
python3 tools/resources.py --export ../museum-assets
```

A fresh checkout can consume that directory on the same supported platform. Prepare a wheelhouse with `main/` and `vision/` subfolders using the corresponding hashed requirements. Docker must already contain `tugraph/tugraph-runtime-centos7:4.5.0` for linux/amd64.

```sh
python3.9 -m pip download --only-binary=:all: --require-hashes -r requirements.txt -d ../wheels/main
python3.12 -m pip download --only-binary=:all: --require-hashes -r requirements-vision.txt -d ../wheels/vision
```

Run the following on the offline machine. The two download commands above are only needed on the connected preparation machine.

```sh
python3 tools/install.py --main-python python3.9 --vision-python python3.12 --wheels ../wheels
python3 tools/resources.py --restore ../museum-assets
python3 manage.py assets --offline
python3 manage.py up --offline
python3 manage.py init
python3 manage.py verify-db
python3 manage.py smoke
python3 manage.py serve
```

## Optional text model

The default server disables remote text calls, including when a key is present. For model-assisted semantic planning and explanations, inject `DEEPSEEK_API_KEY` into the process with a secret manager, then run `python3 manage.py serve --deepseek`. Only use this mode with public questions and shareable text. It can send the question and relevant catalogue context to DeepSeek. Image bytes stay local. Model usage can incur charges. The built-in estimate is per local ledger, and separate deployments do not share an account budget.

The [replay command](benchmarks.md#reproduce-the-comparison) needs a live local graph but no remote model. It checks recorded responses against their request signatures. Results from unassisted local queries can differ.

## Storage and recovery

| Resource | Location and handling |
|---|---|
| Credentials | The owner-only directory `~/Library/Application Support/MuseumGraphRAG` holds an instance-specific `.admin` file. Set `MUSEUM_CONFIG_DIR` outside the checkout to relocate it before the first run. |
| Provisioning | `MUSEUM_INITIAL_PASSWORD` is for a new empty volume. An existing managed instance can use `TUGRAPH_PASSWORD`. Protect these values with the same care as an API key. |
| Chat history | Runtime SQLite databases under `core/.runtime/` stay local. Conversations include text and candidate information. The service discards submitted image data after processing. |
| Models and indexes | `core/.runtime/` is generated and ignored. Retain the pinned source files in `core/data/`. Virtual environments are machine-specific. Reinstall them after moving the checkout. |
| Graph database | The named Compose volume `museum-graph_catalogue` contains the database. Keep the matching credential. Stop the service before moving data. |

If a digest differs, check the pinned files and use a known-good asset export. A changed museum file may need a new snapshot and rebuilt indexes. A rejected graph inventory indicates an incompatible deployment. Preserve that volume and choose a new project name and ports. This local reference server binds only to loopback and has no multi-user authentication layer.
