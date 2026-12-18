"""Tracker page: scan grocery receipts and follow the household's food footprint week by week."""
import datetime as dt
import hashlib

import altair as alt
import pandas as pd
import streamlit as st

from receipts import match_items, parse_receipt, read_receipt_photo
from scanners import IMAGE_EXTENSIONS, ScanError
from tracker import (by_group, export_history, import_history, item_record, items_frame, new_entry, swap_for,
                     top_items, week_start, weekly)
from tracker_store import history, sync

SKIP = "— Leave out (not food or unknown) —"
GROUP_COLORS = {"Meat": "#8a4b18", "Fish and seafood": "#2f6f8f", "Dairy and eggs": "#d9b44a",
                "Fruit and vegetables": "#5a9a4a", "Pulses, nuts and plant protein": "#265743",
                "Bread, pasta and grains": "#b88a5a", "Drinks": "#8f8fbf", "Other": "#a9a39a"}


def _food_labels(foods: pd.DataFrame) -> dict:
    names = foods["name"]
    duplicated = names.duplicated(keep=False)
    return {code: f"{name} · {code}" if duplicated[code] else name for code, name in names.items()}


def _review_table(scan, foods, prices, matcher) -> pd.DataFrame:
    items = match_items(scan.items, foods, prices, matcher)
    labels = _food_labels(foods)
    return pd.DataFrame([{
        "keep": item.kind == "food" and item.food_code is not None,
        "description": item.description,
        "food": labels.get(item.food_code, SKIP) if item.kind == "food" else SKIP,
        "grams": item.grams,
        "eur": item.price,
        "weight": item.weight_source or "",
        "check": "check" if item.needs_review or item.weight_source == "estimated from the price" else "",
    } for item in items])


def _read(source_key: str, text: str | None, photo) -> None:
    try:
        if photo is not None:
            with st.spinner("Reading the receipt…"):
                text = read_receipt_photo(photo.getvalue())
        scan = parse_receipt(text or "")
    except ScanError as error:
        st.error(str(error))
        return
    st.session_state["receipt_scan"] = scan
    st.session_state["receipt_source"] = source_key


def _render_add(foods, prices, matcher) -> None:
    mode = st.radio("Receipt", ["Photo", "Paste text"], horizontal=True, key="receipt_mode",
                    help="Many supermarkets also send a digital receipt you can copy and paste.")
    if mode == "Photo":
        source = st.radio("Photo source", ["Upload photo", "Use camera"], horizontal=True, key="receipt_photo_source")
        photo = (st.camera_input("Receipt photo", key="receipt_camera") if source == "Use camera"
                 else st.file_uploader("Receipt photo", type=IMAGE_EXTENSIONS, max_upload_size=10, key="receipt_upload"))
        st.caption("Lay the receipt flat in good light and crop it to the item lines.")
        if st.button("Read receipt", type="primary", disabled=photo is None):
            _read(hashlib.sha256(photo.getvalue()).hexdigest(), None, photo)
    else:
        text = st.text_area("Receipt text", height=180, key="receipt_text",
                            placeholder="1 LECHE SEMI 6X1L      5,94\n1 PECHUGA POLLO        5,49\n…")
        if st.button("Read receipt", type="primary", disabled=not text.strip()):
            _read(hashlib.sha256(text.encode()).hexdigest(), text, None)

    scan = st.session_state.get("receipt_scan")
    if scan is None:
        return
    if not scan.items:
        st.warning("No item lines with a price were found. Try a sharper photo, or paste the text.")
        with st.expander("Text that was read"):
            st.text(scan.text)
        return
    key = st.session_state["receipt_source"][:12]
    table = _review_table(scan, foods, prices, matcher)
    st.markdown(f"**Check the {len(table)} items.** Matched foods can be changed; leave out anything that is not food.")
    options = [SKIP, *sorted(set(_food_labels(foods).values()))]
    edited = st.data_editor(table, key=f"receipt_review_{key}", hide_index=True, width="stretch", num_rows="dynamic",
                            column_config={
                                "keep": st.column_config.CheckboxColumn("Count", width="small"),
                                "description": st.column_config.TextColumn("On the receipt", max_chars=120),
                                "food": st.column_config.SelectboxColumn("Food", options=options, required=True),
                                "grams": st.column_config.NumberColumn("Grams", min_value=0, max_value=50_000,
                                                                       format="%.0f"),
                                "eur": st.column_config.NumberColumn("€", min_value=0, max_value=1_000, format="%.2f"),
                                "weight": st.column_config.TextColumn("Weight from", disabled=True),
                                "check": st.column_config.TextColumn("", disabled=True, width="small"),
                            })
    st.caption("“check” marks a food guessed by the AI matcher or a weight estimated from the price.")
    paid = edited["eur"].fillna(0).sum()
    if scan.total and abs(paid - scan.total) > max(0.5, 0.03 * scan.total):
        st.warning(f"The items add up to €{paid:.2f} but the receipt total is €{scan.total:.2f}. "
                   "Some lines may be missing or misread.")
    cols = st.columns(2)
    day = cols[0].date_input("Shopping date", scan.date or dt.date.today(), key=f"receipt_date_{key}",
                             max_value=dt.date.today() + dt.timedelta(days=1))
    store = cols[1].text_input("Shop", scan.store or "", max_chars=60, key=f"receipt_store_{key}")
    if st.button("Add to my tracker", type="primary"):
        by_label = {label: code for code, label in _food_labels(foods).items()}
        records = [item_record(str(row.description)[:120], by_label.get(row.food),
                               None if pd.isna(row.grams) else float(row.grams),
                               None if pd.isna(row.eur) else float(row.eur), foods)
                   for row in edited.itertuples() if row.keep and row.food in by_label]
        if not records:
            st.warning("Tick at least one food to count.")
            return
        current = history()
        current["entries"].append(new_entry(day, store, records, scan.total))
        st.session_state.pop("receipt_scan", None)
        st.session_state["tracker_message"] = f"Added {len(records)} foods from {day:%d %b %Y}."
        st.rerun()


