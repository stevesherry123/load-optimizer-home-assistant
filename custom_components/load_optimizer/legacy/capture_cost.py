"""Price observed power without retaining the supplier feed or revising old samples."""

from math import isfinite

MAX_GAP = 180


def remember_rates(instance, periods):
    """Keep only effective prices that could apply before the next sample."""
    start = instance["profile"][-1]["offset_seconds"]
    origin = instance["capture_epoch"]
    rates = []
    for period in periods:
        left = period["start"].timestamp() - origin
        right = period["end"].timestamp() - origin
        if right > start and left < start + MAX_GAP:
            rates.append([left, right, period["price_p_per_kwh"]])
    instance["capture_rates"] = rates


def advance_cost(instance):
    """Use the preceding scan's prices, splitting linear power at tariff boundaries."""
    profile = instance["profile"]
    if len(profile) == 1:
        instance["capture_pence"] = 0.0 if profile[0]["offset_seconds"] == 0 else None
        return
    total = instance.get("capture_pence")
    instance["capture_pence"] = None
    if total is None:
        return
    first, last = profile[-2:]
    a, b = first["offset_seconds"], last["offset_seconds"]
    w, z = first["power_w"], last["power_w"]
    if not 0 < b - a <= MAX_GAP or any(
        type(v) not in (float, int) or not isfinite(v) or v < 0 for v in (w, z)
    ):
        return
    cursor = a
    for begin, end, price in instance.get("capture_rates", []):
        left, right = max(begin, a), min(end, b)
        if right <= left:
            continue
        if abs(left - cursor) > 1e-6 or not isfinite(price):
            return
        mean = w + (z - w) * ((left + right) / 2 - a) / (b - a)
        total += mean * (right - left) * price / 3_600_000
        cursor = right
    if abs(cursor - b) <= 1e-6 and isfinite(total):
        instance["capture_pence"] = total
