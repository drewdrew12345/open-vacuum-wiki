# Measurement checklist: hose, wand and tool ends

Generated from `data/fittings/fitting-chart.yaml` by `python3 tools/measure_checklist.py`. Re-run after adding fittings.

## Kit

- Digital caliper, 0.01 mm resolution (zero it before each part)
- Depth rod of the caliper for socket depth and insertion length
- Phone camera for one photo per part, with the part number visible if printed

## Per part

1. Note the sample: model or part number, and whether it is genuine OEM. Note where it came from (your own machine, borrowed, bought).
2. Male end: outside diameter at the tip (`od_tip_mm`) and at the end of the insertion length (`od_root_mm`). Three readings each, rotating 120 degrees; record the average to 0.1 mm.
3. Female end: inside diameter at the mouth (`id_mouth_mm`) and at the bottom of the socket (`id_depth_mm`). Three readings each.
4. Insertion length (`insertion_mm`): how far the male end goes in before it stops. Latch position (`latch_from_end_mm`) if there is a button or latch.
5. Hold type: friction_taper, button_latch, twist_lock, threaded or cuff (`connector_type`).
6. Fill `measured_by`, `measured_on` (YYYY-MM-DD), `instrument`, `readings`, `method`, `sample`, `source`, and set `status: measured`.
7. Fit tests: push two real parts together. Record a relation (`direct`, `loose`, `adapter`, `no`) with `basis: measured` only after trying it.

## Fittings to measure

### [ ] Kenmore canister wand-to-tool end (`kenmore-wand-tool`)

- Joint: Wand to tool; system: kenmore; status: unmeasured
- Nominal: none published
- Used by: kenmore-bc-series, kenmore-8-series, kenmore-2-series
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] Miele canister wand-to-tool end (`miele-wand-tool`)

- Joint: Wand to tool; system: miele; status: unmeasured
- Nominal: none published
- Used by: miele-complete-c3, miele-classic-c1, miele-complete-c2, miele-guard-m1, miele-guard-l1
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] SEBO FELIX hose-to-machine connector (`sebo-felix-hose-connector`)

- Joint: Hose to machine; system: sebo; status: unmeasured
- Nominal: none published
- Used by: sebo-felix
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] SEBO hose handle (hose-to-wand end) (`sebo-hose-handle`)

- Joint: Hose to wand; system: sebo; status: unmeasured
- Nominal: none published
- Used by: sebo-airbelt-d, sebo-airbelt-e, sebo-airbelt-k, sebo-automatic-x4-x5, sebo-automatic-x7-x8, sebo-dart, sebo-essential-g, sebo-felix, sebo-mechanical, sebo-softcase-ce12
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] SEBO wand-to-tool end (`sebo-wand-tool`)

- Joint: Wand to tool; system: sebo; status: unmeasured
- Nominal: none published
- Used by: sebo-airbelt-d, sebo-airbelt-e, sebo-airbelt-k, sebo-automatic-x4-x5, sebo-automatic-x7-x8, sebo-dart, sebo-essential-g, sebo-et-power-heads, sebo-felix, sebo-mechanical, sebo-softcase-ce12
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] Central-vac hose, 1-3/8 in inside diameter (`central-hose-1-3-8in`)

- Joint: Hose (nominal size); system: 1-3/8in; status: oem_stated
- Nominal: 1-3/8 in (maker: nutone-cvac-catalog, p.19)
- Used by: nutone-pp-power-units
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] Central-vac in-wall tubing, 2 in (`central-tubing-2in`)

- Joint: In-wall tubing; system: 2in; status: oem_stated
- Nominal: 2 in (maker: vacuflo-pu-manual, p.8)
- Used by: vacuflo-power-units-8773, vacuflo-mx2500
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] 1-1/4 in hose (small shop-vac / utility) (`hose-1-1-4in`)

- Joint: Hose (nominal size); system: 1-1/4in; status: oem_stated
- Nominal: 1-1/4 in (maker: dewalt-dcv581h-manual, p.11)
- Used by: dewalt-dcv581h, kenmore-kw3030
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] 1-7/8 in hose (mid shop-vac) (`hose-1-7-8in`)

- Joint: Hose (nominal size); system: 1-7/8in; status: oem_stated
- Nominal: 1-7/8 in (maker: milwaukee-0930-manual, p.3)
- Used by: milwaukee-m18-fuel-wet-dry
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] 2-1/2 in hose (large shop-vac) (`hose-2-1-2in`)

- Joint: Hose (nominal size); system: 2-1/2in; status: oem_stated
- Nominal: 2-1/2 in (maker: milwaukee-0930-manual, p.3)
- Used by: milwaukee-m18-fuel-wet-dry
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

### [ ] 35 mm hose (Kenmore wet/dry canister) (`hose-35mm-kenmore-wet-dry`)

- Joint: Hose (nominal size); system: 35mm; status: oem_stated
- Nominal: 35 mm (maker: kenmore-web-kenmore-all-purpose-wet-dry-canister-vacuum-kw3050, p.1)
- Used by: kenmore-kw3050
- Sample to find: a genuine part from one of the machines above

| field | value |
|---|---|
| od_tip_mm |  |
| od_root_mm |  |
| id_mouth_mm |  |
| id_depth_mm |  |
| insertion_mm |  |
| latch_from_end_mm |  |
| readings |  |
| instrument |  |
| sample |  |
| source |  |
| measured_by |  |
| measured_on |  |

## Fit tests worth doing first

Cross-brand pairs the chart records as unknown; each needs two genuine parts and a recorded result.

- [ ] `sebo-wand-tool` with `miele-wand-tool`
- [ ] `sebo-wand-tool` with `kenmore-wand-tool`
- [ ] `miele-wand-tool` with `kenmore-wand-tool`
- [ ] `central-hose-1-3-8in` with `hose-1-1-4in`

Paste results into `data/fittings/fitting-chart.yaml` (schema: `fitting.measured` and `fit_relation` in `schema/wiki.schema.yaml`), then run `python3 tools/validate.py` and `python3 site/build.py`.
