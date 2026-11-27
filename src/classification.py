"""Network-upgrade classification case: how much of a data center's upgrade cost lands on
   other ratepayers as the DC-assigned share goes from 100% to 0%.
   Run next to colocation_dcopf.py:   python classification.py"""
import pandas as pd
import colocation_dcopf as m          # reuse DC_MW, LOAD_FACTOR, GRID_SHARE

FOLDER = "data/PJM 21 Zone"    # same folder as the other scripts
DC_ZONE = "PL"                        # zone hosting the plant/data center (verify)

# ---- PLACEHOLDERS: replace with values from PJM RTEP / interconnection facilities studies ----
UPGRADE_COST_PER_MW = [50e3, 150e3, 300e3]   # $ of network upgrades per MW of grid-served DC load
RATE, YEARS, OM = 0.08, 40, 0.02             # cost of capital, recovery life, annual O&M adder
HH_KWH_MONTH = 900                           # household use for the bill example (approx.; verify)
ASSIGNED = [1.0, 0.75, 0.5, 0.25, 0.0]       # share of upgrade cost assigned to the data center

crf = RATE * (1 + RATE) ** YEARS / ((1 + RATE) ** YEARS - 1)
annual_factor = crf + OM                     # annual revenue requirement per $ of upgrades

load = pd.read_csv(f"{FOLDER}/load_profiles_zone.csv")
zones = [c for c in load.columns if c not in ("Time", "Month", "Day", "Hour")]
mwh_pjm, mwh_zone = load[zones].sum().sum(), load[DC_ZONE].sum()   # one year of non-DC load
dc_mwh = m.DC_MW * m.LOAD_FACTOR * 8760

# MW of grid service the upgrades must be sized for under each setup
BASIS = {"A_grid (full DC)":                      m.DC_MW,
         "B_contract (grid share only)":          m.GRID_SHARE * m.DC_MW,
         "B_fallback-ready (sized for full 1000)": m.DC_MW}

rows = []
for cpm in UPGRADE_COST_PER_MW:
    for case, mw in BASIS.items():
        annual = mw * cpm * annual_factor                      # $/yr
        for a in ASSIGNED:
            soc = (1 - a) * annual                             # $/yr that falls on other customers
            rows.append(dict(cost_per_MW_k=cpm / 1e3, case=case, dc_assigned=a,
                             upgrade_total_M=mw * cpm / 1e6, annual_M=annual / 1e6,
                             socialized_M_yr=soc / 1e6,
                             PJMwide_usd_MWh=soc / mwh_pjm,
                             hostzone_usd_MWh=soc / mwh_zone,
                             hostzone_hh_usd_month=soc / mwh_zone * HH_KWH_MONTH / 1000,
                             dc_pays_usd_MWh=a * annual / dc_mwh))
df = pd.DataFrame(rows)
df.to_csv("classification_results.csv", index=False)
pd.set_option("display.width", 200)
print(f"annual cost factor = {annual_factor:.4f} per $ of upgrades; "
      f"host-zone load {mwh_zone/1e6:.1f} TWh, PJM-wide {mwh_pjm/1e6:.0f} TWh")
print(df.round(3).to_string(index=False))