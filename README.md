# 2D CAD / Blueprint Quantity (BOQ) and Dimension-Mismatch Auditor

A small, dependency-free Python tool that reads an ASCII DXF drawing and a
floor-plan dimension list, builds a bill of quantities (BOQ) from the
drawing, works out room areas and perimeters, and flags rooms whose stated
dimensions disagree between the two sources.

## Quickstart

Clone, then run the web app (Python 3.10+, no packages to install):

```bash
python3 app.py
# open http://127.0.0.1:8000
```

The page serves the dashboard with a live audit panel prefilled with the
bundled sample. Paste your own ASCII DXF text and plan dimensions there,
or call the JSON API:

```bash
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8000/api/sample
curl -X POST http://127.0.0.1:8000/api/audit \
  -H 'Content-Type: application/json' \
  -d '{"use_sample": true}'
curl -X POST http://127.0.0.1:8000/api/predict-cost \
  -H 'Content-Type: application/json' \
  -d '{"area_sqft": 1500, "rooms": 5, "floors": 2, "bathrooms": 3, "quality": "premium"}'
curl -X POST http://127.0.0.1:8000/api/anomalies \
  -H 'Content-Type: application/json' \
  -d '{"values": [10, 11, 10.5, 12, 11.5, 10.8, 95]}'
```

For real input, send `dxf_text` with the text of an ASCII DXF file and
either `plan_text` (lines such as `Kitchen: 10x11 ft`) or structured
`plan_dimensions`:

```json
{
  "dxf_text": "0\nSECTION\n2\nENTITIES\n...",
  "plan_dimensions": [
    {"name": "Kitchen", "width": 10, "height": 11, "unit": "ft"}
  ],
  "tolerance_m": 0.01
}
```

With Docker:

```bash
docker build -t cad-boq-auditor .
docker run --rm -p 8000:8000 cad-boq-auditor
```

Set `HOST` or `PORT` to change the bind address. Run the tests with
`python3 -m unittest -v`.

Typical use: a plan note says the kitchen is 10x11 ft while the drawing
label says 10x12 ft. The auditor reports both values, rates how serious
the disagreement is, and totals the quantities that estimating or checking
work usually starts from.

## Quick start

```bash
python3 auditor.py sample.dxf floor_plan.txt
python3 auditor.py --format text sample.dxf floor_plan.txt
python3 auditor.py --format markdown sample.dxf floor_plan.txt
python3 -m unittest -v
```

Only the Python standard library is used, and Python 3.8 or newer is
enough. Run the commands from this directory so the flat module imports
resolve.

## Dashboard

Open `dashboard.html` in any browser — it is a single self-contained file
with inline CSS and JavaScript, works fully offline, and needs no server or
build step. Styled as a blueprint drawing sheet (Sheet A-101, with title
block, grid bubbles, dimension lines, north arrow and scale bar), it shows:

- a clickable SVG floor plan (Living Room, Kitchen, Bath, Study, Bedroom);
  selecting a room opens its inspection panel and highlights its BOQ rows;
- dimension-mismatch flags comparing the plan note against the drawing
  label per room, with editable dimensions, an adjustable tolerance slider
  (in centimetres), and minor / moderate / major severity from area spread —
  the sample flags Kitchen (10x11 ft plan vs 10x12 ft drawing) and Bath,
  with Study as a minor flag;
- an editable BOQ table (item names, quantities and rates) with live line
  amounts, search, category and selected-room filters, add/delete rows,
  cost-by-category bars, and subtotal plus editable contingency and GST
  percentages feeding the grand total;
- CSV export of the BOQ and a print-friendly sheet view.

The dashboard carries its own sample data (the plan rooms above plus a
priced estimate in rupees) and does not read the DXF or plan files; use the
CLI for auditing real drawings. "Reset sample" restores the original data.

## Command line

```text
python3 auditor.py [--format json|text|markdown] [--tolerance METRES] [DXF] [PLAN]
```

- `DXF` defaults to `sample.dxf` and `PLAN` defaults to `floor_plan.txt`.
- `--format` chooses JSON (the default), a plain-text report, or a
  Markdown report with tables.
- `--tolerance` sets how far apart two stated sides may be, in metres,
  before the room is flagged. The default is 0.01 m (one centimetre),
  which absorbs rounding between feet and metres.

## What it reads

### DXF entities

The parser understands the group-code structure of ASCII DXF and measures
these entity types:

| Entity | Measured |
| --- | --- |
| `LINE` | length between start and end points |
| `CIRCLE` | circumference and enclosed area |
| `ARC` | arc length and sector area from radius and start/end angles |
| `LWPOLYLINE` | segment length, plus enclosed area when the closed flag is set |
| `POLYLINE` | same as above, with `VERTEX` records folded into the parent |
| `POINT` | counted |
| `TEXT` / `MTEXT` | label text collected (`MTEXT` chunks are joined) |
| `INSERT` | counted overall and per block name, for example `INSERT:DOOR` |

