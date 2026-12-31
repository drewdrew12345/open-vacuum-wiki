/* Client-side search over the generated index. No network besides the index file.
   Matching (phase 5): every query word must match an entry, by
   1. plain substring of the entry text ("felix"),
   2. punctuation-free form, so "116.20112", "116-20112" and "11620112" all find Kenmore 116.20112, and "et2" finds ET-2,
   3. a close spelling (one edit for words of 4-7 letters, two for longer), so "feliz" or "kenmor" still match,
   4. a simple word stem ("spinning" -> "spin", "filters" -> "filter").
   Punctuation-free matches of short queries (under 5 characters) must start at a word, so "et-1" finds ET-1 but not "HET160".
   5. a longer rating-plate number: a page whose number is the start of the query ("NV356E" -> NV356, "116.20112400" ->
      116.20112), or follows a leading 3-digit source code ("125.10701610" -> 10701); badged "partial number".
   Model pages also index their aliases (full label numbers, suffix variants, rating-plate codes printed in a cited manual).
   If nothing matches every word, small words ("not", "my", "won't") and generic words ("vacuum", "hoover") are dropped
   and the search is run again; the status line says which words were ignored. If that still finds nothing, pages
   matching some of the words are listed, most words first ("Some words matched").
   Results are ranked: exact model or part number first, then name matches, then pages by kind. */
