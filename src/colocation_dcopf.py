import argparse
import numpy as np
import pandas as pd
from scipy.optimize import linprog

DC_MW, LOAD_FACTOR = 1000, 0.90          # data center size and average load factor
PLANT_MW = 1000                          # nuclear plant paired with the data center
GRID_SHARE = 0.10                        # setup B: share of DC load still drawn from grid
OUTAGE_FRAC = 0.05                       # fallback case: share of hours the plant is offline
GAS_COST, GAS_CO2 = 35.0, 0.37           # new gas unit: $/MWh and tCO2/MWh (placeholders)
CLEAN_CF = 0.93                          # NREL ATB large-reactor capacity factor (for C_clean)
CO2_PER_MMBTU = 0.05306                  # t CO2 per MMBtu (EPA GHG Emission Factors Hub 2025)
FLEET_HR = 7.535                         # MMBtu/MWh, EIA 2025 average combined-cycle heat rate
GAS_VOM = 2.5                            # $/MWh variable O&M (assumption -- recheck ATB)
VOLL = 2000.0                            # $/MWh penalty on unserved energy
N_HOURS = 24 * 28                        # hours simulated
SEED = 0


# def demo_data():
#     zones = ["Z1", "Z2", "Z3", "Z4"]
#     blocks = pd.DataFrame([
#         # zone, fuel, cap MW, cost $/MWh, tCO2/MWh
#         ("Z1", "nuclear", 3000, 8, 0.0), ("Z1", "coal", 1500, 30, 1.0),
#         ("Z2", "gas", 3000, 40, 0.40), ("Z3", "gas", 2500, 45, 0.45),
#         ("Z4", "gas", 2500, 60, 0.55), ("Z4", "oil", 800, 150, 0.75),
#     ], columns=["zone", "fuel", "cap", "cost", "co2"])
#     lines = pd.DataFrame([("Z1", "Z2", 1500), ("Z2", "Z3", 1500),
#                           ("Z3", "Z4", 800), ("Z1", "Z4", 600)], columns=["a", "b", "cap"])
#     t = np.arange(N_HOURS)
#     shape = 1 + 0.25 * np.sin(2 * np.pi * (t % 24 - 14) / 24)
#     base = {"Z1": 1500, "Z2": 2500, "Z3": 2000, "Z4": 2800}
#     load = pd.DataFrame({z: base[z] * shape for z in zones})
#     return blocks, lines, load, "Z1"            # last item = zone of the data center


