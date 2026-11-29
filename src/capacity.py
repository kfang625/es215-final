"""Static capacity / reserve-margin check, anchored on PJM's 2028/29 BRA results.
   Run next to colocation_dcopf.py:   python capacity.py

CHANGED vs. the original: setup B is computed two ways, shown in the new "variant" column.
  - "B removes whole plant (original)": all of the plant's accredited MW (1,000 x ELCC) leaves supply.
  - "B sells surplus": only the share of the plant the data center actually takes
    ((1 - GRID_SHARE) x average DC load / plant MW = 81%) leaves supply, matching the dispatch fix.
A_grid, C_gas and C_clean do not depend on the variant."""
import pandas as pd
import colocation_dcopf as m          # reuse DC_MW, LOAD_FACTOR, PLANT_MW, GRID_SHARE

FOLDER = "data/PJM 21 Zone"    # same folder load_icarus() uses (adjust if yours differs)

# ---- PJM anchors (2028/29 BRA, July 14, 2026). VERIFY against PJM's BRA report. ----
S0 = 138_318.0                        # cleared unforced capacity (UCAP), MW
SHORT0 = 6_831.0                      # MW below the reliability requirement
R0 = S0 + SHORT0                      # implied reliability requirement, MW
IRM = 0.20                            # target installed reserve margin (sources say 20.0%-20.6%)
PRICES = {"cap $325": 325.0, "no-cap sim $554.72": 554.72}   # $/MW-day
FPRS = [0.9, 1.0, 1.2]                # requirement added per MW of new peak load (PLACEHOLDER range)
CLEAN_TECH = "NUC"                    # accreditation used for the new clean unit in setup C

tech = pd.read_csv(f"{FOLDER}/tech_cost_ef_elcc.csv").set_index("Tech")
E_NUC, E_GAS, E_CLEAN = (tech.loc[t, "ELCC"] for t in ("NUC", "NGCC", CLEAN_TECH))
print(f"ELCC used: NUC={E_NUC}, NGCC={E_GAS}, clean({CLEAN_TECH})={E_CLEAN}")


def reserve_margin(S, R):             # approximate; reproduces ~14.4-14.9% for the baseline
    return (1 + IRM) * S / R - 1


print(f"Baseline approx. reserve margin: {reserve_margin(S0, R0):.1%} (PJM reported ~14.7%)")

dc = m.DC_MW * m.LOAD_FACTOR          # data center load at system peak (flat load assumed)
plant = m.PLANT_MW * E_NUC            # accredited MW the plant provides to the grid
dedicated = min(1.0, (1 - m.GRID_SHARE) * dc / m.PLANT_MW)   # CHANGED: share of plant output the DC takes
VARIANTS = {"B removes whole plant (original)": plant,
            "B sells surplus": plant * dedicated}             # CHANGED
rows = []
for variant, plant_lost in VARIANTS.items():
    for fpr in FPRS:
        share = fpr * m.GRID_SHARE * dc
        cases = {   # name: (change in supply, change in requirement, requirement DC pays for)
            "A_grid":            (0.0,                  fpr * dc,       fpr * dc),
            "B_coloc":           (-plant_lost,          share,          share),
            "B_fallback_stress": (-plant_lost,          fpr * m.DC_MW,  share),
            "C_gas":             (m.DC_MW * E_GAS,      fpr * dc,       fpr * dc),
            "C_clean":           (m.DC_MW * E_CLEAN,    fpr * dc,       fpr * dc),
        }
        for name, (dS, dR, paid) in cases.items():
            S, R = S0 + dS, R0 + dR
            for pl, price in PRICES.items():
                rows.append(dict(variant=variant, FPR=fpr, price=pl, case=name,
                                 dSupply_MW=dS, dReq_MW=dR,
                                 shortfall_MW=R - S, d_shortfall_MW=(R - S) - SHORT0,
                                 res_margin=reserve_margin(S, R),
                                 others_exposed_M_per_yr=((R - S - SHORT0) - paid) * price * 365 / 1e6))
df = pd.DataFrame(rows)
df.to_csv("capacity_results.csv", index=False)
pd.set_option("display.width", 200)
print(df.round(3).to_string(index=False))
