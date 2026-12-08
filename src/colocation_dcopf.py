"""
Simple zonal dispatch / DC-flow model for the data-center co-location study.
Only needs: numpy, pandas, scipy.

Run:  python colocation_dcopf.py --demo      (synthetic 4-zone data, checks the code works)
      python colocation_dcopf.py             (ICARUS 21-zone data)

CHANGES vs. the original (search for "CHANGED"):
  1. B_SELL_SURPLUS: in setup B the plant used to leave the grid entirely, even though the data
     center only takes (1 - GRID_SHARE) x its average load from it (810 of 1,000 MW). The other
     ~190 MW of output was silently thrown away, which made B look worse than A. With the switch
     on, the plant stays on the grid with only that leftover capacity.
  2. USE_HOURLY_VRE: wind and solar use the hourly availability files (lbw_af.csv, spv_af.csv)
     for the same four weeks as the load, instead of flat 0.35 / 0.25 capacity factors.
     Hydro stays flat (there is no hourly hydro file).
  3. main() takes an output path and returns the results table, so a driver can run variants.
Everything else is unchanged.
"""
import argparse
import numpy as np
import pandas as pd
from scipy.optimize import linprog

# ----------------------------- settings you can change -----------------------------
DC_MW, LOAD_FACTOR = 1000, 0.90          # data center size and average load factor
PLANT_MW = 1000                          # nuclear plant paired with the data center
GRID_SHARE = 0.10                        # setup B: share of DC load still drawn from grid
OUTAGE_FRAC = 0.05                       # fallback case: share of hours the plant is offline
GAS_COST, GAS_CO2 = 35.0, 0.37           # new gas unit: $/MWh and tCO2/MWh (rough placeholders)
VOLL = 5000.0                            # $/MWh penalty on unserved energy
N_HOURS = 24 * 28                        # hours simulated (4 weeks keeps it fast)
SEED = 0
B_SELL_SURPLUS = True                    # CHANGED: setup B keeps the plant's unused output on the grid
USE_HOURLY_VRE = True                    # CHANGED: hourly wind/solar availability from the ICARUS files

AF = {}                                  # CHANGED: {"wind"/"solar": hours x zones availability}, filled by load_icarus


# ----------------------------- data loading -----------------------------
def demo_data():
    """Tiny synthetic system so you can test the code before touching ICARUS."""
    zones = ["Z1", "Z2", "Z3", "Z4"]
    blocks = pd.DataFrame([
        # zone, fuel, cap MW, cost $/MWh, tCO2/MWh
        ("Z1", "nuclear", 3000, 8, 0.0), ("Z1", "coal", 1500, 30, 1.0),
        ("Z2", "gas", 3000, 40, 0.40), ("Z3", "gas", 2500, 45, 0.45),
        ("Z4", "gas", 2500, 60, 0.55), ("Z4", "oil", 800, 150, 0.75),
    ], columns=["zone", "fuel", "cap", "cost", "co2"])
    lines = pd.DataFrame([("Z1", "Z2", 1500), ("Z2", "Z3", 1500),
                          ("Z3", "Z4", 800), ("Z1", "Z4", 600)], columns=["a", "b", "cap"])
    t = np.arange(N_HOURS)
    shape = 1 + 0.25 * np.sin(2 * np.pi * (t % 24 - 14) / 24)
    base = {"Z1": 1500, "Z2": 2500, "Z3": 2000, "Z4": 2800}
    load = pd.DataFrame({z: base[z] * shape for z in zones})
    return blocks, lines, load, "Z1"            # last item = zone of the data center