def load_icarus(folder="data/PJM 21 Zone"):
    global GAS_COST, GAS_CO2 
    gens = pd.read_csv(f"{folder}/generators.csv")
    lines = pd.read_csv(f"{folder}/lines.csv")
    load = pd.read_csv(f"{folder}/load_profiles_zone.csv")
    tech = pd.read_csv(f"{folder}/tech_cost_ef_elcc.csv").set_index("Tech")

    # New gas unit in setup C = same cost/emissions as the existing combined-cycle fleet
    GAS_COST = float(tech.loc["NGCC", "Var_Cost"])
    GAS_CO2 = float(tech.loc["NGCC", "EF"])
    print(f"GAS_COST={GAS_COST:.2f} $/MWh, GAS_CO2={GAS_CO2:.3f} t/MWh (from tech file NGCC row)")

    new_hr = GAS_CO2 / CO2_PER_MMBTU                     # implied heat rate of the tech-file unit (~6.3)
    fleet_cost = (GAS_COST - GAS_VOM) * FLEET_HR / new_hr + GAS_VOM   # only the fuel part scales with heat rate
    fleet_co2 = CO2_PER_MMBTU * FLEET_HR                 # ~0.400 t/MWh
    print(f"existing gas_cc blocks: {fleet_cost:.2f} $/MWh, {fleet_co2:.3f} t/MWh (heat rate {FLEET_HR})")

    # ---- load: four one-week slices (Jan, Apr, Jul, Oct) = 672 hours ----
    zones = [c for c in load.columns if c not in ("Time", "Month", "Day", "Hour")]
    starts = [24 * 14, 24 * 104, 24 * 195, 24 * 287]
    load = pd.concat([load[zones].iloc[s:s + 168] for s in starts], ignore_index=True)
    assert len(load) == N_HOURS

    # ---- generators: keep PJM zones, drop not-yet-built or retired units ----
    gens = gens[gens["Zone_21"].isin(zones)].copy()
    online = pd.to_numeric(gens["On Line Year"], errors="coerce")
    retire = pd.to_numeric(gens["Retirement Year"], errors="coerce")
    gens = gens[(online.isna() | (online <= 2026)) & ~(retire <= 2026)]

    # PlantType text -> (fuel label, row name in tech_cost_ef_elcc.csv).
    def classify(pt):
        p = str(pt).lower()
        if "nuclear" in p:                  return "nuclear", "NUC"
        if "coal" in p:                     return "coal", "COAL"
        if "combined" in p:                 return "gas_cc", "NGCC"
        if "turbine" in p:                  return "gas_ct", "NGCT"
        if "o/g steam" in p:                return "oil_gas_steam", "OIL"
        if "biomass" in p or "landfill" in p or "waste" in p:
                                            return "bio", "BIO"
        if "wind" in p:                     return "wind", None
        if "solar" in p:                    return "solar", None
        if "hydro" in p and "pumped" not in p:
                                            return "hydro", None
        return "other", None                # left out storage, pumped storage, fuel cells
    # Rough average capacity factors for wind/solar/hydro (placeholders; verify)
    VRE_CF = {"wind": 0.35, "solar": 0.25, "hydro": 0.40}

    gens[["fuel", "tech"]] = gens["PlantType"].apply(lambda x: pd.Series(classify(x)))
    print(gens.groupby(["PlantType", "fuel"])["Capacity (MW)"].sum().round(0))
    print("tech rows available:", list(tech.index))

    rows = []
    for (zone, fuel), d in gens.groupby(["Zone_21", "fuel"]):
        cap = d["Capacity (MW)"].sum()
        t = d["tech"].iloc[0]
        if fuel in VRE_CF:                       # zero-cost, derated by average CF
            rows.append((zone, fuel, cap * VRE_CF[fuel], 0.0, 0.0))
        elif t is not None and t in tech.index:  # thermal: cost and CO2 from tech file
            c, e = tech.loc[t, "Var_Cost"], tech.loc[t, "EF"]
            if fuel == "gas_cc":                 # existing fleet: fleet-average efficiency
                c, e = fleet_cost, fleet_co2
            rows.append((zone, fuel, cap, c, e))
        elif fuel != "other":
            print(f"DROPPED (no tech match): {zone} {fuel} {cap:.0f} MW")
    blocks = pd.DataFrame(rows, columns=["zone", "fuel", "cap", "cost", "co2"])

    lines = lines[lines.Zone1.isin(zones) & lines.Zone2.isin(zones)].copy()
    lines["cap"] = lines[["Cap_Z1_to_Z2_MW", "Cap_Z2_to_Z1_MW"]].min(axis=1)
    lines = lines.rename(columns={"Zone1": "a", "Zone2": "b"})[["a", "b", "cap"]]

    return blocks, lines, load, "PL"


def solve_hour(cap_g, cost_g, zone_idx, lines_a, lines_b, line_cap, load_z):
    """min cost s.t. zonal balance and line limits. Returns g, shed, LMP, flows."""
    G, L, Z = len(cap_g), len(line_cap), len(load_z)
    # variables: [g (G), f (L), shed (Z)]
    c = np.r_[cost_g, np.zeros(L), np.full(Z, VOLL)]
    A = np.zeros((Z, G + L + Z))
    A[zone_idx, np.arange(G)] = 1                      # generation in zone
    A[lines_a, G + np.arange(L)] = -1                  # flow leaving zone a
    A[lines_b, G + np.arange(L)] += 1                  # flow entering zone b
    A[np.arange(Z), G + L + np.arange(Z)] = 1          # unserved energy
    bounds = [(0, x) for x in cap_g] + [(-x, x) for x in line_cap] + [(0, None)] * Z
    r = linprog(c, A_eq=A, b_eq=load_z, bounds=bounds, method="highs")
    assert r.status == 0, r.message
    return r.x[:G], r.x[G + L:], r.eqlin.marginals, r.x[G:G + L], r.fun


