// Search regression checks: node tools/search_test.js [site/out]
// Runs site/static/search.js against the built index with a stub DOM.
const fs = require("fs"), path = require("path");
const out = process.argv[2] || "site/out";
const src = fs.readFileSync(path.join(__dirname, "..", "site/static/search.js"), "utf8");
const idx = JSON.parse(fs.readFileSync(path.join(out, "search-index.json"), "utf8"));
function q(text) {
  const res = { innerHTML: "" }, st = { textContent: "" }, inp = { value: text, addEventListener() {} };
  global.document = { getElementById: (id) => (id === "q" ? inp : id === "results" ? res : st) };
  global.window = { SEARCH_INDEX: idx.map((x) => Object.assign({}, x)), location: { search: "" } };
  eval(src);
  return [...res.innerHTML.matchAll(/">([^<]*)<\/a><\/li>/g)].map((m) => m[1]);
}
const CASES = [  // [query, a name that must be in the top 5, a pattern no result may match]
  ["brushroll not spinning", "Brush roll won't spin", null],
  ["henry hoover", "Numatic Henry", null],
  ["et-1", "SEBO ET-1 Power Head", /Hetty/],
  ["et2", "SEBO ET-2 Power Head", /Hetty/],
  ["116.20112", "Kenmore 116.20112", null],
  ["116 20112", "Kenmore 116.20112", null],
  ["7029am", "SEBO 7029AM", null],
  ["feliz", "SEBO FELIX", null],
  // label / rating-plate numbers (review r2 item 2): aliases from cited manuals, then the query-time normaliser
  ["125.21814610", "Kenmore Elite 21814", null],
  ["125.10701610", "Kenmore", null],
  ["12581414610", "Kenmore", null],
  ["116.20112400", "Kenmore 116.20112", null],
  ["11620112400", "Kenmore 116.20112", null],
  ["116.39115900", "Kenmore 116.39115", null],
  ["SW010100US", "Tineco", null],
  ["NV356E", "Shark", null],
  ["nv352b", "Shark", null],
  ["kenmore 116.20112400", "Kenmore 116.20112", null],
  // partial fallback: one unknown word no longer empties the page
  ["kenmore bc4026 zzzqqq", "Kenmore", null],
  // coverage-8 gap fill (tools/gap_report.py + tools/add_model.py)
  ["roborock s6", "Roborock S6", null],
  ["valzer l-ion", "Lindhaus Valzer Digital", null],
  ["mova p10 pro ultra", "MOVA P10 Pro Ultra", null],
];
let bad = 0;
for (const [text, want, never] of CASES) {
  const r = q(text);
  const ok = r.slice(0, 5).some((n) => n.indexOf(want) === 0) && !(never && r.some((n) => never.test(n)));
  if (!ok) bad++;
  console.log((ok ? "ok   " : "FAIL ") + JSON.stringify(text) + " -> " + r.slice(0, 4).join(" ; "));
}
process.exit(bad ? 1 : 0);
