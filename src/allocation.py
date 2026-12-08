"""
allocation.py  -  explicit "who pays" ledger for every setup.

    python allocation.py --demo     # synthetic data, checks the code runs
    python allocation.py            # ICARUS data

Three payers, one row per (policy set x setup):
  data_center      what the DC itself is charged
  other_customers  what existing customers in the PPL zone / PJM pay on top of what they pay today
  utility          what the utility (PPL) BEARS. By construction ~0: transmission is a formula-rate
                   pass-through. The utility instead COLLECTS the revenue and EARNS a return, shown in
                   the "utility_collects" / "utility_return" columns (these are not costs to PPL).

Three cost lines:
  energy        from the dispatch model (colocation_dcopf.run): DC bill = LMP x DC grid draw; other
                customers' change = LMP effect on their existing load. Policy-independent (market).
  capacity      from capacity_results.csv (capacity.py) = others_exposed_M_per_yr. A VALUATION of the
                supply the grid loses/needs, not a bill that appears on anyone's invoice today.
  transmission  upgrade MW x $/MW x annual cost factor. Who pays is the POLICY dial below.

NOT in the ledger: the DC's own cost of building/operating its plant, and revenue it earns by selling
surplus plant output or from a new unit's energy. The DC columns are therefore "charges", not net cost.
"""
import argparse
import os
import numpy as np
import pandas as pd
import colocation_dcopf as m

# ---- inputs from earlier work (PPL 2027 H-8G etc.) ----
UPGRADE_COST_PER_MW = {"low": 15e3, "mid": 45e3, "high": 90e3}   # $/MW, from PJM project data
ANNUAL_FACTOR = 0.1071            # CRF(9.98%, 53y) + 0.66% O&M
RATE = 0.0998                     # pre-tax carrying rate on rate base (incl. tax gross-up); first-year return
HOST_TWH, PJM_TWH = 41.5, 880.0   # host-zone vs PJM-wide annual load
HH_KWH_MONTH = 817                # EIA PA 2024
HOST_SHARE = 0.0                  # share of socialized cost spread host-zone only (1 = all host-zone, 0 = all PJM-wide)
CAP_FILE = "capacity_results.csv"
CAP_VARIANT = "B sells surplus"   # which variant from capacity.py to use
CAP_FPR = 0.9401

# ---- upgrade MW that each setup is sized to cause ----
dc_avg = m.DC_MW * m.LOAD_FACTOR
UPGRADE_MW = {                                       # FIXED: sized on the 1,000 MW service, as in classification.py
    "A_grid": m.DC_MW,                               # whole DC on the grid
    "B_coloc": m.GRID_SHARE * m.DC_MW,               # contract draw only
    "B_fallback (increment over B)": m.DC_MW * (1 - m.GRID_SHARE),   # extra reserved for the 1,000 MW fallback
    "C_gas": m.DC_MW,                                # load fully on grid; generator interconnection is the owner's
    "C_clean": m.DC_MW,
}

# ---- policy sets: the fraction of each line that lands on the DC (the rest on other customers) ----
POLICIES = {
    "1 Socialized (standalone-load default, unsettled)": dict(transmission=0.0, capacity=0.0),
    "2 Hybrid (half to the DC)":                        dict(transmission=0.5, capacity=0.5),
    "3 Cost-causation (Dec 2025 co-location logic)":    dict(transmission=1.0, capacity=1.0),
}
# Energy is never a policy dial: DC pays its LMP bill, others get the market effect.


def capacity_exposure():
    """others_exposed_M_per_yr by setup from capacity.py's CSV, or NaN if the file is missing."""
    names = {"A_grid": "A_grid", "B_coloc": "B_coloc", "B_fallback (increment over B)": "B_fallback_stress",
             "C_gas": "C_gas", "C_clean": "C_clean"}
    if not os.path.exists(CAP_FILE):
        print(f"NOTE: {CAP_FILE} not found -> capacity column is NaN. Run capacity.py first.")
        return {k: np.nan for k in names}
    c = pd.read_csv(CAP_FILE)
    c = c[(c["variant"] == CAP_VARIANT) & c["price"].astype(str).str.startswith("cap")]   # FIXED: capped-price rows only
    if c.empty:
        print(f"NOTE: no capped-price rows for variant={CAP_VARIANT!r} in {CAP_FILE} -> capacity column is NaN.")
        return {k: np.nan for k in names}
    avail = c["FPR"].unique()
    f = avail[np.argmin(np.abs(avail - CAP_FPR))]
    if not np.isclose(f, CAP_FPR):
        print(f"NOTE: FPR {CAP_FPR} not in {CAP_FILE}; using FPR {f} (set FPRS=[0.9401] in capacity.py to fix).")
    c = c[np.isclose(c["FPR"], f)]
    ex = c.set_index("case")["others_exposed_M_per_yr"].to_dict()
    out = {k: ex.get(v, np.nan) for k, v in names.items()}
    # capacity.py reports the fallback stress as a TOTAL (it already includes B's own gap); make it an increment
    out["B_fallback (increment over B)"] = out["B_fallback (increment over B)"] - out["B_coloc"]
    return out


