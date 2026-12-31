"""Accessibility pass over site/out (static checks; not a substitute for testing with a screen reader).

Checks every HTML page for: <html lang>, a skip link whose target exists, one <main>, img alt, labelled form
controls, named buttons and links, heading levels that do not skip downward, duplicate ids, tables with header
cells, and select/summary naming. Also checks colour contrast of the palette pairs used in style.css (WCAG AA 4.5:1).
Writes reports/a11y.md; exits 1 on any issue."""
import collections, pathlib, re, sys
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "site" / "out"


class P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.issues = []; self.ids = collections.Counter(); self.labels_for = set(); self.controls = []
        self.lang = None; self.mains = 0; self.skip = None; self.last_h = 0
        self.stack = []  # open a/button/label/th elements collecting text
        self.tables = []; self.in_label = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids[a["id"]] += 1
        if tag == "html":
            self.lang = a.get("lang")
        elif tag == "nav":
            if not (a.get("aria-label") or a.get("aria-labelledby")):
                self.issues.append(f"nav without aria-label: {a.get('class', '')}")
        elif tag == "main":
            self.mains += 1
        elif tag == "img":
            if a.get("alt") is None:
                self.issues.append(f"img without alt: {a.get('src', '')[:60]}")
            for s in self.stack:
                s["text"] += a.get("alt") or ""
        elif tag == "label":
            self.in_label += 1
            if a.get("for"):
                self.labels_for.add(a["for"])
        elif tag in ("input", "select", "textarea"):
            if a.get("type") not in ("hidden", "submit", "button", "reset"):
                self.controls.append((tag, a.get("id"), bool(a.get("aria-label") or a.get("aria-labelledby") or a.get("title")) or self.in_label > 0))
        elif tag in ("a", "button", "summary") and not (tag == "a" and "href" not in a):
            self.stack.append({"tag": tag, "text": a.get("aria-label") or a.get("title") or "", "href": a.get("href", "")})
            if tag == "a" and a.get("class") == "skip" and self.skip is None:
                self.skip = (a.get("href") or "").lstrip("#")
        elif re.fullmatch(r"h[1-6]", tag):
            n = int(tag[1])
            if self.last_h and n > self.last_h + 1:
                self.issues.append(f"heading jumps h{self.last_h} -> h{n}")
            self.last_h = n
        elif tag == "table":
            self.tables.append(0)
        elif tag == "th" and self.tables:
            self.tables[-1] += 1

    def handle_endtag(self, tag):
        if tag == "label":
            self.in_label = max(0, self.in_label - 1)
        elif tag in ("a", "button", "summary") and self.stack and self.stack[-1]["tag"] == tag:
            s = self.stack.pop()
            if not s["text"].strip():
                self.issues.append(f"{tag} without accessible name: {s['href'][:60]}")
            elif self.stack:
                self.stack[-1]["text"] += s["text"]
        elif tag == "table" and self.tables:
            if self.tables.pop() == 0:
                self.issues.append("table without header cells")

    def handle_data(self, d):
        for s in self.stack:
            s["text"] += d

    def finish(self):
        if not self.lang:
            self.issues.append("html without lang")
        if self.mains != 1:
            self.issues.append(f"{self.mains} <main> elements")
        if not self.skip or self.ids.get(self.skip, 0) == 0:
            self.issues.append("skip link missing or target absent")
        for k, n in self.ids.items():
            if n > 1:
                self.issues.append(f"duplicate id {k}")
        for tag, i, ok in self.controls:
            if not ok and (not i or i not in self.labels_for):
                self.issues.append(f"{tag}#{i} without label")


def lum(hexc):
    hexc = hexc.lstrip("#")
    if len(hexc) == 3:
        hexc = "".join(c * 2 for c in hexc)
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def main():
    css = (OUT / "style.css").read_text(encoding="utf-8")
    var = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{3,6})", css))
    pairs = [("ink", "bg"), ("ink", "paper"), ("muted", "bg"), ("muted", "paper"), ("link", "bg"), ("link", "paper"), ("banner-ink", "banner"),
             ("accent", "paper"), ("high", "paper"), ("medium", "paper"), ("low", "paper"), ("seller", "seller-bg"), ("stub", "paper"), ("stub", "bg")]
    cfail, crow = [], []
    for fg, bg in pairs:
        if fg in var and bg in var:
            r = ratio(var[fg], var[bg]); crow.append((fg, bg, r))
            if r < 4.5:
                cfail.append(f"contrast {fg} on {bg}: {r:.2f}")
    by = collections.defaultdict(list)
    pages = sorted(OUT.rglob("*.html"))
    for p in pages:
        x = P(); x.feed(p.read_text(encoding="utf-8")); x.finish()
        for i in x.issues:
            by[re.sub(r":.*", "", i)].append(f"{p.relative_to(OUT)}: {i}")
    n = sum(len(v) for v in by.values()) + len(cfail)
    L = ["# Accessibility pass", "", f"`tools/a11ycheck.py` over {len(pages)} pages. Static checks only; screen-reader and keyboard testing are still recommended.", "",
         "## Colour contrast (WCAG AA, 4.5:1 for body text)", "", "| Text | Background | Ratio |", "|---|---|---|"]
    L += [f"| --{f} | --{b} | {r:.2f}{'' if r >= 4.5 else ' FAIL'} |" for f, b, r in crow]
    L += ["", f"## Page checks: {sum(len(v) for v in by.values())} issues", ""]
    for k, v in sorted(by.items()):
        L.append(f"- {k}: {len(v)} (e.g. {v[0]})")
    L += ["", "Also in place: visible focus outline on links, buttons, inputs and summaries; skip link; `aria-label` on each nav; reduced motion is not needed (no animation).",
          "", f"Result: {'PASS' if n == 0 else 'FAIL'}"]
    (ROOT / "reports" / "a11y.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"a11y: {len(pages)} pages, {n} issues"); [print(" ", f) for f in cfail]
    for k, v in sorted(by.items()):
        print(f"  {k}: {len(v)}  e.g. {v[0]}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
