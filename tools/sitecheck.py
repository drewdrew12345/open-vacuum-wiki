#!/usr/bin/env python3
"""Static checks over the built site (site/out): internal links, anchors, orphans,
titles, duplicate titles, meta, headings, images alt, tables, empty sections.
usage: python3 tools/sitecheck.py [site/out] [--json reports/sitecheck.json]"""
import sys, os, re, json, collections, posixpath
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup
root = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else 'site/out'
pages = {}
for dp, dn, fn in os.walk(root):
    for f in fn:
        if f.endswith('.html'):
            p = os.path.relpath(os.path.join(dp, f), root).replace(os.sep, '/')
            pages[p] = BeautifulSoup(open(os.path.join(dp, f), encoding='utf-8').read(), 'lxml')
files = set()
for dp, dn, fn in os.walk(root):
    for f in fn:
        files.add(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, '/'))
# pictures live in R2 (served at /img/* by functions/img); unless the build copied them (WIKI_LOCAL_ASSETS / img/ in
# the output), an /img/... reference counts as present when it is in data/assets-manifest.json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from assetlib import load_manifest
LOCAL_IMG = os.path.isdir(os.path.join(root, 'img'))
MANIFEST = load_manifest()
if not LOCAL_IMG:
    files |= set(MANIFEST)
img_refs = set()
broken, badanchor, inbound = [], [], collections.Counter()
ids = {p: {t.get('id') for t in s.find_all(id=True)} for p, s in pages.items()}
titles = collections.defaultdict(list)
issues = collections.defaultdict(list)
external = set()
for p, s in pages.items():
    t = (s.title.string or '').strip() if s.title else ''
    titles[t].append(p)
    if not t: issues['no_title'].append(p)
    if not s.find('meta', attrs={'name': 'description'}): issues['no_meta_description'].append(p)
    h1 = s.find_all('h1')
    if len(h1) != 1: issues['h1_count_not_1'].append(f'{p} ({len(h1)})')
    if not s.find(class_='crumbs') and p not in ('index.html', '404.html'): issues['no_breadcrumb'].append(p)
    for img in s.find_all('img'):
        if not img.get('alt'): issues['img_no_alt'].append(p)
        src = img.get('src') or ''
        if src and not urlsplit(src).scheme and not src.startswith('data:'):
            tgt = src.lstrip('/') if src.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(p), unquote(src)))
            img_refs.add(tgt)
            if tgt not in files: broken.append((p, src))
    # empty headings sections: h2 followed directly by h2 / end
    for h2 in s.find_all('h2'):
        nxt = h2.find_next_sibling()
        if nxt is None or nxt.name in ('h2',):
            issues['empty_section'].append(f'{p}: {h2.get_text(strip=True)}')
    for ul in s.find_all('ul'):
        if not ul.find('li') and ul.get('id') != 'results': issues['empty_list'].append(p)
    for a in s.find_all('a', href=True):
        href = a['href']
        u = urlsplit(href)
        if u.scheme in ('http', 'https', 'mailto'):
            external.add(href); continue
        if not u.path and u.fragment:
            if u.fragment not in ids[p]: badanchor.append((p, href))
            continue
        tgt = u.path.lstrip("/") if u.path.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(p), unquote(u.path)))
        if tgt.endswith('/') or tgt == '.': tgt = (tgt.rstrip('/') + '/index.html').lstrip('./')
        if tgt not in files:
            broken.append((p, href)); continue
        if tgt != p: inbound[tgt] += 1
        if u.fragment and tgt in ids and u.fragment not in ids[tgt]:
            badanchor.append((p, href))
drafts = {p for p, s in pages.items() if s.find('meta', attrs={'name': 'wiki-draft'})}  # unlinked drafts (legal/takedown/bot)
orphans = [p for p in pages if inbound[p] == 0 and p not in ('index.html', '404.html') and p not in drafts]
dups = {t: ps for t, ps in titles.items() if len(ps) > 1}
rep = {
    'pages': len(pages), 'internal_broken': len(broken), 'bad_anchors': len(badanchor),
    'orphans': len(orphans), 'drafts_unlinked': len(drafts), 'duplicate_titles': len(dups), 'external_links': len(external),
    'issues': {k: len(v) for k, v in issues.items()},
    'img_mode': 'local files in output' if LOCAL_IMG else 'R2 (checked against data/assets-manifest.json)',
    'img_referenced': len(img_refs), 'img_not_in_manifest': len([t for t in img_refs if t.startswith('img/') and t not in MANIFEST]),
}
print(json.dumps(rep, indent=1))
for x in broken[:15]: print('BROKEN', x)
for x in badanchor[:10]: print('ANCHOR', x)
for x in orphans[:15]: print('ORPHAN', x)
for t, ps in list(dups.items())[:10]: print('DUPTITLE', t, ps[:4])
for k, v in issues.items():
    for x in v[:6]: print(k.upper(), x)
if '--json' in sys.argv:
    out = sys.argv[sys.argv.index('--json') + 1]
    rep.update({'broken': broken, 'bad_anchors_list': badanchor, 'orphan_list': orphans, 'dup_titles': dups, 'issue_lists': issues})
    json.dump(rep, open(out, 'w'), indent=1)
