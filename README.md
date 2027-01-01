# Open Vacuum Wiki

An open, sourced database of vacuum cleaners: specs, part numbers, which parts fit, care steps, recalls and company history. Every fact names its source and carries a quote from it.

About 3,300 models have their own page. Most are partial: 53 are full, about 2,350 are partial and about 900 have only a few facts. Another 19,000 or so are listed by model number only.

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
| A (or no tier) | Facts quoted from the maker's manual, data sheet or product page. A few come from old store-brand manuals or Wikipedia |
| B | Extracted automatically from the maker's own pages |
| C | Model number only, often from a retailer or manual library |

## How far to trust it

- **AI agents compiled most of this.** Scripts check that each quote is in its source. Nobody has read every value.
- A quote doesn't always spell out the fact. This is most common for the machine type, where the quote may only show the model number.
- Some older quotes still fail the checker, and some pages have gaps.
- Some makers' sites refused the crawler. Their pages were read in a browser or from the Internet Archive instead. Notes in `data/sources/` usually say how a page was read.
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
- **Not covered:** quotes, which belong to whoever wrote the source (makers, retailers, manual libraries, Wikipedia's authors and others), and pictures, which carry their own licence in `data/images/`.

This project is independent. No manufacturer sponsors or endorses it. Brand and model names belong to their owners and are used only to identify products.
