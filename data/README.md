# data/ — the single source of truth

Edit these YAML files directly; nothing regenerates them. Run `python3 tools/validate.py` after an edit (it needs the
crawl cache to check quotes) and `python3 site/build.py` to see the result.

Derived files (rebuild with the named tool, do not edit by hand):

| File | Rebuilt by |
|---|---|
| `history/timeline.yaml` | `python3 tools/build_history.py` (CI fails if it is stale) |
| `images/rollup/*.yaml` | `python3 tools/rollup_images.py` |
| `assets-manifest.json` | `python3 tools/assets_manifest.py` |

Registries that tools add to (but never rewrite an existing entry without the flag): `sources/<brand>.yaml`
(`tools/fetch.py` through `tools/sources.py`), `source-archives.yaml`, once created (`tools/wayback.py`).
`sources/known-sha-collisions.yaml` lists sha256 values that were already registered under more than one key
when the registry was split; a new collision fails `tools/check_sot.py`. Everything else here is canonical.
See `reports/data-sot.md`.

## Missing a model?

Add it as a new file, never by editing an archived generator: `python3 tools/add_model.py c --brand BRAND --model MODEL --url URL`
writes `models/<brand>/<brand>-<model>.yaml` (Tier C, noindex) plus a source entry in `sources-auto/<brand>.yaml`.
`python3 tools/gap_report.py` lists what each brand's official listing has that we lack (`site/out/model-gaps.md`), and
`tools/add_model.py from-gaps BRAND` fills those rows. Promotion to Tier B/A: see the README. Claim quotes are copied
with `tools/promote.py` from a numbered extractor line, not typed by hand.