(function () {
  const input = document.getElementById("q");
  const out = document.getElementById("results");
  const status = document.getElementById("search-status");
  if (!input || !out) return;

  let index = [];
  const KIND_BOOST = { "model": 30, "part number": 26, "store number": 26, "family": 24, "brand": 22, "category": 18, "bag_type": 18,
    "model · auto-extracted": 20, "manufacturer": 12, "page": 14, "guide": 20, "known model number only": 2 };

  function compact(s) { return String(s || "").toLowerCase().replace(/[^a-z0-9]/g, ""); }

  function prep(items) {
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      it._t = (it.text + " " + (it.name || "") + " " + (it.brand || "")).toLowerCase();
      it._c = compact(it._t);
      const toks = it._t.split(/[\s\/(),]+/).map(compact).filter(Boolean);   // word starts in the compact text
      it._cj = toks.join(""); it._cs = {}; let off = 0;
      for (let k = 0; k < toks.length; k++) { it._cs[off] = 1; off += toks[k].length; }
      it._n = compact(it.name);
      it._ids = (it.mn || []).map(compact);
      it._nw = String(it.name || "").toLowerCase().split(/[\s\/(),]+/).map(compact).filter(Boolean);
      const seen = {};
      it._w = it._t.split(/[^a-z0-9]+/).filter(function (w) { if (w.length < 3 || seen[w]) return false; seen[w] = 1; return true; });
    }
    return items;
  }

  function ready(data) {
    index = prep(data || []);
    const params = new URLSearchParams(window.location.search);
    const initial = params.get("q");
    if (initial && !input.value) input.value = initial;
    if (input.value) run();
    else if (status) status.textContent = index.length + " pages indexed. Model numbers (116.20112, ET-2, BC4026) and part numbers (7029AM) are accepted.";
  }

  function load() {
    if (window.SEARCH_INDEX && window.SEARCH_INDEX.length) { ready(window.SEARCH_INDEX); return; }
    fetch("search-index.json")
      .then(function (r) { return r.json(); })
      .then(ready)
      .catch(function () {
        if (status) status.textContent = "Search index could not be loaded. Serve the site over HTTP (python3 -m http.server -d site/out).";
      });
  }

  // bounded Levenshtein: returns d <= max or max+1
  function lev(a, b, max) {
    if (Math.abs(a.length - b.length) > max) return max + 1;
    let prev = new Array(b.length + 1);
    for (let j = 0; j <= b.length; j++) prev[j] = j;
    for (let i = 1; i <= a.length; i++) {
      const cur = [i];
      let best = i;
      for (let j = 1; j <= b.length; j++) {
        const v = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        cur.push(v);
        if (v < best) best = v;
      }
      if (best > max) return max + 1;
      prev = cur;
    }
    return prev[b.length];
  }

  // a compact query found in the compact text: anywhere for 5+ characters, else only where a word starts
  function inCompact(it, tc) {
    if (tc.length >= 5) return it._c.indexOf(tc) >= 0;
    let i = it._cj.indexOf(tc);
    while (i >= 0) { if (it._cs[i]) return true; i = it._cj.indexOf(tc, i + 1); }
    return false;
  }
  function nameHas(it, tc) {   // compact query inside the name, word-aligned when short
    if (tc.length >= 5) return it._n.indexOf(tc) >= 0;
    for (let k = 0; k < it._nw.length; k++) if (it._nw.slice(k).join("").indexOf(tc) === 0) return true;
    return false;
  }

  // "spinning" -> ["spinn", "spin"], "filters" -> ["filter"]; words of 5+ letters only
  function stems(t) {
    const r = [];
    if (!/^[a-z]{5,}$/.test(t)) return r;
    const m = t.match(/^(.{3,}?)(ing|ed|es|s)$/);
    if (m) { r.push(m[1]); if (/(.)\1$/.test(m[1])) r.push(m[1].slice(0, -1)); }
    return r;
  }

  const SOFT = { "not": 1, "no": 1, "the": 1, "a": 1, "an": 1, "my": 1, "is": 1, "it": 1, "isnt": 1, "wont": 1, "doesnt": 1, "does": 1,
    "dont": 1, "cant": 1, "will": 1, "of": 1, "for": 1, "on": 1, "in": 1, "with": 1, "and": 1, "to": 1, "how": 1, "what": 1, "why": 1,
    "vacuum": 1, "vacuums": 1, "vac": 1, "cleaner": 1, "hoover": 1, "hoovers": 1, "machine": 1 };

  function termScore(it, term) {
    const s = termScore1(it, term);
    if (s) return s;
    const st = stems(term);
    for (let k = 0; k < st.length; k++) { const s2 = termScore1(it, st[k]); if (s2 && s2 !== 6 && s2 !== 7) return Math.max(5, s2 - 5); }
    return 0;
  }

  // score one query word against one entry: 0 = no match
  function termScore1(it, term) {
    const tc = compact(term);
    if (!tc) return 1;
    if (it._ids.indexOf(tc) >= 0) return 100;           // exact model / part number
    if (it._n === tc) return 80;
    if (it._nw.indexOf(tc) >= 0) return 50;              // whole word of the name ("c3", "et-2")
    if (it._n.indexOf(tc) === 0) return 40;
    if (nameHas(it, tc)) return 30;
    if (it._t.indexOf(term) >= 0 && (term.length >= 5 || inCompact(it, tc))) return 20;
    if (tc.length >= 2 && inCompact(it, tc)) return 15;
    if (tc.length >= 4 && /^[a-z]+$/.test(tc)) {   // spelling slips in words only, never in numbers
      const max = tc.length >= 8 ? 2 : 1;
      for (let k = 0; k < it._nw.length; k++) {
        if (it._nw[k].length >= 4 && lev(tc, it._nw[k], max) <= max) return 7;   // close spelling of a name word
      }
      for (let k = 0; k < it._w.length; k++) {
        const w = it._w[k];
        if (lev(tc, w.length > tc.length + max ? w.slice(0, tc.length + max) : w, max) <= max) return 6;
      }
    }
    const nv = numberScore(it, tc);
    if (nv) return nv;
    return 0;
  }

  // Rating-plate numbers are often longer than the number the wiki files a page under. For a number-like word
  // (has a digit, 5+ characters) that matched nothing above, accept a page whose model/part number (or alias):
  //  - is a prefix of the query with at most 4 trailing characters left ("nv356e" -> NV356, "11620112400" -> 116.20112,
  //    "bu4050x" -> BU4050), or
  //  - is a prefix after dropping a leading 3-digit maker/source code from an all-digit query ("12510701610" -> 10701).
  // Returns 35 (shown with a "partial number" badge) or 0.
  function numberScore(it, tc) {
    if (tc.length < 5 || !/[0-9]/.test(tc) || !it._ids.length) return 0;
    const cands = [tc];
    if (/^[0-9]{8,}$/.test(tc)) cands.push(tc.slice(3));
    for (let c = 0; c < cands.length; c++) {
      const q = cands[c];
      for (let k = 0; k < it._ids.length; k++) {
        const id = it._ids[k];
        if (id.length >= 5 && /[0-9]/.test(id) && q.length > id.length && q.length - id.length <= 4 && q.indexOf(id) === 0) return 35;
        if (c > 0 && id === q) return 35;
      }
    }
    return 0;
  }

  function run() {
    const raw = (input.value || "").trim().toLowerCase();
    if (compact(raw).length < 2) {
      out.innerHTML = "";
      if (status) status.textContent = "Type at least two letters or digits.";
      return;
    }
    const all = raw.split(/\s+/).filter(Boolean);
    let res = search(all, compact(raw)), dropped = [];
    if (!res.hits.length) {
      const hard = all.filter(function (t) { return !SOFT[compact(t)]; });
      if (hard.length && hard.length < all.length) {
        dropped = all.filter(function (t) { return SOFT[compact(t)]; });
        res = search(hard, compact(hard.join(" ")));
      }
    }
    let partial = false;
    if (!res.hits.length) {   // still nothing: rank pages by how many of the (hard) words they contain
      const hard = all.filter(function (t) { return !SOFT[compact(t)]; });
      if (hard.length > 1) { res = search(hard, compact(hard.join(" ")), true); partial = res.hits.length > 0; dropped = []; }
    }
    show(res.hits, res.fuzzyUsed, res.hits.length ? dropped : [], partial);
  }

  function search(terms, whole, anyWord) {
    const hits = [];
    let fuzzyUsed = false;
    for (let i = 0; i < index.length; i++) {
      const it = index[i];
      let score = 0, fz = false, ok = true, nmatch = 0, pn = false;
      for (let t = 0; t < terms.length; t++) {
        const s = termScore(it, terms[t]);
        if (!s) { ok = false; if (anyWord) continue; break; }
        nmatch++;
        if (s === 6 || s === 7) { fz = true; if (s === 7) score += 25; }
        if (s === 35) pn = true;
        score += s;
      }
      if (anyWord) {   // partial fallback: at least one word, more words first
        if (!nmatch) continue;
        score += nmatch * 100;
        ok = true;
      }
      if (!ok) {   // whole query as one model number: "116 20112", "et 2"
        if (whole.length >= 3 && (it._ids.indexOf(whole) >= 0 || nameHas(it, whole))) score = 60;
        else if (whole.length >= 5 && numberScore(it, whole)) { score = 35; pn = true; }
        else continue;
      }
      if (whole.length >= 3 && it._ids.indexOf(whole) >= 0) score += 120;
      score += KIND_BOOST[it.kind] || 8;
      if (fz) fuzzyUsed = true;
      hits.push({ it: it, s: score, fz: fz, pn: pn, nm: nmatch });
    }
    hits.sort(function (a, b) { return b.s - a.s || a.it.name.localeCompare(b.it.name); });
    return { hits: hits, fuzzyUsed: fuzzyUsed };
  }

  function show(hits, fuzzyUsed, dropped, partial) {
    const shown = hits.slice(0, 60);
    const anyPn = shown.some(function (x) { return x.pn; });
    if (status) status.textContent = hits.length + " match" + (hits.length === 1 ? "" : "es") + (hits.length > 60 ? ", best 60 shown" : "") + "." +
      (partial ? " No page matched every word; these match some of them, most words first." : "") +
      (anyPn ? " Some results match only the start of the number you typed (marked); check the full number on the page." : "") +
      (fuzzyUsed ? " Some results are close spellings (marked)." : "") +
      (dropped.length ? " Nothing matched every word, so these were ignored: " + dropped.join(", ") + "." : "");
    const html = shown.map(function (h) {
      const item = h.it;
      const kind = (item.kind || "").replace(/_/g, " ");
      const extra = item.brand ? " · " + item.brand : "";
      const fz = (h.fz ? ' <span class="badge">close spelling</span>' : "") + (h.pn ? ' <span class="badge">partial number</span>' : "");
      return '<li><div class="kind">' + escapeHtml(kind) + escapeHtml(extra) + fz + '</div><a href="' + escapeHtml(item.href) + '"' + (item.nf ? ' rel="nofollow"' : "") + ">" + escapeHtml(item.name) + "</a></li>";
    }).join("");
    out.innerHTML = html || '<li>No matches. Check the number on the rating plate (often under the machine or behind the bag door), or browse <a href="brands/index.html">by brand</a>.</li>';
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  let timer = null;
  input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(run, 250); });
  input.addEventListener("search", run);
  load();
})();
