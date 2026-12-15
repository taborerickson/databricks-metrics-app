"""ARR Metrics app: what moved ARR, and does it match the published figure?"""

import logging
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

import metrics

GOLD = "metric_app_poc.gold"
ALL_SEGMENTS = "All"
BLUE, RED, GRAY = "#257de0", "#dc3c3d", "#8a8a8a"
USD = st.column_config.NumberColumn(format="dollar")

logger = logging.getLogger(__name__)
st.set_page_config(page_title="ARR Metrics", layout="wide")


# ---------- Data access ----------

@st.cache_data(ttl=300, show_spinner="Querying the SQL warehouse...")
def run_query(query, params=None):
    """Run a query as the app's service principal and return a DataFrame."""
    cfg = Config()
    with sql.connect(
        server_hostname=cfg.host.replace("https://", "").rstrip("/"),
        http_path=f"/sql/1.0/warehouses/{os.environ['DATABRICKS_WAREHOUSE_ID']}",
        credentials_provider=lambda: cfg.authenticate,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall_arrow().to_pandas()


def load(query, params=None):
    """Run a query. On failure, log the details and show the user a short message."""
    try:
        return run_query(query, params)
    except Exception:
        logger.exception("Query failed")
        st.error("The data could not be loaded. Try again, or ask the app owner to check the logs.")
        st.stop()


MEASURES = [
    "total_arr", "total_opening_arr", "total_new_arr", "total_reactivation_arr",
    "total_expansion_arr", "total_contraction_arr", "total_churn_arr",
    "net_new_arr", "grr", "nrr",
]
MONTHLY_SQL = f"""
SELECT month, {", ".join(f"CAST(MEASURE({m}) AS DOUBLE) AS {m}" for m in MEASURES)}
FROM {GOLD}.mv_arr_metrics
WHERE :segment = '{ALL_SEGMENTS}' OR segment = :segment
GROUP BY month
ORDER BY month
"""

SEGMENTS_SQL = f"SELECT DISTINCT segment FROM {GOLD}.dim_account ORDER BY segment"

# Each account has one movement type per month, so only one of these amounts is not zero
MOVEMENT_ACCOUNTS_SQL = f"""
SELECT f.account_id, d.account_name, d.segment, d.region,
       CAST(f.opening_arr AS DOUBLE) AS opening_arr,
       CAST(f.new_arr + f.reactivation_arr + f.expansion_arr
            + f.contraction_arr + f.churn_arr AS DOUBLE) AS amount,
       CAST(f.closing_arr AS DOUBLE) AS closing_arr
FROM {GOLD}.fact_arr_monthly f
JOIN {GOLD}.dim_account d ON d.account_id = f.account_id
WHERE f.month = CAST(:month AS DATE)
  AND f.movement_type = :movement
  AND (:segment = '{ALL_SEGMENTS}' OR d.segment = :segment)
ORDER BY amount DESC
"""

RECONCILIATION_SQL = f"""
SELECT month,
       CAST(calculated_arr AS DOUBLE) AS calculated_arr,
       CAST(published_arr AS DOUBLE) AS published_arr,
       CAST(variance AS DOUBLE) AS variance,
       CAST(100 * variance_pct AS DOUBLE) AS variance_pct,
       check_status, variance_cause
FROM {GOLD}.vw_arr_reconciliation
ORDER BY month DESC
"""

TRIAL_ACCOUNTS_SQL = f"""
SELECT f.account_id, d.account_name, d.segment, d.region,
       CAST(f.trial_arr AS DOUBLE) AS trial_arr
FROM {GOLD}.fact_arr_monthly f
JOIN {GOLD}.dim_account d ON d.account_id = f.account_id
WHERE f.month = CAST(:month AS DATE) AND f.trial_arr > 0
ORDER BY trial_arr DESC
"""

DEFINITIONS_SQL = f"DESCRIBE TABLE {GOLD}.mv_arr_metrics"
METRIC_NAMES = {
    "total_arr": "ARR",
    "total_opening_arr": "Opening ARR",
    "total_new_arr": "New",
    "total_reactivation_arr": "Reactivation",
    "total_expansion_arr": "Expansion",
    "total_contraction_arr": "Contraction",
    "total_churn_arr": "Churn",
    "net_new_arr": "Net new ARR",
    "grr": "GRR",
    "nrr": "NRR",
    "total_trial_arr": "Trial ARR",
}


# ---------- Display helpers ----------

def month_name(month):
    return f"{month:%B %Y}"


def plain(text):
    """Escape dollar signs, which Streamlit would otherwise read as math."""
    return text.replace("$", r"\$")


def show_total_check(amounts, expected, label):
    """Confirm that the listed accounts add up to the total above them."""
    total = amounts.sum()
    if metrics.within_tolerance(total, expected):
        st.caption(plain(f"✅ Accounts listed: {len(amounts)}. Total: {metrics.format_usd(total)}, matching {label}."))
    else:
        st.warning(plain(
            f"The accounts add up to {metrics.format_usd(total)}, "
            f"but {label} is {metrics.format_usd(expected)}."
        ))


def bridge_chart(row):
    steps = metrics.bridge_steps(row)
    amounts = [row["total_opening_arr"], *(amount for _, amount in steps), row["total_arr"]]
    levels = [row["total_opening_arr"]]
    for _, amount in steps:
        levels.append(levels[-1] + amount)
    padding = (max(levels) - min(levels)) * 0.25 or max(levels) * 0.05 or 1

    fig = go.Figure(go.Waterfall(
        x=["Opening ARR", *(name for name, _ in steps), "Closing ARR"],
        y=amounts,
        measure=["absolute", *["relative"] * len(steps), "total"],
        text=[metrics.format_usd(a, signed=0 < i < len(amounts) - 1) for i, a in enumerate(amounts)],
        textposition="outside",
        hovertemplate="%{x}: %{text}<extra></extra>",
        increasing_marker_color=BLUE,
        decreasing_marker_color=RED,
        totals_marker_color=GRAY,
        connector_line_color=GRAY,
        connector_line_width=1,
    ))
    fig.update_yaxes(
        range=[max(0, min(levels) - padding), max(levels) + padding],
        tickprefix="$", tickformat="~s",
    )
    fig.update_layout(height=380, margin=dict(t=20, b=20), showlegend=False)
    return fig


def trend_chart(monthly, selected):
    fig = go.Figure(go.Scatter(
        x=monthly["month"], y=monthly["total_arr"], mode="lines",
        line=dict(color=BLUE, width=2),
        hovertemplate="%{x|%B %Y}: $%{y:,.0f}<extra></extra>",
    ))
    fig.add_scatter(
        x=[selected["month"]], y=[selected["total_arr"]], mode="markers",
        marker=dict(color=BLUE, size=11), hoverinfo="skip",
    )
    fig.update_yaxes(rangemode="tozero", tickprefix="$", tickformat="~s")
    fig.update_layout(height=380, margin=dict(t=20, b=20), showlegend=False, hovermode="x")
    return fig


# ---------- Tabs ----------

def show_overview(reconciliation, definitions):
    segments = [ALL_SEGMENTS, *load(SEGMENTS_SQL)["segment"]]
    month_filter, segment_filter, _ = st.columns([1, 1, 2])
    segment = segment_filter.selectbox("Segment", segments)
    monthly = load(MONTHLY_SQL, {"segment": segment})
    month = month_filter.selectbox("Month", list(monthly["month"])[::-1], format_func=month_name)
    row = monthly[monthly["month"] == month].iloc[0].to_dict()
    is_first_month = month == monthly["month"].min()

    if is_first_month:
        st.info("This is the first month of data, so there are no movements to show.")
    else:
        st.subheader(plain(metrics.summarize_month(row, month_name(month))))

    change = None if is_first_month else metrics.arr_change_pct(row)
    arr, net_new, grr, nrr = st.columns(4)
    arr.metric("ARR", metrics.format_usd(row["total_arr"]),
               None if change is None else f"{change:+.1%} vs last month",
               help=definitions.get("total_arr"))
    net_new.metric("Net new ARR", "N/A" if is_first_month else metrics.format_usd(row["net_new_arr"], signed=True),
                   help=definitions.get("net_new_arr"))
    grr.metric("GRR", metrics.format_pct(row["grr"]), help=definitions.get("grr"))
    nrr.metric("NRR", metrics.format_pct(row["nrr"]), help=definitions.get("nrr"))

    check = reconciliation[reconciliation["month"] == month].iloc[0]
    if check["check_status"] == "Pass":
        st.caption("✅ Company ARR for this month matches the published figure.")
    else:
        st.warning(plain(
            f"Company ARR for this month does not match the published figure. "
            f"Variance: {metrics.format_usd(check['variance'], signed=True)}. "
            f"Cause: {check['variance_cause']}. See the Metric Trust tab."
        ))

    bridge, trend = st.columns(2)
    with bridge:
        st.markdown("**What moved ARR**")
        if is_first_month:
            st.caption("The bridge starts in the second month.")
        else:
            st.plotly_chart(bridge_chart(row), width="stretch", key="bridge")
            if metrics.bridge_balances(row):
                st.caption("✅ Opening ARR plus all movements equals closing ARR. "
                           "The axis may not start at zero, so that small movements are visible.")
            else:
                st.error("Opening ARR plus all movements does not equal closing ARR.")
    with trend:
        st.markdown("**ARR by month**")
        st.plotly_chart(trend_chart(monthly, row), width="stretch", key="trend")

    if not is_first_month:
        show_movement_accounts(row, month, segment)

    with st.expander("Monthly data"):
        table = monthly.sort_values("month", ascending=False)
        table[["grr", "nrr"]] = 100 * table[["grr", "nrr"]]
        st.dataframe(
            table.rename(columns=METRIC_NAMES), hide_index=True,
            column_config={
                "month": st.column_config.DateColumn("Month", format="MMM YYYY"),
                **{METRIC_NAMES[m]: USD for m in MEASURES if m not in ("grr", "nrr")},
                "GRR": st.column_config.NumberColumn(format="%.1f%%"),
                "NRR": st.column_config.NumberColumn(format="%.1f%%"),
            },
        )


def show_movement_accounts(row, month, segment):
    st.markdown("**Accounts behind a movement**")
    options = [name for name, amount in metrics.bridge_steps(row) if amount]
    if not options:
        st.caption("No accounts moved this month.")
        return
    movement = st.selectbox(
        "Movement", options, index=options.index(metrics.largest_movement(row)[0]),
        key=f"movement_{month}_{segment}",
    )
    accounts = load(MOVEMENT_ACCOUNTS_SQL, {
        "month": month.isoformat(), "movement": movement, "segment": segment,
    })
    st.dataframe(
        accounts.rename(columns={
            "account_id": "Account", "account_name": "Name", "segment": "Segment", "region": "Region",
            "opening_arr": "Opening ARR", "amount": movement, "closing_arr": "Closing ARR",
        }),
        hide_index=True,
        column_config={"Opening ARR": USD, movement: USD, "Closing ARR": USD},
    )
    show_total_check(accounts["amount"], row[metrics.MOVEMENTS[movement][0]], f"{movement} in the bridge")


def show_trust(reconciliation, definitions):
    failed = reconciliation[reconciliation["check_status"] != "Pass"]
    st.subheader(f"{len(reconciliation) - len(failed)} of {len(reconciliation)} months match the published figure")
    st.caption(plain(
        "Company totals only, because published ARR is not available by segment. "
        f"A month passes when the difference is {metrics.TOLERANCE:.2f} USD or less."
    ))

    if failed.empty:
        st.success("Every month matches.")
    else:
        month = st.selectbox("Failed month", list(failed["month"]), format_func=month_name)
        show_variance(failed[failed["month"] == month].iloc[0])

    st.markdown("**All months**")
    table = reconciliation.assign(
        check_status=reconciliation["check_status"].map({"Pass": "✅ Pass"}).fillna("❌ Fail")
    )
    st.dataframe(
        table.rename(columns={
            "calculated_arr": "Calculated ARR", "published_arr": "Published ARR", "variance": "Variance",
            "variance_pct": "Variance %", "check_status": "Result", "variance_cause": "Cause",
        }),
        hide_index=True,
        column_config={
            "month": st.column_config.DateColumn("Month", format="MMM YYYY"),
            "Calculated ARR": USD, "Published ARR": USD, "Variance": USD,
            "Variance %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )

    st.markdown("**Metric definitions**")
    st.caption("Read from the metric view, so they always match the calculation in use.")
    st.dataframe(
        pd.DataFrame([
            {"Metric": name, "Definition": definitions.get(column) or "Not available"}
            for column, name in METRIC_NAMES.items()
        ]),
        hide_index=True,
    )


def show_variance(check):
    calculated, published, variance = st.columns(3)
    calculated.metric("Calculated ARR", metrics.format_usd(check["calculated_arr"]))
    published.metric("Published ARR", metrics.format_usd(check["published_arr"]))
    variance.metric("Variance", metrics.format_usd(check["variance"], signed=True))

    if check["variance_cause"] != "Trials included":
        st.warning("The cause of this variance is not known. It needs to be investigated.")
        return
    st.markdown("**Cause: trial subscriptions were included in the published figure**")
    accounts = load(TRIAL_ACCOUNTS_SQL, {"month": check["month"].isoformat()})
    st.dataframe(
        accounts.rename(columns={
            "account_id": "Account", "account_name": "Name", "segment": "Segment",
            "region": "Region", "trial_arr": "Trial ARR",
        }),
        hide_index=True, column_config={"Trial ARR": USD},
    )
    show_total_check(accounts["trial_arr"], check["variance"], "the variance")


# ---------- Page ----------

st.title("ARR Metrics")
st.caption("Synthetic data, all amounts in USD. The September 2026 variance is a planted test case.")

reconciliation = load(RECONCILIATION_SQL)
definitions = dict(load(DEFINITIONS_SQL)[["col_name", "comment"]].itertuples(index=False))

overview_tab, trust_tab = st.tabs(["ARR Overview", "Metric Trust"])
with overview_tab:
    show_overview(reconciliation, definitions)
with trust_tab:
    show_trust(reconciliation, definitions)"""ARR Metrics app: what moved ARR, and does it match the published figure?"""

import logging
import os

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

import metrics

GOLD = "metric_app_poc.gold"
ALL_SEGMENTS = "All"
BLUE, RED, GRAY = "#257de0", "#dc3c3d", "#8a8a8a"
USD = st.column_config.NumberColumn(format="dollar")

logger = logging.getLogger(__name__)
st.set_page_config(page_title="ARR Metrics", layout="wide")


# ---------- Data access ----------

@st.cache_data(ttl=300, show_spinner="Querying the SQL warehouse...")
def run_query(query, params=None):
    """Run a query as the app's service principal and return a DataFrame."""
    cfg = Config()
    with sql.connect(
        server_hostname=cfg.host.replace("https://", "").rstrip("/"),
        http_path=f"/sql/1.0/warehouses/{os.environ['DATABRICKS_WAREHOUSE_ID']}",
        credentials_provider=lambda: cfg.authenticate,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall_arrow().to_pandas()


def load(query, params=None):
    """Run a query. On failure, log the details and show the user a short message."""
    try:
        return run_query(query, params)
    except Exception:
        logger.exception("Query failed")
        st.error("The data could not be loaded. Try again, or ask the app owner to check the logs.")
        st.stop()


MEASURES = [
    "total_arr", "total_opening_arr", "total_new_arr", "total_reactivation_arr",
    "total_expansion_arr", "total_contraction_arr", "total_churn_arr",
    "net_new_arr", "grr", "nrr",
]
MONTHLY_SQL = f"""
SELECT month, {", ".join(f"CAST(MEASURE({m}) AS DOUBLE) AS {m}" for m in MEASURES)}
FROM {GOLD}.mv_arr_metrics
WHERE :segment = '{ALL_SEGMENTS}' OR segment = :segment
GROUP BY month
ORDER BY month
"""

SEGMENTS_SQL = f"SELECT DISTINCT segment FROM {GOLD}.dim_account ORDER BY segment"

# Each account has one movement type per month, so only one of these amounts is not zero
MOVEMENT_ACCOUNTS_SQL = f"""
SELECT f.account_id, d.account_name, d.segment, d.region,
       CAST(f.opening_arr AS DOUBLE) AS opening_arr,
       CAST(f.new_arr + f.reactivation_arr + f.expansion_arr
            + f.contraction_arr + f.churn_arr AS DOUBLE) AS amount,
       CAST(f.closing_arr AS DOUBLE) AS closing_arr
FROM {GOLD}.fact_arr_monthly f
JOIN {GOLD}.dim_account d ON d.account_id = f.account_id
WHERE f.month = CAST(:month AS DATE)
  AND f.movement_type = :movement
  AND (:segment = '{ALL_SEGMENTS}' OR d.segment = :segment)
ORDER BY amount DESC
"""

RECONCILIATION_SQL = f"""
SELECT month,
       CAST(calculated_arr AS DOUBLE) AS calculated_arr,
       CAST(published_arr AS DOUBLE) AS published_arr,
       CAST(variance AS DOUBLE) AS variance,
       CAST(100 * variance_pct AS DOUBLE) AS variance_pct,
       check_status, variance_cause
FROM {GOLD}.vw_arr_reconciliation
ORDER BY month DESC
"""

TRIAL_ACCOUNTS_SQL = f"""
SELECT f.account_id, d.account_name, d.segment, d.region,
       CAST(f.trial_arr AS DOUBLE) AS trial_arr
FROM {GOLD}.fact_arr_monthly f
JOIN {GOLD}.dim_account d ON d.account_id = f.account_id
WHERE f.month = CAST(:month AS DATE) AND f.trial_arr > 0
ORDER BY trial_arr DESC
"""

DEFINITIONS_SQL = f"DESCRIBE TABLE {GOLD}.mv_arr_metrics"
METRIC_NAMES = {
    "total_arr": "ARR",
    "total_opening_arr": "Opening ARR",
    "total_new_arr": "New",
    "total_reactivation_arr": "Reactivation",
    "total_expansion_arr": "Expansion",
    "total_contraction_arr": "Contraction",
    "total_churn_arr": "Churn",
    "net_new_arr": "Net new ARR",
    "grr": "GRR",
    "nrr": "NRR",
    "total_trial_arr": "Trial ARR",
}


# ---------- Display helpers ----------

def month_name(month):
    return f"{month:%B %Y}"


def plain(text):
    """Escape dollar signs, which Streamlit would otherwise read as math."""
    return text.replace("$", r"\$")


def show_total_check(amounts, expected, label):
    """Confirm that the listed accounts add up to the total above them."""
    total = amounts.sum()
    if metrics.within_tolerance(total, expected):
        st.caption(plain(f"✅ Accounts listed: {len(amounts)}. Total: {metrics.format_usd(total)}, matching {label}."))
    else:
        st.warning(plain(
            f"The accounts add up to {metrics.format_usd(total)}, "
            f"but {label} is {metrics.format_usd(expected)}."
        ))


def bridge_chart(row):
    steps = metrics.bridge_steps(row)
    amounts = [row["total_opening_arr"], *(amount for _, amount in steps), row["total_arr"]]
    levels = [row["total_opening_arr"]]
    for _, amount in steps:
        levels.append(levels[-1] + amount)
    padding = (max(levels) - min(levels)) * 0.25 or max(levels) * 0.05 or 1

    fig = go.Figure(go.Waterfall(
        x=["Opening ARR", *(name for name, _ in steps), "Closing ARR"],
        y=amounts,
        measure=["absolute", *["relative"] * len(steps), "total"],
        text=[metrics.format_usd(a, signed=0 < i < len(amounts) - 1) for i, a in enumerate(amounts)],
        textposition="outside",
        hovertemplate="%{x}: %{text}<extra></extra>",
        increasing_marker_color=BLUE,
        decreasing_marker_color=RED,
        totals_marker_color=GRAY,
        connector_line_color=GRAY,
        connector_line_width=1,
    ))
    fig.update_yaxes(
        range=[max(0, min(levels) - padding), max(levels) + padding],
        tickprefix="$", tickformat="~s",
    )
    fig.update_layout(height=380, margin=dict(t=20, b=20), showlegend=False)
    return fig


def trend_chart(monthly, selected):
    fig = go.Figure(go.Scatter(
        x=monthly["month"], y=monthly["total_arr"], mode="lines",
        line=dict(color=BLUE, width=2),
        hovertemplate="%{x|%B %Y}: $%{y:,.0f}<extra></extra>",
    ))
    fig.add_scatter(
        x=[selected["month"]], y=[selected["total_arr"]], mode="markers",
        marker=dict(color=BLUE, size=11), hoverinfo="skip",
    )
    fig.update_yaxes(rangemode="tozero", tickprefix="$", tickformat="~s")
    fig.update_layout(height=380, margin=dict(t=20, b=20), showlegend=False, hovermode="x")
    return fig


# ---------- Tabs ----------

def show_overview(reconciliation, definitions):
    segments = [ALL_SEGMENTS, *load(SEGMENTS_SQL)["segment"]]
    month_filter, segment_filter, _ = st.columns([1, 1, 2])
    segment = segment_filter.selectbox("Segment", segments)
    monthly = load(MONTHLY_SQL, {"segment": segment})
    month = month_filter.selectbox("Month", list(monthly["month"])[::-1], format_func=month_name)
    row = monthly[monthly["month"] == month].iloc[0].to_dict()
    is_first_month = month == monthly["month"].min()

    if is_first_month:
        st.info("This is the first month of data, so there are no movements to show.")
    else:
        st.subheader(plain(metrics.summarize_month(row, month_name(month))))

    change = None if is_first_month else metrics.arr_change_pct(row)
    arr, net_new, grr, nrr = st.columns(4)
    arr.metric("ARR", metrics.format_usd(row["total_arr"]),
               None if change is None else f"{change:+.1%} vs last month",
               help=definitions.get("total_arr"))
    net_new.metric("Net new ARR", "N/A" if is_first_month else metrics.format_usd(row["net_new_arr"], signed=True),
                   help=definitions.get("net_new_arr"))
    grr.metric("GRR", metrics.format_pct(row["grr"]), help=definitions.get("grr"))
    nrr.metric("NRR", metrics.format_pct(row["nrr"]), help=definitions.get("nrr"))

    check = reconciliation[reconciliation["month"] == month].iloc[0]
    if check["check_status"] == "Pass":
        st.caption("✅ Company ARR for this month matches the published figure.")
    else:
        st.warning(plain(
            f"Company ARR for this month does not match the published figure. "
            f"Variance: {metrics.format_usd(check['variance'], signed=True)}. "
            f"Cause: {check['variance_cause']}. See the Metric Trust tab."
        ))

    bridge, trend = st.columns(2)
    with bridge:
        st.markdown("**What moved ARR**")
        if is_first_month:
            st.caption("The bridge starts in the second month.")
        else:
            st.plotly_chart(bridge_chart(row), width="stretch", key="bridge")
            if metrics.bridge_balances(row):
                st.caption("✅ Opening ARR plus all movements equals closing ARR. "
                           "The axis may not start at zero, so that small movements are visible.")
            else:
                st.error("Opening ARR plus all movements does not equal closing ARR.")
    with trend:
        st.markdown("**ARR by month**")
        st.plotly_chart(trend_chart(monthly, row), width="stretch", key="trend")

    if not is_first_month:
        show_movement_accounts(row, month, segment)

    with st.expander("Monthly data"):
        table = monthly.sort_values("month", ascending=False)
        table[["grr", "nrr"]] = 100 * table[["grr", "nrr"]]
        st.dataframe(
            table.rename(columns=METRIC_NAMES), hide_index=True,
            column_config={
                "month": st.column_config.DateColumn("Month", format="MMM YYYY"),
                **{METRIC_NAMES[m]: USD for m in MEASURES if m not in ("grr", "nrr")},
                "GRR": st.column_config.NumberColumn(format="%.1f%%"),
                "NRR": st.column_config.NumberColumn(format="%.1f%%"),
            },
        )


def show_movement_accounts(row, month, segment):
    st.markdown("**Accounts behind a movement**")
    options = [name for name, amount in metrics.bridge_steps(row) if amount]
    if not options:
        st.caption("No accounts moved this month.")
        return
    movement = st.selectbox(
        "Movement", options, index=options.index(metrics.largest_movement(row)[0]),
        key=f"movement_{month}_{segment}",
    )
    accounts = load(MOVEMENT_ACCOUNTS_SQL, {
        "month": month.isoformat(), "movement": movement, "segment": segment,
    })
    st.dataframe(
        accounts.rename(columns={
            "account_id": "Account", "account_name": "Name", "segment": "Segment", "region": "Region",
            "opening_arr": "Opening ARR", "amount": movement, "closing_arr": "Closing ARR",
        }),
        hide_index=True,
        column_config={"Opening ARR": USD, movement: USD, "Closing ARR": USD},
    )
    show_total_check(accounts["amount"], row[metrics.MOVEMENTS[movement][0]], f"{movement} in the bridge")


def show_trust(reconciliation, definitions):
    failed = reconciliation[reconciliation["check_status"] != "Pass"]
    st.subheader(f"{len(reconciliation) - len(failed)} of {len(reconciliation)} months match the published figure")
    st.caption(plain(
        "Company totals only, because published ARR is not available by segment. "
        f"A month passes when the difference is {metrics.TOLERANCE:.2f} USD or less."
    ))

    if failed.empty:
        st.success("Every month matches.")
    else:
        month = st.selectbox("Failed month", list(failed["month"]), format_func=month_name)
        show_variance(failed[failed["month"] == month].iloc[0])

    st.markdown("**All months**")
    table = reconciliation.assign(
        check_status=reconciliation["check_status"].map({"Pass": "✅ Pass"}).fillna("❌ Fail")
    )
    st.dataframe(
        table.rename(columns={
            "calculated_arr": "Calculated ARR", "published_arr": "Published ARR", "variance": "Variance",
            "variance_pct": "Variance %", "check_status": "Result", "variance_cause": "Cause",
        }),
        hide_index=True,
        column_config={
            "month": st.column_config.DateColumn("Month", format="MMM YYYY"),
            "Calculated ARR": USD, "Published ARR": USD, "Variance": USD,
            "Variance %": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )

    st.markdown("**Metric definitions**")
    st.caption("Read from the metric view, so they always match the calculation in use.")
    st.dataframe(
        pd.DataFrame([
            {"Metric": name, "Definition": definitions.get(column) or "Not available"}
            for column, name in METRIC_NAMES.items()
        ]),
        hide_index=True,
    )


def show_variance(check):
    calculated, published, variance = st.columns(3)
    calculated.metric("Calculated ARR", metrics.format_usd(check["calculated_arr"]))
    published.metric("Published ARR", metrics.format_usd(check["published_arr"]))
    variance.metric("Variance", metrics.format_usd(check["variance"], signed=True))

    if check["variance_cause"] != "Trials included":
        st.warning("The cause of this variance is not known. It needs to be investigated.")
        return
    st.markdown("**Cause: trial subscriptions were included in the published figure**")
    accounts = load(TRIAL_ACCOUNTS_SQL, {"month": check["month"].isoformat()})
    st.dataframe(
        accounts.rename(columns={
            "account_id": "Account", "account_name": "Name", "segment": "Segment",
            "region": "Region", "trial_arr": "Trial ARR",
        }),
        hide_index=True, column_config={"Trial ARR": USD},
    )
    show_total_check(accounts["trial_arr"], check["variance"], "the variance")


# ---------- Page ----------

st.title("ARR Metrics")
st.caption("Synthetic data, all amounts in USD. The September 2026 variance is a planted test case.")

reconciliation = load(RECONCILIATION_SQL)
definitions = dict(load(DEFINITIONS_SQL)[["col_name", "comment"]].itertuples(index=False))

overview_tab, trust_tab = st.tabs(["ARR Overview", "Metric Trust"])
with overview_tab:
    show_overview(reconciliation, definitions)
with trust_tab:
    show_trust(reconciliation, definitions)
