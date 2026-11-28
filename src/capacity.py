"""Static capacity / reserve-margin check, anchored on PJM's 2028/29 BRA results"""
import pandas as pd
import colocation_dcopf as m 

FOLDER = "data/PJM 21 Zone"

# ---- PJM anchors (2028/29 BRA, July 14, 2026). VERIFY against PJM's BRA report. ----
S0 = 138_318.0                        # cleared capacity, MW
SHORT0 = 6_831.0                      # MW below the reliability requirement
R0 = S0 + SHORT0                      # implied reliability requirement, MW
IRM = 0.20                            # target installed reserve margin (sources say 20.0%-20.6%)
PRICES = {"cap $325": 325.0, "no-cap sim $554.72": 554.72}   # $/MW-day
FPRS = [0.90, 0.94, 1.00]             # requirement added per MW of new peak load
PEAK_FACTORS = [0.9, 1.0]             # DC demand at system peak as a share of DC_MW
CLEAN_TECH = "NUC"                    # accreditation used for the new clean unit in setup C

tech = pd.read_csv(f"{FOLDER}/tech_cost_ef_elcc.csv").set_index("Tech")
E_NUC, E_GAS, E_CLEAN = (tech.loc[t, "ELCC"] for t in ("NUC", "NGCC", CLEAN_TECH))
print(f"ELCC used: NUC={E_NUC}, NGCC={E_GAS}, clean({CLEAN_TECH})={E_CLEAN}")


def reserve_margin(S, R):             # approximate; reproduces ~14.4-14.9% for the baseline
    return (1 + IRM) * S / R - 1


print(f"Baseline approx. reserve margin: {reserve_margin(S0, R0):.1%} (PJM reported ~14.7%)")

plant = m.PLANT_MW * E_NUC            # accredited MW the plant provides to the grid
rows = []
for pf in PEAK_FACTORS:
    dc = m.DC_MW * pf                 # replaces dc = m.DC_MW * m.LOAD_FACTOR
    for fpr in FPRS:
        share = fpr * m.GRID_SHARE * dc
        cases = {   # name: (change in supply, change in requirement, requirement DC pays for)
            "A_grid":            (0.0,                  fpr * dc,       fpr * dc),
            "B_coloc":           (-plant,               share,          share),
            "B_fallback_stress": (-plant,               fpr * m.DC_MW,  share),
            "C_gas":             (m.DC_MW * E_GAS,      fpr * dc,       fpr * dc),
            "C_clean":           (m.DC_MW * E_CLEAN,    fpr * dc,       fpr * dc),
        }
        for name, (dS, dR, paid) in cases.items():
            S, R = S0 + dS, R0 + dR
            for pl, price in PRICES.items():
                rows.append(dict(peak_factor=pf, FPR=fpr, price=pl, case=name,
                                 dSupply_MW=dS, dReq_MW=dR,
                                 shortfall_MW=R - S, d_shortfall_MW=(R - S) - SHORT0,
                                 res_margin=reserve_margin(S, R),
                                 others_exposed_M_per_yr=((R - S - SHORT0) - paid) * price * 365 / 1e6))
df = pd.DataFrame(rows)
df.to_csv("capacity_results.csv", index=False)
pd.set_option("display.width", 180)
cols = ["peak_factor","FPR","price","case","d_shortfall_MW","shortfall_MW","res_margin",
        "dSupply_MW","dReq_MW","others_exposed_M_per_yr"]
print(df[cols].round(3).to_string(index=False))