Every entity also contributes to a per-layer breakdown of counts, total
length and total area. Structural records such as `SECTION`, `ENDSEC` and
`EOF` frame the drawing and are not counted as geometry. Unknown entity
types are counted but carry no geometry.

### Floor-plan dimensions

One room per line, in forms such as:

```text
Kitchen: 10x11 ft
Bedroom: 12x10 ft
Living Room: 15x12 ft
Studio: 4x3 m
Bath: 3000x2000 mm
```

Units `ft`, `m`, `mm`, `cm` and `in` are recognised, along with spelled-out
forms such as `feet` and `metres`. A missing unit defaults to feet. Room
names are normalised (whitespace collapsed, title case) so that labels
from the drawing and lines from the plan group together. Drawing labels
that contain a dimension, such as the text `Kitchen 10x12 ft`, are treated
as a second dimension source.

## How the audit works

1. The BOQ is built from the drawing: entity counts, lengths per type,
   areas per type, labels, block counts, layer totals and BOQ line items
   with a unit and quantity for each item and layer.
2. Dimensions are collected from the plan text first, then from drawing
   labels, and grouped by room name.
3. The first observation of a room becomes its canonical size, so the plan
   takes precedence over a drawing label. Each room reports its area and
   perimeter in the stated unit and converted to metres.
4. Observations are compared side by side in metres, shortest side first,
   so a room written as 12x10 in one source and 10x12 in another agrees,
   and 10 ft agrees with 3.048 m.
5. A room whose sides differ by more than the tolerance is flagged with
   every stated value, the largest side difference, the percentage spread
   between the stated areas, and a severity rating: `minor` under a 2
   percent area spread, `moderate` under 10 percent, otherwise `major`.

## Local machine-learning models

`ml_models.py` adds two small statistical models, implemented from
scratch on the standard library only (no packages, no network, no
model files). Both are deterministic: the same input always gives
the same output.

### Dimension and quantity anomaly detection

Values are scored with a robust modified z-score,
`0.6745 * (x - median) / MAD`, where MAD is the median absolute
deviation of the group. Median/MAD are used instead of mean/standard
deviation because a single wild value (a room typed as 60x50 ft
instead of 6x5, say) would drag a mean towards itself and hide.
Values are only compared within the same metric, groups of fewer
than four values are never flagged, and the default flagging
threshold is a score of 3.5.

Every `POST /api/audit` response now includes `anomaly_flags` next to
`mismatch_flags`: room areas (m2), perimeters (m) and aspect ratios
are scored as separate groups, and BOQ line quantities are grouped
by unit so lengths are never compared with counts. Pass
`anomaly_threshold` in the audit body to override the threshold.
Each flag carries the item name, metric, value, unit, score, group
median and MAD, and a plain-language reason.

The same scoring is available on its own:

```bash
curl -X POST http://127.0.0.1:8000/api/anomalies \
  -H 'Content-Type: application/json' \
  -d '{"items": [
        {"name": "Kitchen", "metric": "room_area", "value": 10.2, "unit": "m2"},
        {"name": "Bedroom", "metric": "room_area", "value": 11.1, "unit": "m2"},
        {"name": "Study",   "metric": "room_area", "value": 10.5, "unit": "m2"},
        {"name": "Bath",    "metric": "room_area", "value": 9.8,  "unit": "m2"},
        {"name": "Store",   "metric": "room_area", "value": 95.0, "unit": "m2"}
      ]}'
```

The response contains `anomalies` (flagged items only), `scored`
(every item with its score and reason), `count`, `anomaly_count` and
the `threshold` used. Instead of `items`, the body may carry a bare
`values` list of numbers, `plan_dimensions` (scored by floor area),
or `boq_items` copied from an audit response.

### Construction cost prediction

`POST /api/predict-cost` fits a multiple linear regression from
scratch -- normal equations solved by Gaussian elimination with
partial pivoting, features standardised internally and coefficients
converted back to original units -- and predicts total cost in
rupees. Inputs:

| Field | Meaning | Default |
| --- | --- | --- |
| `area_sqft` | built-up area in square feet (required; `area` also accepted) | -- |
| `rooms` | room count | 3 |
| `floors` | number of floors | 1 |
| `bathrooms` | bathroom count | 2 |
| `quality` | finish level 1-5, or `economy` / `basic` / `standard` / `premium` / `luxury` | 3 (`standard`) |

