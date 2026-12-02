"""PG-016 unchanged: the reference that every candidate is scored against.

A candidate file is a Python file in this folder with:

- `SPEC`: a dict of `value_model.ModelSpec` fields to change, for example
  `{"rank_cap": 250}`, `{"scale_floor": 0.3}`, or a new `profile` (the input
  columns for each position).
- optionally `add_features(frame)`: returns the same rows with new input
  columns. It never sees the outcome. Use only information known before each
  row's draft, and use the new columns in `SPEC["profile"]`.

Run `python -m prospect_grades experiment --candidate <file>` (practice set),
then `--stage check` only for a candidate that passed the practice set.
"""

SPEC = {}
