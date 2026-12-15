"""Calculations and text for the app. No Databricks or Streamlit code, so it can be tested alone."""

TOLERANCE = 1.00  # USD, from the design document

# Display name -> (metric view measure, direction of its effect on ARR)
MOVEMENTS = {
    "New": ("total_new_arr", 1),
    "Reactivation": ("total_reactivation_arr", 1),
    "Expansion": ("total_expansion_arr", 1),
    "Contraction": ("total_contraction_arr", -1),
    "Churn": ("total_churn_arr", -1),
}

def is_missing(value):
    """True for None and for NaN, which is the only value not equal to itself."""
    return value is None or value != value


def format_usd(value, signed=False):
    if is_missing(value):
        return "N/A"
    sign = "-" if value < 0 else "+" if signed and value > 0 else ""
    return f"{sign}${abs(value):,.0f}"


def format_pct(value):
    return "N/A" if is_missing(value) else f"{value:.1%}"


def bridge_steps(row):
    """Return (movement, signed amount) pairs in display order."""
    return [(name, sign * row[column]) for name, (column, sign) in MOVEMENTS.items()]


def within_tolerance(actual, expected):
    return abs(actual - expected) <= TOLERANCE


def bridge_balances(row):
    """Opening ARR plus all movements must equal closing ARR."""
    total = row["total_opening_arr"] + sum(amount for _, amount in bridge_steps(row))
    return within_tolerance(total, row["total_arr"])


def arr_change_pct(row):
    """Net new ARR as a share of opening ARR, or None when it cannot be calculated."""
    if not row["total_opening_arr"]:
        return None
    return row["net_new_arr"] / row["total_opening_arr"]


def largest_movement(row):
    """Return the movement with the largest amount, or None when nothing moved."""
    name, amount = max(bridge_steps(row), key=lambda step: abs(step[1]))
    return (name, amount) if amount else None


def summarize_month(row, month_name):
    """One sentence: how ARR changed and what moved it most."""
    driver = largest_movement(row)
    if driver is None:
        return f"ARR did not change in {month_name}."
    name, amount = driver
    net = row["net_new_arr"]
    if net == 0:
        change = f"ARR ended {month_name} where it started"
    else:
        change = f"ARR {'rose' if net > 0 else 'fell'} by {format_usd(abs(net))} in {month_name}"
    return f"{change}. The largest movement was {name} ({format_usd(amount, signed=True)})."
