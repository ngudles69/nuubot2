# GridSim Research Notes

This folder is the GridSim research workspace. It holds editable templates,
bot folders, sweep configs, sweep result databases, and generated run evidence.

## Sweep Evidence

- Sweep configs live in `workspace/research/gridsim/sweeps/`.
- Generated sweeprun folders live in `workspace/research/gridsim/sweepruns/`.
- Sweep status and compact result summaries live in
  `workspace/research/gridsim/sweeps.db`.
- Named date ranges are first-class sweep dimensions. `daterange.py` owns
  name-to-start/end resolution; sweeps should reference names when possible so
  result tables can be sliced by `date_range_name`.
- Sweep summary facts are stored as fixed columns in `sweeprun_result` and
  `sweeprun_executor_result`. Variable strategy configuration lives in
  `signaler_config_json`, `executor_config_json`, and `risk_config_json`.
- To understand why a sweep exists, what parameters it varied, and what the
  current result summary says, read
  `workspace/research/gridsim/sweeps/AGENTS.md`.

## Analysis Loop

Sweep result storage should support both human visual exploration and
LLM-driven research loops. The intended loop is:

```text
query results -> identify patterns/hotspots -> propose remix sweep ->
run sweep -> query again
```

Do not design result storage only for fixed reports. Preserve rich JSON
artifacts, but make fields discoverable and queryable enough that an LLM can
inspect parameters, metrics, tags, regimes, custom signalers, custom
executors, and arbitrary parameter combinations to suggest the next useful
sweep.

Focused botrun analysis uses `research.gridsim.botrun_analysis` to generate a
trimmed JSON/HTML report for one executor lifecycle. The run-local `botruns`
table owns review fields such as `failure_category`, `failure_reason`,
`failure_description`, `wrong_assumption`, and `what_could_be_done`. See
`wiki/research/gridsim/botrun_analysis.md` before changing these columns or
adding new failure categories.

## Quick Commands

```bash
./gridsim.sh sweep list
./gridsim.sh sweep summary 1 --limit 12
./gridsim.sh sweep summary 1 --executor 1 --limit 12
```

Use `--executor 1` when comparing the primary executor without any mirror or
opposite-side executor.
