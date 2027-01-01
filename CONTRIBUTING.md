# Contributing

Corrections and missing models are welcome.

1. Edit the YAML in `data/` directly.
2. Give every fact a source from the maker (manual, data sheet, product page or support page) and quote the exact line that proves it. Parts-store and reseller listings don't count as proof.
3. If the source doesn't print a value, leave it out.
4. Run the offline checks:

```bash
python3 tools/check_sot.py
python3 tools/plausibility.py
python3 site/build.py --validate-schema
```

`site/build.py` empties its output folder. It refuses a `--out` folder that has other files in it.

The tools that download pages follow `robots.txt` and stop when a site refuses them. Please don't work around a refusal. If you run them from your own copy, put your own name and link in `UA` in `tools/crawl.py`.

Don't add manuals, saved web pages or makers' photos to the repository. Pictures need a public-domain, CC0, CC BY or CC BY-SA licence.

Contributions are accepted under the same licences as the project: MIT for code, CC BY 4.0 for data and text.

To ask for something to be taken down, open an issue. Issues are public, so leave out private contact details.
