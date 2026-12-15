"""Metrics App: starter version that proves the deployment path."""

import os
import pandas as pd
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

st.set_page_config(page_title="ARR Metrics", layout="wide")

@st.cache_data(ttl=300, show_spinner="Querying from SQL warehouse...")
def run_query(query: str) -> pd.DataFrame: 
    """Run a query as the app's service principal and return a DataFrame."""
    cfg = Config()
    with sql.connect(
        server_hostname=cfg.host.replace("https://", "").rstrip("/"),
        http_path=f"/sql/1.0/warehouses/{os.environ['DATABRICKS_WAREHOUSE_ID']}",
        credentials_provider=lambda: cfg.authenticate,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(query)
            return cursor.fetchall_arrow().to_pandas()

st.title("ARR Metrics App")
st.caption("Synthetic data. Starter version: deployment check.") 

try: 
    result = run_query(
        "SELECT current_user() AS running_as, current_timestamp() AS queried_at"
    )
    st.success("Connected to the SQL warehouse.")
    st.dataframe(result, hide_index=True)
except Exception as e:
    st.error("The query failed. Check the warehouse resource and the app logs.")
    st.exception(e)