Alongside the five inputs the model uses two interaction terms,
`area_x_quality` and `area_x_extra_floors`, because a finish upgrade
or an extra floor costs more on a larger building. The response
returns `predicted_cost`, `predicted_cost_per_sqft`, the exact
`inputs` used, `features_used`, `coefficients` (including
`intercept`, in original units, so each number reads as "rupees per
extra unit of this feature"), and train/holdout `metrics`
(R-squared, MAE, RMSE) under `model`.

Training data is bundled in `ml_models.py` as 120 deterministic
synthetic historical-style project records (fixed seed, generated
from a rate-per-square-foot rule of thumb plus per-room and
per-bathroom allowances and a few percent of noise). Every fifth
record is held out of the fit; on that holdout the model scores
R-squared around 0.99 with a mean absolute error around
Rs 1.9 lakh, roughly 3 percent of a typical project cost in the
data. For example, 1500 sq ft, 5 rooms, 2 floors, 3 bathrooms at
premium finish predicts about Rs 41 lakh (about Rs 2,730 per sq ft).

```python
from ml_models import detect_anomalies, predict_cost

flags = detect_anomalies([
    {"name": "Kitchen", "metric": "room_area", "value": 10.2, "unit": "m2"},
    # ... more rooms
])
estimate = predict_cost({"area_sqft": 1500, "quality": "premium"})
```

### Model limitations

- The cost model is only as good as its training records, and the
  bundled records are synthetic. Treat predictions as early-budget
  ballparks, and swap in real completed-project history (same field
  names) before quoting a client. Location, soil, structure type,
  approvals and price escalation are not modelled.
- A linear model cannot capture step changes (for example a lift
  becoming mandatory above a certain height); predictions far
  outside the training range (about 450-5200 sq ft) extrapolate the
  straight line and should be read with care. Inputs are validated
  to broad ranges and rejected outside them.
- Anomaly flags are statistical, not judgement: a genuinely large
  hall in a set of small rooms will flag, and a wrong-but-plausible
  dimension will not. Small groups (under four values) are never
  flagged because a median/MAD from two or three points proves
  nothing. Flags say "check this", not "this is wrong".

## Library use

```python
from auditor import audit, boq_from_dxf, parse_dimensions, parse_dxf

entities = parse_dxf(dxf_text)
boq = boq_from_dxf(dxf_text)
dimensions = parse_dimensions(plan_text)
result = audit(dxf_text, plan_text)
```

`audit` returns a plain dictionary with these keys:

- `entity_counts`, `lengths`, `areas`, `texts` from the drawing
- `blocks`, `layers`, `boq_items`, `total_length`, `total_area`
- `rooms` with the canonical dimension, area and perimeter per room
- `total_room_area`, `total_room_area_m2`, `total_room_perimeter_m`
- `mismatch_flags` and the `tolerance_m` that was applied

Report renderers are available as `format_text_report(result)` and
`format_markdown_report(result)` from `auditor` or `report`.

## Project layout

| File | Responsibility |
| --- | --- |
| `auditor.py` | public facade re-exporting the core functions, plus the CLI |
| `models.py` | dataclasses for entities, dimensions, BOQ lines and flags, plus unit conversion |
| `dxf_parser.py` | group-code parsing and per-entity geometry |
| `dimensions.py` | dimension text parsing and metre-based comparison |
| `boq.py` | bill-of-quantities aggregation over a drawing |
| `audit_engine.py` | room grouping, mismatch detection and severity |
| `report.py` | plain-text and Markdown report rendering |
| `ml_models.py` | robust anomaly scoring and linear-regression cost prediction, standard library only |
| `app.py` | web server and JSON API (`/api/audit`, `/api/anomalies`, `/api/predict-cost`) |
| `test_auditor.py` | unit tests for parsing, geometry, audit rules and reports |
| `test_ml.py` | unit and endpoint tests for the anomaly and cost models |
| `test_app.py` | endpoint tests for the web server |
| `sample.dxf` | sample drawing with walls, fixtures, labels and blocks |
| `floor_plan.txt` | sample floor-plan dimensions |
| `dashboard.html` | standalone offline blueprint-style dashboard (plan, flags, editable BOQ) |

## Sample data

The bundled sample intentionally disagrees about the kitchen: the plan
says 10x11 ft and the drawing label says 10x12 ft, so the audit flags
Kitchen as a moderate mismatch. The bedroom label matches the plan at
12x10 ft and is not flagged. The drawing also contains two wall lines
totalling 22 units, a circle, a quarter arc, a closed 4x3 polyline
enclosure, two points, two door inserts and one window insert.

## Limitations

- ASCII DXF only. Binary DXF and DWG files are not read.
- Geometry is two-dimensional. Elevation and thickness codes are ignored.
- Polyline bulge values (arc segments inside a polyline) are treated as
  straight segments.
- Room dimensions come from text labels and plan notes. Closed room
  outlines in the drawing are measured as polyline enclosures in the BOQ
  but are not matched to room names.
- Areas from circles, arcs and closed polylines are summed per entity
  type, so overlapping shapes are not unioned.
- Cost predictions come from bundled synthetic training records and
  anomaly flags are statistical prompts to re-check a value; see
  "Model limitations" above.

## Production readiness

Live-wired MVP: `python3 app.py` serves the dashboard, `GET /health` returns `{"status": "ok"}`, and the dashboard calls the real local `/api/*` endpoints. Configuration uses `HOST` and `PORT` (see `.env.example`). Requests have size limits, errors are returned as JSON without tracebacks, and HTTP logs are structured JSON.

Enterprise production blockers: Binary DWG/PDF OCR, a drawing-management database, authentication/SSO, object storage and estimator rate-master integration are external setup.