def load_icarus(folder="data/PJM 21 Zone"):
    global AF
    gens = pd.read_csv(f"{folder}/generators.csv")
    lines = pd.read_csv(f"{folder}/lines.csv")
    load = pd.read_csv(f"{folder}/load_profiles_zone.csv")
    tech = pd.read_csv(f"{folder}/tech_cost_ef_elcc.csv").set_index("Tech")

    # ---- load: four one-week slices (Jan 15, Apr 15, Jul 15, Oct 15 starts) = 672 hours ----
    zones = [c for c in load.columns if c not in ("Time", "Month", "Day", "Hour")]
    starts = [24 * 14, 24 * 104, 24 * 195, 24 * 287]
    idx = np.concatenate([np.arange(s, s + 168) for s in starts])
    load = pd.concat([load[zones].iloc[s:s + 168] for s in starts], ignore_index=True)
    assert len(load) == N_HOURS

    # ---- CHANGED: hourly wind/solar availability for the same rows (files are 8,760 rows,
    #      same hour-of-year order as the load file; their "Day" column is day-of-year) ----
    AF = {}
    if USE_HOURLY_VRE:
        for fuel, fname in (("solar", "spv_af.csv"), ("wind", "lbw_af.csv")):
            af = pd.read_csv(f"{folder}/{fname}")
            assert len(af) == 8760 and set(zones) <= set(af.columns), fname
            AF[fuel] = af[zones].iloc[idx].reset_index(drop=True)

    # ---- generators: keep PJM zones, drop not-yet-built or retired units ----
    gens = gens[gens["Zone_21"].isin(zones)].copy()
    online = pd.to_numeric(gens["On Line Year"], errors="coerce")
    retire = pd.to_numeric(gens["Retirement Year"], errors="coerce")
    gens = gens[(online.isna() | (online <= 2026)) & ~(retire <= 2026)]

    # PlantType text -> (fuel label, row name in tech_cost_ef_elcc.csv).
    # The tech codes below are GUESSES except COAL and BIO; fix after the printout.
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
        return "other", None                # storage, pumped storage, fuel cells: left out
    # Rough average capacity factors for wind/solar/hydro (placeholders; verify)
    VRE_CF = {"wind": 0.35, "solar": 0.25, "hydro": 0.40}

    gens[["fuel", "tech"]] = gens["PlantType"].apply(lambda x: pd.Series(classify(x)))
    print(gens.groupby(["PlantType", "fuel"])["Capacity (MW)"].sum().round(0))
    print("tech rows available:", list(tech.index))

    rows = []
    for (zone, fuel), d in gens.groupby(["Zone_21", "fuel"]):
        cap = d["Capacity (MW)"].sum()
        t = d["tech"].iloc[0]
        if fuel in VRE_CF:                       # zero-cost
            if fuel in AF:                       # CHANGED: nameplate; run() applies the hourly factor
                rows.append((zone, fuel, cap, 0.0, 0.0))
            else:                                # flat derate by average CF (hydro, or hourly switch off)
                rows.append((zone, fuel, cap * VRE_CF[fuel], 0.0, 0.0))
        elif t is not None and t in tech.index:  # thermal: cost and CO2 from tech file
            rows.append((zone, fuel, cap, tech.loc[t, "Var_Cost"], tech.loc[t, "EF"]))
        elif fuel != "other":
            print(f"DROPPED (no tech match): {zone} {fuel} {cap:.0f} MW")
    blocks = pd.DataFrame(rows, columns=["zone", "fuel", "cap", "cost", "co2"])

    # ---- lines: keep PJM-internal pairs; the model uses one symmetric limit ----
    lines = lines[lines.Zone1.isin(zones) & lines.Zone2.isin(zones)].copy()
    lines["cap"] = lines[["Cap_Z1_to_Z2_MW", "Cap_Z2_to_Z1_MW"]].min(axis=1)
    lines = lines.rename(columns={"Zone1": "a", "Zone2": "b"})[["a", "b", "cap"]]

    return blocks, lines, load, "PL"   # "PL" = PPL zone; holds 2,494 MW of nuclear = Susquehanna


# ----------------------------- one-hour LP -----------------------------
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


# ----------------------------- CHANGED: helpers -----------------------------
def cap_by_hour(blocks, n_hours):
    """Hours x blocks capacity matrix: nameplate, times the hourly availability for wind/solar."""
    base = blocks.cap.values.astype(float)
    M = np.tile(base, (n_hours, 1))
    for j, (z, f) in enumerate(zip(blocks.zone.values, blocks.fuel.values)):
        if f in AF:
            M[:, j] = base[j] * AF[f][z].values[:n_hours]
    return M


def system_B(b, plant, dc_avg, share):
    """Setup B grid. b = blocks with the plant carved out, plant = one-row template of the plant.
    Original behaviour (switch off): the plant leaves the grid completely.
    With B_SELL_SURPLUS: the plant stays as a block holding only the output the data center does
    NOT take (PLANT_MW - (1 - share) x dc_avg), so that energy is still sold to the grid.
    Returns (blocks, plant_row or None)."""
    if not B_SELL_SURPLUS:
        return b, None
    p = plant.copy()
    p["cap"] = max(0.0, PLANT_MW - (1 - share) * dc_avg)
    return pd.concat([b, p], ignore_index=True), len(b)


