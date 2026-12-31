#!/usr/bin/env python3
"""Screenshot helper for visual review (local only).
usage: shots.py OUTDIR NAME URLPATH [width] [height] [--tiles]
Takes a headless Chrome screenshot of http://localhost:8765/URLPATH (port from $SHOTS_PORT if set), trims the
blank bottom, and optionally splits it into ~1100px tiles NAME-1.png, NAME-2.png..."""
import subprocess, sys, os
from PIL import Image, ImageChops
out, name, path = sys.argv[1:4]
w = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4].isdigit() else 1280
h = int(sys.argv[5]) if len(sys.argv) > 5 and sys.argv[5].isdigit() else 5000
tiles = '--tiles' in sys.argv
os.makedirs(out, exist_ok=True)
fn = os.path.join(out, name + '.png')
subprocess.run(['/usr/bin/google-chrome', '--headless=new', '--no-sandbox', '--disable-gpu',
                '--hide-scrollbars', f'--screenshot={fn}', f'--window-size={w},{h}',
                f'http://localhost:{os.environ.get("SHOTS_PORT") or os.environ.get("SHOT_PORT", "8765")}/{path}'], capture_output=True, timeout=60)
im = Image.open(fn).convert('RGB')
# trim bottom rows equal to the bottom-left pixel colour
bg = im.getpixel((2, im.height - 2))
bgim = Image.new('RGB', im.size, bg)
bbox = ImageChops.difference(im, bgim).getbbox()
if bbox:
    im = im.crop((0, 0, im.width, min(im.height, bbox[3] + 20)))
im.save(fn)
print(fn, im.size)
if tiles:
    th = 1000 if w > 600 else 1400
    for i, y in enumerate(range(0, im.height, th)):
        t = im.crop((0, y, im.width, min(im.height, y + th)))
        tf = os.path.join(out, f'{name}-{i+1}.png'); t.save(tf); print(tf)