# ----------------------------- run one scenario -----------------------------
def run(blocks, lines, load, extra_load, plant_row, outage):
    """blocks: generator blocks (plant_row = index of the plant block or None).
    extra_load: DataFrame (hours x zones) of added data-center load.
    outage: boolean array, True = plant offline that hour."""
    zones = list(load.columns); zi = {z: i for i, z in enumerate(zones)}
    zone_idx = blocks.zone.map(zi).values
    la, lb = lines.a.map(zi).values, lines.b.map(zi).values
    out = dict(cost=0.0, shed=0.0, co2=0.0, other_pay=0.0, lmp_dc=[], plant_mwh=0.0)
    for t in range(len(load)):
        cap = blocks.cap.values.astype(float).copy()
        if plant_row is not None and outage[t]:
            cap[plant_row] = 0.0
        tot = load.iloc[t].values + extra_load.iloc[t].values
        g, shed, lmp, _, obj = solve_hour(cap, blocks.cost.values, zone_idx, la, lb,
                                          lines.cap.values, tot)
        if lmp.mean() < 0:                              # fix dual sign convention if needed
            lmp = -lmp
        out["cost"] += obj
        out["shed"] += shed.sum()
        out["co2"] += (g * blocks.co2.values).sum()
        out["other_pay"] += (lmp * load.iloc[t].values).sum()   # what non-DC load pays
        out["lmp_dc"].append(lmp)
    out["lmp_mean"] = float(np.mean(out["lmp_dc"]))
    del out["lmp_dc"], out["plant_mwh"]
    return out


def main():
    blocks, lines, load, dc_zone = load_icarus()
    load = load.iloc[:N_HOURS].reset_index(drop=True)
    rng = np.random.default_rng(SEED)
    outage = rng.random(len(load)) < OUTAGE_FRAC
    no_out = np.zeros(len(load), bool)
    zero = pd.DataFrame(0.0, index=load.index, columns=load.columns)

    # carve the plant out of the zone's nuclear block as its own row
    b = blocks.copy().reset_index(drop=True)
    k = b[(b.zone == dc_zone) & (b.fuel == "nuclear")].index[0]
    assert b.loc[k, "cap"] >= PLANT_MW, "nuclear block in that zone is smaller than the plant"
    plant = b.loc[[k]].copy(); plant["cap"] = PLANT_MW
    b.loc[k, "cap"] -= PLANT_MW
    with_plant = pd.concat([b, plant], ignore_index=True)
    plant_row = len(with_plant) - 1
    no_plant = b                                         # plant leaves the grid (setup B)

    dc_avg = DC_MW * LOAD_FACTOR
    dc_full = zero.copy(); dc_full[dc_zone] = dc_avg     # DC fully on grid
    dc_B = zero.copy()                                   # co-located: small grid draw...
    dc_B[dc_zone] = GRID_SHARE * dc_avg
    dc_B.loc[outage, dc_zone] = DC_MW                    # ...full 1000 MW when plant is out

    results = {}
    for label, o in [("no outages", no_out), (f"outage {OUTAGE_FRAC:.0%}", outage)]:
        base = run(with_plant, lines, load, zero, plant_row, o)
        A = run(with_plant, lines, load, dc_full, plant_row, o)
        # B: with no outages the DC just draws its contract share
        dcB = dc_B.copy()
        if not o.any():
            dcB[dc_zone] = GRID_SHARE * dc_avg
        B = run(no_plant, lines, load, dcB, None, o)
        for gname, gcost, gco2 in [("C_gas", GAS_COST, GAS_CO2), ("C_clean", 0.0, 0.0)]:
            new = pd.DataFrame([(dc_zone, gname, DC_MW * (CLEAN_CF if gname == "C_clean" else 1.0), gcost, gco2)],
                   columns=b.columns)
            C = run(pd.concat([with_plant, new], ignore_index=True), lines, load, dc_full,
                    plant_row, o)
            results[(label, gname)] = C
        results[(label, "A_grid")] = A
        results[(label, "B_coloc")] = B
        results[(label, "base")] = base

    df = pd.DataFrame(results).T
    base_rows = {k[0]: v for k, v in results.items() if k[1] == "base"}
    df["d_other_pay_$M"] = [(v["other_pay"] - base_rows[k[0]]["other_pay"]) / 1e6
                            for k, v in results.items()]
    df["d_CO2_kt"] = [(v["co2"] - base_rows[k[0]]["co2"]) / 1e3 for k, v in results.items()]
    df["shed_MWh"] = df["shed"]
    print(df[["d_other_pay_$M", "d_CO2_kt", "shed_MWh", "lmp_mean"]].round(2).to_string())
    df.to_csv("results.csv")

    fb = df.loc[("outage 5%", "B_coloc")] - df.loc[("no outages", "B_coloc")]
    print("Fallback effect on B (outage minus no-outage): "
        f"other_pay = ${fb['other_pay']/1e6:.2f}M, CO2 = {fb['co2']/1e3:.1f} kt, "
        f"shed = {fb['shed']:.0f} MWh")


if __name__ == "__main__":
    main()