"""The week planner: choose dinners from the scored catalogue under the user's limits.

It is a small integer program (scipy.optimize.milp): one yes/no variable per recipe,
    exactly `dinners` recipes, each at most once,
    total cost        <= budget          (€ for the whole week, all persons)
    total footprint   <= max_kg_co2e     (kg CO2e for the whole week, all persons)
    average protein   >= min_protein_g   (g per person per dinner)
    at most `max_per_category` recipes of one TheMealDB category (variety)
and the objective the user picks: lowest footprint, lowest cost or most protein. A small second term breaks
ties (footprint then cost), so the same request always gives the same plan.

This is where a chat assistant falls short: it can suggest dinners, but it cannot guarantee that the sum of five
recipes stays under €40 and 10 kg CO2e. The solver either proves a plan meets every limit or says which limit
cannot be met and by how much.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

from catalog import MAIN_COURSE_EXCLUDED

OBJECTIVES = {"co2": "Lowest footprint", "cost": "Lowest cost", "protein": "Most protein"}
MIN_COVERAGE = 0.6  # recipes with fewer counted lines have figures too uncertain to plan with...
MIN_WEIGHT_COVERAGE = 0.8  # ...and so do those where an unmatched line is a large part of the dish


@dataclass
class PlanRequest:
    dinners: int = 5
    persons: int = 2
    budget_eur: float | None = None
    max_kg_co2e: float | None = None
    min_protein_g: float | None = None
    vegetarian: bool = False
    exclude: tuple[str, ...] = ()
    objective: str = "co2"
    max_per_category: int = 2
    min_coverage: float = MIN_COVERAGE


@dataclass
class PlanResult:
    meals: pd.DataFrame
    status: str  # "ok", "infeasible" or "too_few"
    message: str = ""
    totals: dict = field(default_factory=dict)
    limits: dict = field(default_factory=dict)  # what each limit would have to be for a plan to exist


def eligible(catalog: pd.DataFrame, request: PlanRequest) -> pd.DataFrame:
    df = catalog[~catalog["category"].isin(MAIN_COURSE_EXCLUDED)]
    df = df[(df["coverage"] >= request.min_coverage) & (df["weight_coverage"] >= MIN_WEIGHT_COVERAGE)
            & df["kg_co2e_serving"].notna() & df["protein_g_serving"].notna()]
    if request.vegetarian:
        df = df[df["vegetarian"].astype(bool)]
    for word in (w.strip().lower() for w in request.exclude if w.strip()):
        mask = df["ingredients"].map(lambda names, word=word: any(word in str(n).lower() for n in names))
        df = df[~mask & ~df["name"].str.lower().str.contains(word, regex=False)]
    return df.reset_index(drop=True)


def _solve(df: pd.DataFrame, request: PlanRequest, objective: str, skip: str | None = None):
    n = len(df)
    persons = request.persons
    co2 = df["kg_co2e_serving"].to_numpy(float) * persons
    eur = df["eur_serving"].to_numpy(float) * persons
    protein = df["protein_g_serving"].to_numpy(float)
    rows, low, high = [np.ones(n)], [request.dinners], [request.dinners]
    if request.budget_eur is not None and skip != "budget":
        rows.append(eur), low.append(-np.inf), high.append(request.budget_eur)
    if request.max_kg_co2e is not None and skip != "co2":
        rows.append(co2), low.append(-np.inf), high.append(request.max_kg_co2e)
    if request.min_protein_g is not None and skip != "protein":
        rows.append(protein), low.append(request.min_protein_g * request.dinners), high.append(np.inf)
    if request.max_per_category:
        for category in df["category"].unique():
            rows.append((df["category"] == category).to_numpy(float))
            low.append(0), high.append(request.max_per_category)
    # Primary objective plus small tie-breakers on a comparable scale.
    scale = lambda v: v / (np.abs(v).max() or 1.0)  # noqa: E731
    main = {"co2": scale(co2), "cost": scale(eur), "protein": -scale(protein)}[objective]
    c = main + 1e-3 * scale(co2) + 1e-4 * scale(eur)
    result = milp(c, constraints=LinearConstraint(np.vstack(rows), low, high), integrality=np.ones(n),
                  bounds=Bounds(0, 1), options={"time_limit": 10})
    if result.status != 0 or result.x is None:
        return None
    return np.flatnonzero(result.x > 0.5)


def _totals(chosen: pd.DataFrame, persons: int) -> dict:
    return {"kg_co2e": float((chosen["kg_co2e_serving"] * persons).sum()),
            "eur": float((chosen["eur_serving"] * persons).sum()),
            "protein_g_avg": float(chosen["protein_g_serving"].mean()),
            "kcal_avg": float(chosen["kcal_serving"].mean()) if "kcal_serving" in chosen else None}


def plan_week(catalog: pd.DataFrame, request: PlanRequest) -> PlanResult:
    df = eligible(catalog, request)
    if len(df) < request.dinners:
        return PlanResult(df.head(0), "too_few",
                          f"Only {len(df)} recipes match your filters. Remove an excluded ingredient or the "
                          "vegetarian filter, or plan fewer dinners.")
    picked = _solve(df, request, request.objective)
    if picked is not None:
        chosen = df.iloc[picked].sort_values("kg_co2e_serving").reset_index(drop=True)
        return PlanResult(chosen, "ok", totals=_totals(chosen, request.persons))

    # No plan: find, for each limit, the best value reachable while keeping the others.
    limits = {}
    for name, objective, best in (("budget", "cost", "eur"), ("co2", "co2", "kg_co2e"),
                                  ("protein", "protein", "protein_g_avg")):
        requested = {"budget": request.budget_eur, "co2": request.max_kg_co2e, "protein": request.min_protein_g}[name]
        if requested is None:
            continue
        found = _solve(df, request, objective, skip=name)
        if found is not None:
            limits[name] = _totals(df.iloc[found], request.persons)[best]
    parts = []
    if "budget" in limits:
        parts.append(f"raise the budget to at least €{limits['budget']:.2f}")
    if "co2" in limits:
        parts.append(f"raise the footprint limit to at least {limits['co2']:.1f} kg CO₂e")
    if "protein" in limits:
        parts.append(f"lower the protein target to {limits['protein']:.0f} g or less")
    message = ("No combination of dinners meets all your limits. "
               + (("To get a plan, " + " or ".join(parts) + ".") if parts else
                  "Relax more than one limit, or allow more recipes of the same category."))
    return PlanResult(df.head(0), "infeasible", message, limits=limits)


def shopping_list(chosen: pd.DataFrame, lines: pd.DataFrame, persons: int) -> pd.DataFrame:
    """Ingredients for the plan, scaled from each recipe's servings to `persons`, summed by food."""
    scale = (persons / chosen.set_index("id")["servings"]).rename("scale")
    df = lines[lines["meal_id"].isin(scale.index)].join(scale, on="meal_id")
    df = df.assign(grams=df["grams"] * df["scale"], eur=df["eur"] * df["scale"], kg_co2e=df["kg_co2e"] * df["scale"])
    df["item"] = df["food"].fillna(df["name"]).fillna(df["line"])
    total = lambda s: s.sum(min_count=1)  # noqa: E731 (unknown amounts stay unknown, not 0)
    out = df.groupby("item", as_index=False).agg(grams=("grams", total), eur=("eur", total),
                                                 kg_co2e=("kg_co2e", total), recipes=("meal_id", "nunique"))
    return out.sort_values(["kg_co2e", "item"], ascending=[False, True], na_position="last").reset_index(drop=True)


def typical_week(catalog: pd.DataFrame, request: PlanRequest) -> dict:
    """The same number of dinners at the catalogue's median per serving, for comparison."""
    df = eligible(catalog, PlanRequest(min_coverage=request.min_coverage))
    return {"kg_co2e": float(df["kg_co2e_serving"].median() * request.persons * request.dinners),
            "eur": float(df["eur_serving"].median() * request.persons * request.dinners)}