# ----------------------------- run one scenario -----------------------------
def run(blocks, lines, load, extra_load, plant_row, outage):
    """blocks: generator blocks (plant_row = index of the plant block or None).
    extra_load: DataFrame (hours x zones) of added data-center load.
    outage: boolean array, True = plant offline that hour."""
    zones = list(load.columns); zi = {z: i for i, z in enumerate(zones)}
    zone_idx = blocks.zone.map(zi).values
    la, lb = lines.a.map(zi).values, lines.b.map(zi).values
    capM = cap_by_hour(blocks, len(load))                       # CHANGED: hourly capacities
    out = dict(cost=0.0, shed=0.0, co2=0.0, other_pay=0.0, dc_pay=0.0, lmp_dc=[], plant_mwh=0.0)
    for t in range(len(load)):
        cap = capM[t].copy()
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
        out["dc_pay"] += (lmp * extra_load.iloc[t].values).sum()  # CHANGED: what the DC itself pays at LMP for its grid draw
        out["lmp_dc"].append(lmp)
    out["lmp_mean"] = float(np.mean(out["lmp_dc"]))
    del out["lmp_dc"], out["plant_mwh"]
    return out


def main(demo, out="results.csv"):
    blocks, lines, load, dc_zone = demo_data() if demo else load_icarus()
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

    dc_avg = DC_MW * LOAD_FACTOR
    dc_full = zero.copy(); dc_full[dc_zone] = dc_avg     # DC fully on grid
    dc_B = zero.copy()                                   # co-located: small grid draw...
    dc_B[dc_zone] = GRID_SHARE * dc_avg
    dc_B.loc[outage, dc_zone] = DC_MW                    # ...full 1000 MW when plant is out
    B_blocks, B_row = system_B(b, plant, dc_avg, GRID_SHARE)   # CHANGED

    results = {}
    for label, o in [("no outages", no_out), (f"outage {OUTAGE_FRAC:.0%}", outage)]:
        base = run(with_plant, lines, load, zero, plant_row, o)
        A = run(with_plant, lines, load, dc_full, plant_row, o)
        # B: with no outages the DC just draws its contract share
        dcB = dc_B.copy()
        if not o.any():
            dcB[dc_zone] = GRID_SHARE * dc_avg
        B = run(B_blocks, lines, load, dcB, B_row, o)    # CHANGED: B_row (None = plant fully removed)
        for gname, gcost, gco2 in [("C_gas", GAS_COST, GAS_CO2), ("C_clean", 0.0, 0.0)]:
            new = pd.DataFrame([(dc_zone, gname, DC_MW, gcost, gco2)], columns=b.columns)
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
    df["dc_pay_$M"] = df["dc_pay"] / 1e6                 # CHANGED: the DC's own energy bill (used by allocation.py)
    print(df[["d_other_pay_$M", "dc_pay_$M", "d_CO2_kt", "shed_MWh", "lmp_mean"]].round(2).to_string())
    df.to_csv(out)

    fb = df.loc[("outage 5%", "B_coloc")] - df.loc[("no outages", "B_coloc")]
    print("Fallback effect on B (outage minus no-outage, raw): "
        f"other_pay = ${fb['other_pay']/1e6:.2f}M, CO2 = {fb['co2']/1e3:.1f} kt, "
        f"shed = {fb['shed']:.0f} MWh")
    # CHANGED: with B_SELL_SURPLUS the leftover plant row also goes offline in outage hours, so the raw
    # difference above mixes two things. This version is measured against the base run of each label:
    # FIXED: the DC-caused fallback effect is B minus A in the same outage state (both lose the plant, same baseline)
    fbn = df.loc[("outage 5%", "B_coloc")] - df.loc[("outage 5%", "A_grid")]
    print("DC-caused fallback effect (B minus A, same outage state): "
        f"other_pay = ${fbn['other_pay']/1e6:.2f}M, CO2 = {fbn['co2']/1e3:.1f} kt")
    return df


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--demo", action="store_true")
    main(p.parse_args().demo)