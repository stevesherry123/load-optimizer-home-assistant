"""Reprice one captured wash against actual tariff intervals without changing HA."""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("Timestamps must include a UTC offset")
    return parsed.timestamp()


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Measurements and rates must be finite numbers")
    return value


def reconcile(data, max_gap_seconds=180):
    """Integrate linear power segments over contiguous tariff coverage."""
    capture = data["capture"]
    start = timestamp(capture["start"])
    samples = [(number(offset), number(power)) for offset, power in capture["samples"]]
    if len(samples) < 2 or samples[0][0] != 0 or any(power < 0 for _, power in samples):
        raise ValueError("Need at least two nonnegative power samples beginning at offset zero")
    if any(not 0 < end - begin <= max_gap_seconds
           for (begin, _), (end, _) in zip(samples, samples[1:])):
        raise ValueError("Power samples are out of order, duplicated or exceed the maximum gap")
    finish = start + samples[-1][0]
    quote = data["quote"]
    quoted_cost = number(quote["estimated_cost_pence"])
    quoted_rows = {}
    for period in quote.get("tariff_evidence", {}).get("periods", []):
        key = timestamp(period["start"])
        if key in quoted_rows:
            raise ValueError("Duplicate quoted tariff period")
        quoted_rows[key] = period

    rows = []
    cursor = start
    periods = sorted((timestamp(p["start"]), timestamp(p["end"]), number(p["price_p_per_kwh"]))
                     for p in data["rates"])
    for begin, end, rate in periods:
        if begin >= end:
            raise ValueError("Tariff periods must have positive duration")
        if end <= start or begin >= finish:
            continue
        lower, upper = max(begin, start), min(end, finish)
        if abs(lower - cursor) > 1e-6:
            raise ValueError("Tariff coverage has a gap or overlap during capture")
        kwh = 0.0
        for (t, w), (u, z) in zip(samples, samples[1:]):
            left, right = max(lower - start, t), min(upper - start, u)
            if right > left:
                average = w + (z - w) * ((left + right) / 2 - t) / (u - t)
                kwh += average * (right - left) / 3_600_000
        saved = quoted_rows.get(begin)
        rows.append({
            "start": datetime.fromtimestamp(begin, timezone.utc).isoformat(),
            "end": datetime.fromtimestamp(end, timezone.utc).isoformat(),
            "price_p_per_kwh": rate,
            "quoted_kwh": number(saved["energy_kwh"]) if saved else None,
            "quoted_price_p_per_kwh": number(saved["price_p_per_kwh"]) if saved else None,
            "captured_kwh": kwh,
            "captured_cost_pence": kwh * rate,
        })
        cursor = upper
    if not rows or abs(cursor - finish) > 1e-6:
        raise ValueError("Tariff coverage ends before the power capture")
    kwh = math.fsum(row["captured_kwh"] for row in rows)
    cost = math.fsum(row["captured_cost_pence"] for row in rows)
    counter = capture.get("energy_sensor_delta_kwh")
    if counter is not None and number(counter) < 0:
        raise ValueError("Plug counter delta must be nonnegative")
    return {
        "quoted_cost_pence": quoted_cost,
        "captured_kwh": kwh,
        "captured_cost_pence": cost,
        "difference_from_quote_pence": cost - quoted_cost,
        "counter_delta_kwh": counter,
        "counter_scaled_cost_pence": cost * counter / kwh if counter is not None and kwh else None,
        "periods": rows,
    }


def format_receipt(report, quote):
    """Compare electricity costs only when the saved quote supplies a breakdown."""
    lines = [
        "# Cycle electricity cost",
        "",
        f"- Saved quote total: {report['quoted_cost_pence']:.2f}p",
        f"- Reconstructed electricity cost: {report['captured_cost_pence']:.2f}p",
        f"- Energy from plug power: {report['captured_kwh']:.4f} kWh",
    ]
    quoted_electricity = quote.get("tariff_evidence", {}).get("energy_cost_pence")
    if quoted_electricity is not None:
        quoted_electricity = number(quoted_electricity)
        difference = round(report["captured_cost_pence"], 2) - round(quoted_electricity, 2)
        lines.extend([f"- Quoted electricity cost: {quoted_electricity:.2f}p",
                      f"- Difference in electricity cost: {difference:+.2f}p"])
    else:
        lines.append("- The saved quote does not identify its electricity component.")
    if report["counter_delta_kwh"] is not None:
        lines.append(f"- Energy counter cross-check: {report['counter_delta_kwh']:.4f} kWh")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON with capture, quote and rates")
    parser.add_argument("--csv", type=Path, help="Write half-hour detail to a new file")
    parser.add_argument("--receipt", action="store_true", help="Print a Markdown cost receipt instead of JSON")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text())
        report = reconcile(data)
        output_text = (format_receipt(report, data["quote"]) if args.receipt
                       else json.dumps(report, indent=2, allow_nan=False))
        if args.csv:
            with args.csv.open("x", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=report["periods"][0])
                writer.writeheader()
                writer.writerows(report["periods"])
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
        parser.exit(1, f"Cannot reconcile cycle: {error}\n")
    print(output_text)


if __name__ == "__main__":
    main()
