"""Network-upgrade classification case: how much of a data center's upgrade cost lands on
   other ratepayers as the DC-assigned share goes from 100% to 0%"""
import pandas as pd
import colocation_dcopf as m 

FOLDER = "data/PJM 21 Zone"
DC_ZONE = "PL"

# ---- PLACEHOLDERS: replace with values from PJM RTEP / interconnection facilities studies ----
UPGRADE_COST_PER_MW = [15e3, 45e3, 90e3]     # $ of network upgrades per MW of grid-served DC load
ROE = 0.1050
EQ = 0.560
DEBT_COST = 0.0450
T = 0.2652
ror = (1 - EQ) * DEBT_COST + EQ * ROE        # 0.0786 = line 106
RATE = ror + T / (1 - T) * EQ * ROE          # 0.0998: pre-tax return, adds the line 115 tax component
YEARS = 53                                   # gross transmission plant / depreciation expense
OM = 0.0066                                  # O&M + non-income taxes per $ of net transmission plant
HH_KWH_MONTH = 817                           # household use for the bill example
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