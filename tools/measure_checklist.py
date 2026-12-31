#!/usr/bin/env python3
"""Write reports/measure-checklist.md from data/fittings/fitting-chart.yaml (phase 5 adapter data model)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site"))
import build  # noqa: E402  (also wires features.B)
import features  # noqa: E402

w = build.load_wiki()
out = ROOT / "reports" / "measure-checklist.md"
out.write_text(features.measure_checklist(w), encoding="utf-8")
print(out)
