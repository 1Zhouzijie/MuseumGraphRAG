# Maintaining a release

[Project](../README.md) · [Local deployment](deployment.md) · [Test protocol](benchmarks.md)

## Local checks

The [offline workflow](../.github/workflows/checks.yml) uses a read-only checkout pinned to [actions/checkout v6.0.2](https://github.com/actions/checkout/releases/tag/v6.0.2). After checkout, these checks need only Git and the Python standard library. They require no service credentials, model downloads or running database.

```sh
python3 -B -S tools/lock.py
python3 -B -S manage.py check
python3 -B -S manage.py test
python3 -B -S -m examples.verify
python3 -B -S experiments/sample.py
python3 -B -S experiments/score.py
python3 -B -S tools/audit.py --scope working
```

[Scheduler verification](../examples/verify.py) compares the local CSV execution with the recorded T007 service events and path. It then exercises 14 object pairs in both directions. Each pair runs once with the complete plan and once with a missing comparison. It checks that recovery preserves the path, executes only the missing task and leaves the other events in order.

The same command checks archived regression files against their hashes and pairs the saved outcomes by dialogue ID. The experiment scripts reproduce the frozen splits and rescore predictions. A [live TuGraph replay](benchmarks.md#reproduce-the-comparison) and [image evaluation](benchmarks.md#image-retrieval) have separate prerequisites.

The application manifest [core/gallery/runtime.json](../core/gallery/runtime.json) records the digests of the runtime source and public data. It excludes generated resources. After an intentional change under `core/`, review the diff before using `python3 -B tools/lock.py --write`. Editing a data digest alone cannot restore consistency across the graph, observations, model manifest and retrieval indexes.

Use `python3 manage.py verify-assets`, `verify-db` and `smoke` once the local prerequisites are available. For behavioral changes, use the fixed [replay protocol](benchmarks.md#reproduce-the-comparison). Preserve the old reference and establish a new evaluation before accepting changed outputs.

## Optional local synchronization

[tools/sync.py](../tools/sync.py) can update another independent checkout. It never uses a remote or writes Git history. The [shared manifest](../shared.lock.json) covers `core/`, `benchmarks/`, `tools/`, `tests/`, both dependency locks, the launcher, Compose file and common Git attributes and exclusions. The README, `.github/`, `docs/`, `examples/`, `experiments/`, instance settings and private runtime data stay local to this edition.

After a sync, check the [scheduler demo](../examples/trace.py) and [five-arm comparison](../experiments/README.md) separately. The comparison pins its own snapshot, inputs, retrieval rankings, scorer and reader. Keep those fixtures intact when evaluating a new version. The [walkthrough records](traces.json) must match the archived controller before the web commentary is updated.

```sh
python3 -B -S examples/trace.py --repair
python3 -B -S experiments/score.py
```

With the full application and TuGraph installed, run `core/.runtime/python/bin/python -B examples/observations.py` to verify the 86 turn fingerprints and the walkthrough excerpts. The [controlled omissions](repair.json) are a separate archived fault-injection test.

Review and record the source revision, then compare against the path to the peer. The following commands assume `PEER` names a separate initialized copy.

```sh
python3 -B tools/sync.py --record
python3 -B tools/sync.py --check "$PEER"
```

A dry run prints changed paths and exits with status 1 when changes are pending. Verify each planned removal. If the destination has local changes or a divergent revision, merge them deliberately before proceeding. After review, apply the shared revision and verify both trees.

```sh
python3 -B tools/sync.py --apply "$PEER"
python3 -B tools/sync.py --check "$PEER"
```

The tool stages changed files privately, backs up affected files, checks digests and attempts rollback on failure. Commit and review each repository separately. Tests for conflicts, ignored state, rollback and asset filtering live in [test_packaging.py](../tests/test_packaging.py).

## Publication review

```sh
python3 -B tools/audit.py --scope working
python3 -B tools/audit.py --scope index
python3 -B tools/audit.py --scope history
```

The first command scans files visible to Git, including untracked files that are not ignored. The index check inspects staged blobs. The history check reads reachable committed blobs. An empty index or history fails the corresponding check. Rules cover common secret formats, machine paths, sensitive local stores, archive members and unexpected file types. A clean run is limited to these patterns. Review author metadata, embedded text in media and new benchmark inputs separately.

Keep full model weights, downloaded images, virtual environments, credentials, personal sessions, raw uploads and local billing records outside Git. Provide only the public resource manifest and a tested installation path.
