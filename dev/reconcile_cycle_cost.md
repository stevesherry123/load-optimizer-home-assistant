# Reprice one captured cycle

Run from the repository root:

```sh
python3 dev/reconcile_cycle_cost.py evidence.json --csv intervals.csv
```

The input JSON has three keys:

- `capture`: `start` (the power capture timestamp, with UTC offset), `samples` (a list of `[elapsed_seconds, watts]` pairs beginning at zero), and optional `energy_sensor_delta_kwh`.
- `quote`: the saved `recommendation_quote`, including `estimated_cost_pence` and any `tariff_evidence.periods` entries. The quote's displayed interval list may be truncated.
- `rates`: contracted intervals with offset-aware `start` and `end`, and VAT-inclusive `price_p_per_kwh`. Multiply Octopus's pounds-per-kWh rates by 100 before passing them in.

The command prints JSON and can create a CSV. It retains negative rates, splits linear power segments at tariff boundaries, and rejects incomplete or overlapping tariff coverage and power gaps longer than three minutes. The reconstructed cost applies only to the observed capture. The optional counter-scaled estimate assumes the plug counter difference follows the same time allocation as the captured profile.

Add `--receipt` for a Markdown summary you can read or share. It compares
electricity costs when the saved quote includes
`tariff_evidence.energy_cost_pence`. This keeps consumables, water and wear
from being counted as electricity savings or overruns.
