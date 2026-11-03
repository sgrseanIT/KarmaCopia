"""Fake distances from zip codes. Good enough for the proof of concept; no maps."""


def distance_miles(zip_a: str, zip_b: str) -> float | None:
    a, b = (zip_a or "").strip()[:5], (zip_b or "").strip()[:5]
    if not (a.isdigit() and b.isdigit()):
        return None
    if a == b:
        return 0.4
    diff = abs(int(a) - int(b))
    return round(min(0.8 * diff, 40.0), 1)


def distance_label(miles: float | None) -> str:
    if miles is None:
        return ""
    if miles < 0.5:
        return "< 0.5 mi"
    return f"{miles:g} mi"
