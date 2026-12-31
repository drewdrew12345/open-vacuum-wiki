# data/ is the single source of truth

Edit the YAML under `data/` directly. Nothing regenerates it, except these derived files:

| File | Rebuilt by |
|---|---|
| `data/history/timeline.yaml` | `python3 tools/build_history.py` |
| `data/images/rollup/*.yaml` | `python3 tools/rollup_images.py` (needs the picture folder) |
| `data/assets-manifest.json` | `python3 tools/assets_manifest.py` (needs the picture folder) |
| `site/out/` | `python3 site/build.py` |

Tools that register sources (`tools/fetch.py`, `tools/wayback.py`) add new entries and refuse to change existing ones.
Tools with a `--write` option add a fact only when `tools/verify_quotes.py` accepts its quote.

`python3 tools/check_sot.py` fails when a script writes to `data/` without being guarded or listed in its `DECLARED`
table, or when `timeline.yaml` is stale.

Many pages were first written by one-time generator scripts. Those scripts are not in this repository, because running
them again would overwrite later corrections. A few comments still mention them.
