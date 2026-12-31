# Open Vacuum Wiki

An open, sourced database of vacuum cleaners: specs, part numbers, which parts fit, care steps, recalls and company history. Every fact carries a source and the exact words it came from.

About 3,300 models have a full page. Another 19,000 or so are listed by model number only.

## What a fact looks like

```yaml
weight_lb:
  v: '21'
  unit: lb
  src: miele-fs-10639470-20261206   # registered in data/sources/
  loc: line 45
  quote: 'Weight in lbs (kg)   21 (9.1)'
  conf: high
```

A value the source doesn't print is left out. Values that look doubtful stay in with `conf: low` and a note saying why.

| Tier | Meaning |
|---|---|
| A (or no tier) | Facts quoted from the maker's manual, data sheet or product page |
| B | Extracted automatically from the maker's own pages |
| C | Model number only |

## How far to trust it

- **AI agents compiled most of this.** Scripts check that each quote is in its source. Nobody has read every value.
- Some older quotes still fail the checker, and some pages have gaps.
- Always check your model plate and the maker's manual before you buy a part or do a repair.
- "Fits" means the maker says so. Nobody has tested the parts.

## What's here

| Folder | Contents |
|---|---|
| `data/` | The database, as YAML. Edit this directly |
| `site/` | Builds a static website from `data/` |
| `tools/` | Checks, crawlers and extraction tools |
| `schema/` | The format of the YAML files |

The makers' manuals and saved web pages aren't included, because they belong to the makers. Each source entry has the original link and a SHA-256 of the copy that was read. The picture files aren't included either, so a site you build will be missing them.

## Build the site

You need Python 3.12.

```bash
pip install pyyaml beautifulsoup4 jsonschema
WIKI_PUBLIC=1 python3 site/build.py --validate-schema
python3 -m http.server 8000 --directory site/out
```

The build also writes `site/out/data.json` and a gzipped SQLite file with the whole database.

Checking quotes against their sources (`tools/verify_quotes.py`) needs your own copies of those sources, in the folder named by `EVIDENCE_DIR`. The other checks run without them.

## Status

This is a finished snapshot, not an actively maintained project. Corrections are welcome, but replies may be slow. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

- **Code:** [MIT](LICENSE)
- **Data and text:** [CC BY 4.0](LICENSE-DATA). Credit "Open Vacuum Wiki" with a link to this repository.
- **Not covered:** short quotes from makers' documents, which belong to their owners, and pictures, which carry their own licence in `data/images/`.

This project is independent. No manufacturer sponsors or endorses it. Brand and model names belong to their owners and are used only to identify products.