def energy_lines(df):
    """Annualized energy $M by setup (fallback = outage-run B minus no-outage B)."""
    ann = 8760 / m.N_HOURS
    ne, ot = "no outages", df.index.get_level_values(0).unique()[-1]
    g = lambda lab, case, col: df.loc[(lab, case), col] * ann / 1e6
    L = {}
    for case in ("A_grid", "B_coloc", "C_gas", "C_clean"):
        L[case] = dict(dc=g(ne, case, "dc_pay"),
                       others=(df.loc[(ne, case), "other_pay"] - df.loc[(ne, "base"), "other_pay"]) * ann / 1e6)
    # fallback increment: (outage B - outage base) - (no-outage B - no-outage base)
    # FIXED: others' fallback cost = B minus A in the SAME outage state. Both share the plant outage and the same
    # baseline, so the difference isolates the DC's extra 1,000 MW draw. (Before, it differenced deltas that were
    # measured against two different baselines and showed a spurious -$33M.)
    do = (df.loc[(ot, "B_coloc"), "other_pay"] - df.loc[(ot, "A_grid"), "other_pay"]) * ann / 1e6
    L["B_fallback (increment over B)"] = dict(
        dc=g(ot, "B_coloc", "dc_pay") - L["B_coloc"]["dc"], others=do)
    return L


def build(df):
    E, CX = energy_lines(df), capacity_exposure()
    rows = []
    for pol, dial in POLICIES.items():
        for case, mw in UPGRADE_MW.items():
            for lvl, per_mw in UPGRADE_COST_PER_MW.items():
                capex = mw * per_mw / 1e6                 # $M total upgrade
                annual = capex * ANNUAL_FACTOR            # $M/yr charged by the utility
                tx_dc = annual * dial["transmission"]
                tx_oth = annual - tx_dc
                cap = CX[case]
                cap_dc = cap * dial["capacity"] if pd.notna(cap) else np.nan
                cap_oth = cap - cap_dc if pd.notna(cap) else np.nan
                dc_total = E[case]["dc"] + tx_dc + (0 if pd.isna(cap_dc) else cap_dc)
                oth_total = E[case]["others"] + tx_oth + (0 if pd.isna(cap_oth) else cap_oth)
                # per household: socialized transmission & capacity spread host-zone/PJM-wide; energy via LMP is
                # already zone-resolved but is spread PJM-wide here for a simple per-household figure
                twh = HOST_SHARE * HOST_TWH + (1 - HOST_SHARE) * PJM_TWH
                hh_month = oth_total * 1e6 / (twh * 1e6) * HH_KWH_MONTH / 1000   # $M / TWh = $/MWh -> $/hh-month
                rows.append(dict(policy=pol, setup=case, upgrade_cost_level=lvl, upgrade_MW=mw,
                                 energy_dc_M=E[case]["dc"], energy_others_M=E[case]["others"],
                                 capacity_dc_M=cap_dc, capacity_others_M=cap_oth,
                                 transmission_dc_M=tx_dc, transmission_others_M=tx_oth,
                                 data_center_total_M=dc_total, other_customers_total_M=oth_total,
                                 utility_bears_M=0.0,
                                 utility_collects_M=annual, utility_return_M=capex * RATE,
                                 other_customers_usd_per_hh_month=hh_month))
    return pd.DataFrame(rows)


def main(demo, out="allocation_ledger.csv"):
    df = m.main(demo, out="results.csv")
    led = build(df)
    led.to_csv(out, index=False)
    pd.set_option("display.width", 250)
    show = led[led.upgrade_cost_level == "mid"].drop(columns=["upgrade_cost_level"])
    print("\n=== Ledger, mid upgrade cost ($M per year unless noted) ===")
    print(show.set_index(["policy", "setup"]).round(2).to_string())
    return led


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--demo", action="store_true")
    main(p.parse_args().demo)