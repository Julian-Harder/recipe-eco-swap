"""The tracker history: records, weekly totals, validation of stored and uploaded files, merging."""
import datetime as dt
import json

import pytest

from match import KeywordMatcher
from tracker import (by_group, empty_history, export_history, food_group, import_history, item_record, items_frame,
                     merge, new_entry, swap_for, top_items, validate_history, week_start, weekly)


@pytest.fixture
def history(foods):
    h = empty_history(household=2)
    h["entries"] = [
        new_entry(dt.date(2026, 12, 1), "Mercadona", [
            item_record("CARNE PICADA", "6254", 500, 4.25, foods),
            item_record("LENTEJAS", "20504", 1000, 1.85, foods),
            item_record("UNKNOWN THING", None, None, 2.0, foods),
        ], 8.10),
        new_entry(dt.date(2026, 12, 3), "Lidl", [item_record("LECHE", "19041", 6000, 5.94, foods)], 5.94),
        new_entry(dt.date(2026, 12, 9), "Lidl", [item_record("POLLO", "36017", 500, 3.9, foods)], 3.9),
    ]
    return h


def test_item_record_computes_footprint(foods):
    record = item_record("CARNE PICADA", "6254", 500, 4.25, foods)
    assert record["kg_co2e"] == pytest.approx(0.5 * foods.at["6254", "co2_kg_per_kg"], abs=1e-3)
    assert item_record("X", "not-a-code", 100, 1.0, foods) == {"name": "X", "food_code": None, "grams": 100,
                                                              "eur": 1.0, "kg_co2e": None}


def test_weekly_totals_per_person(history, foods):
    items = items_frame(history, foods)
    weeks = weekly(items, household=2)
    assert weeks["week"].tolist() == [dt.date(2026, 11, 30), dt.date(2026, 12, 7)]
    first = weeks.iloc[0]
    beef, lentils, milk = (0.5 * foods.at["6254", "co2_kg_per_kg"], foods.at["20504", "co2_kg_per_kg"],
                           6 * foods.at["19041", "co2_kg_per_kg"])
    assert first["kg_co2e"] == pytest.approx(beef + lentils + milk, abs=0.01)
    assert first["kg_co2e_per_person"] == pytest.approx(first["kg_co2e"] / 2)
    assert first["trips"] == 2 and first["counted"] == pytest.approx(3 / 4)
    assert first["eur"] == pytest.approx(4.25 + 1.85 + 2.0 + 5.94)
    groups = by_group(items)
    assert set(groups.loc[groups["week"] == dt.date(2026, 11, 30), "group"]) == {
        "Meat", "Pulses, nuts and plant protein", "Dairy and eggs"}


def test_top_items_and_a_swap(history, foods, categories, swaps):
    items = items_frame(history, foods)
    top = top_items(items, dt.date(2026, 11, 30))
    assert top.iloc[0]["food_code"] == "6254"
    swap = swap_for("6254", 500, foods, categories, swaps, KeywordMatcher(categories))
    assert swap is not None and swap["kg_co2e_saved"] > 10


def test_round_trip_and_validation(history):
    restored = import_history(export_history(history))
    assert restored["entries"] == history["entries"] and restored["household"] == 2
    data = json.loads(export_history(history))
    for bad in ({"format": "other"},
                {**data, "household": 0},
                {**data, "goal": -1},
                {**data, "entries": [{**data["entries"][0], "date": "18/12/2026"}]},
                {**data, "entries": [{**data["entries"][0], "items": [{"name": "x", "grams": -5}]}]},
                {**data, "entries": [{**data["entries"][0], "items": [{"name": "x", "food_code": "../etc"}]}]}):
        with pytest.raises(ValueError):
            validate_history(bad)
    with pytest.raises(ValueError):
        import_history(b"not json")


def test_merge_keeps_both_and_stored_settings(history):
    session = {**empty_history(1), "entries": [history["entries"][0]]}
    merged = merge(history, session)
    assert len(merged["entries"]) == 3 and merged["household"] == 2
    session["entries"].append(new_entry(dt.date(2026, 12, 18), "", []))
    session.update(household=4, goal=12.0, settings_changed=True)
    merged = merge(history, session)
    assert len(merged["entries"]) == 4 and merged["household"] == 4 and merged["goal"] == 12.0


def test_week_start_and_groups():
    assert week_start(dt.date(2026, 12, 20)) == dt.date(2026, 12, 14)
    assert food_group("viandes crues") == "Meat" and food_group(None) == "Other"