def _render_week(items, current, foods, reference) -> None:
    household = current["household"]
    weeks = weekly(items, household)
    this_week = week_start(dt.date.today())
    latest = weeks["week"].max()
    shown = latest if latest < this_week else this_week
    week = weeks.set_index("week")
    row = week.loc[shown] if shown in week.index else None
    previous = week[week.index < shown].iloc[-1] if (week.index < shown).any() else None
    label = "This week" if shown == this_week else f"Week of {shown:%d %b}"
    st.subheader(label, anchor=False)
    with st.container(key="tracker-metrics"):
        cols = st.columns(3, gap=None)
        per_person = row["kg_co2e_per_person"] if row is not None else 0.0
        cols[0].metric("Footprint per person", f"{per_person:.1f} kg CO₂e",
                       None if previous is None else f"{per_person - previous['kg_co2e_per_person']:+.1f} kg vs previous",
                       delta_color="inverse")
        spend = row["eur_per_person"] if row is not None else 0.0
        cols[1].metric("Spend per person", f"€{spend:.2f}",
                       None if previous is None else f"{spend - previous['eur_per_person']:+.2f} € vs previous",
                       delta_color="inverse")
        goal = current.get("goal")
        cols[2].metric("Weekly goal", "—" if goal is None else f"{goal:.1f} kg",
                       None if goal is None or row is None else
                       ("on track" if per_person <= goal else f"{per_person - goal:.1f} kg over"),
                       delta_color="off" if goal is None or row is None or per_person <= goal else "inverse")
    if row is not None and row["counted"] < 1:
        st.caption(f"{row['counted']:.0%} of the items bought that week have a footprint; the others had no food match.")

    groups = by_group(items)
    if not groups.empty:
        groups = groups.assign(kg_co2e_per_person=groups["kg_co2e"] / household,
                               week_of=groups["week"].map(lambda d: f"{d:%d %b}"))
        order = [f"{d:%d %b}" for d in sorted(groups["week"].unique())]
        bars = alt.Chart(groups).mark_bar(size=34).encode(
            x=alt.X("week_of:O", title="Week of", sort=order, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("sum(kg_co2e_per_person):Q", title="kg CO₂e per person"),
            color=alt.Color("group:N", title="Food group", scale=alt.Scale(domain=list(GROUP_COLORS),
                                                                         range=list(GROUP_COLORS.values()))),
            tooltip=[alt.Tooltip("week_of:O", title="Week of"), alt.Tooltip("group:N", title="Group"),
                     alt.Tooltip("kg_co2e_per_person:Q", title="kg CO₂e per person", format=".1f"),
                     alt.Tooltip("eur:Q", title="€ (household)", format=".2f")])
        layers = [bars]
        if goal is not None:
            layers.append(alt.Chart(pd.DataFrame({"goal": [goal]})).mark_rule(color="#262521", strokeDash=[5, 4])
                          .encode(y="goal:Q"))
        st.altair_chart(alt.layer(*layers).properties(height=300), width="stretch")

    top = top_items(items, shown)
    if not top.empty:
        st.markdown("**Biggest footprints this week**")
        foods_, categories, swaps, keyword = reference
        for item in top.itertuples():
            line = f"{item.name} · {item.kg_co2e:.1f} kg CO₂e"
            swap = swap_for(item.food_code, item.grams or 0, foods_, categories, swaps, keyword) if item.grams else None
            if swap and swap["kg_co2e_saved"] >= 0.2:
                line += f"  \n:green[Next time try {swap['to']}: about {swap['kg_co2e_saved']:.1f} kg less.] {swap['reason']}."
            st.markdown(line)


def _render_history(current, items) -> None:
    with st.expander(f"Shopping trips ({len(current['entries'])})"):
        for entry in sorted(current["entries"], key=lambda e: e["date"], reverse=True):
            kg = sum(item["kg_co2e"] or 0 for item in entry["items"])
            eur = sum(item["eur"] or 0 for item in entry["items"])
            cols = st.columns([3, 1], vertical_alignment="center")
            cols[0].markdown(f"**{dt.date.fromisoformat(entry['date']):%d %b %Y}** {entry['store']}  \n"
                             f"{len(entry['items'])} foods · €{eur:.2f} · {kg:.1f} kg CO₂e")
            if cols[1].button("Delete", key=f"tracker-delete-{entry['id']}"):
                current["entries"] = [e for e in current["entries"] if e["id"] != entry["id"]]
                st.rerun()


def _render_settings(current) -> None:
    with st.expander("Household, goal and backup"):
        cols = st.columns(2)
        household = cols[0].number_input("People in the household", 1, 20, current["household"], key="tracker_household")
        goal = cols[1].number_input("Weekly goal (kg CO₂e per person)", 0.0, 1000.0, current.get("goal"), step=0.5,
                                    placeholder="No goal", key="tracker_goal",
                                    help="A tip: start 10% below your first full week.")
        if household != current["household"] or goal != current.get("goal"):
            current.update(household=int(household), goal=goal, settings_changed=True)
        st.download_button("Download tracker backup", export_history(current), file_name="ecoswap-tracker.json",
                           mime="application/json")
        upload = st.file_uploader("Restore a backup", type=["json"], key="tracker_restore")
        if upload is not None and st.button("Restore"):
            try:
                restored = import_history(upload.getvalue())
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state["tracker_history"] = {**restored, "settings_changed": True}
                st.session_state["tracker_message"] = f"Restored {len(restored['entries'])} shopping trips."
                st.rerun()


def render_tracker(reference, prices, matcher) -> None:
    foods = reference[0]
    st.header("Footprint tracker", anchor=False)
    status = sync()
    current = history()
    st.caption("Scan your grocery receipts to follow your household’s food footprint and spending week by week. "
               + {"loading": "Loading your saved history…",
                  "saved": "Your history is saved in this browser only.",
                  "unavailable": "This browser does not allow saving: download a backup before you leave."}[status])
    if message := st.session_state.pop("tracker_message", None):
        st.success(message)
    if warning := st.session_state.pop("tracker_store_warning", None):
        st.warning(warning)
    with st.expander("Add a receipt", expanded=not current["entries"]):
        _render_add(foods, prices, matcher)
    items = items_frame(current, foods)
    if items.empty:
        st.info("Add your first receipt to see your weekly footprint.")
    else:
        _render_week(items, current, foods, reference)
        _render_history(current, items)
    _render_settings(current)
