"""Show EFSA monitoring samples at the food-group level."""

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd
import streamlit as st

from recall_ui import render_pesticide_recalls


SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "curated" / "pesticide_monitoring_2024.json"
EFSA_DASHBOARD = "https://multimedia.efsa.europa.eu/pesticides-report-2024/"
EFSA_REPORT = "https://doi.org/10.2903/j.efsa.2026.10054"
# Exact food-code mappings avoid attributing raw-commodity results to prepared products.
CODES_BY_FOOD_GROUP = {
    "Aubergines": ("20053",),
    "Bananas": ("13005",),
    "Broccoli": ("20057",),
    "Chicken eggs": ("22000",),
    "Grapefruits": ("13040", "13179", "13180"),
    "Melons": ("13026", "13742"),
    "Sweet/bell peppers": ("20041", "20085", "20087", "20168"),
    "Table grapes": ("13044", "13045", "13112"),
    "Virgin olive oil": ("17270",),
    "Wheat": ("9010", "9060"),
}
FOOD_GROUP_BY_CODE = {
    code: group for group, codes in CODES_BY_FOOD_GROUP.items() for code in codes
}


@lru_cache(maxsize=1)
def monitoring_snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def render_pesticide_monitoring(rows: list[dict], has_swaps: bool) -> None:
    with st.expander("Pesticide monitoring"):
        monitoring = monitoring_snapshot()
        groups = list(monitoring)
        matched = list(dict.fromkeys(
            FOOD_GROUP_BY_CODE[row["food_code"]] for row in rows
            if row.get("food_code") in FOOD_GROUP_BY_CODE
        ))
        st.caption(
            "EFSA · EU-coordinated monitoring programme · Samples collected in 2024. "
            "These measurements describe food groups. Individual products and batches need their own tests."
        )
        if matched:
            scope = "Recipe with swaps" if has_swaps else "Current recipe"
            st.caption(f"{scope} · Matched food groups: {', '.join(matched)}.")
        else:
            st.caption("No food groups in this recipe match the monitoring data. You can still browse all groups.")

        selected = st.selectbox("Monitored food group", groups,
                                index=groups.index(matched[0]) if matched else None,
                                placeholder="Choose a food group")
        if selected:
            record = monitoring[selected]
            samples = record["samples"]
            above = record["above_mrl"]
            non_compliant = record["non_compliant"]
            st.markdown(
                f"**{samples:,} samples tested** · "
                f"**{above:,} above the maximum residue level** ({above / samples:.1%})"
            )
            st.caption(f"Of those, {non_compliant:,} were judged non-compliant after measurement uncertainty "
                       "was taken into account.")
            if selected == "Wheat":
                st.caption("The wheat group includes grain and wholemeal flour.")
            if record["pesticides"]:
                st.markdown("**Pesticides with the most results above the limit**")
                st.dataframe(pd.DataFrame(record["pesticides"]), hide_index=True, column_config={
                    "pesticide": "Pesticide residue",
                    "analysed": st.column_config.NumberColumn("Results analysed"),
                    "above_mrl": st.column_config.NumberColumn("Results above limit"),
                })
                st.caption("Up to five residues are shown. One food sample can be tested for several residues.")
        st.caption(f"Source: European Food Safety Authority · [Dashboard]({EFSA_DASHBOARD}) · "
                   f"[Report, section 3]({EFSA_REPORT})")
        if selected and st.checkbox("Show official recalls (France)"):
            render_pesticide_recalls(selected)
