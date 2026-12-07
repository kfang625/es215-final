"""
clean_variants.py  -  how much does the "new clean unit" assumption matter?

Reruns ONLY the C_clean setup (new unit in the data-center zone, DC fully on the grid) under
alternative assumptions, one factor at a time, and compares each to the base (no DC), to A_grid and
to C_gas. Uses colocation_dcopf.py unchanged except for the dc_pay patch.

    python clean_variants.py --demo     # synthetic 4-zone system: checks the code runs, numbers meaningless
    python clean_variants.py            # ICARUS 21-zone data

What each variant changes (the LP sees only: capacity by hour, $/MWh, tCO2/MWh):
  availability  -> capacity of the block each hour (flat derate, or the hourly wind/solar file)
  marginal cost -> the block's $/MWh in the dispatch LP (fuel + variable O&M)
  CO2           -> the block's tCO2/MWh. Set to LIFECYCLE values here so the accounting is not zero.
  sizing        -> nameplate MW (1,000 MW "as coded" vs sized to match the DC's average energy)
  ELCC          -> NOT in the LP. Used for the capacity side (accredited MW vs the DC's obligation).
  build/run cost-> NOT in the LP (it is the DC's own cost). Computed only where a sourced range exists.

Caveat on CO2: the new unit is counted at lifecycle tCO2/MWh, but the rest of the grid is counted at
operational tCO2/MWh (that is what the tech file holds). So "net change" is slightly harsh on the
clean unit. The size of that asymmetry is shown in the lifecycle-only rows.
"""
import argparse
import numpy as np
import pandas as pd
import colocation_dcopf as m

# ------------------------------- inputs (each has a source or is flagged) -------------------------------
CAP_PRICE = 325.0          # $/MW-day, BRA cap used in capacity.py (valuation, not a bill)
FPR = 0.9401               # 2028/29 forecast pool requirement per unit of peak (published)
DC_PEAK = 1000.0           # MW, DC obligation basis
GEN_RATE, GEN_YEARS = 0.08, 60   # PLACEHOLDER discount rate / life for the unit's own LCOE; use the DC's real cost of capital
NUC_CAPEX = (5250, 7750)   # $/kW overnight, INL GAIN 2024 large reactor range
NUC_OPCOST = (26, 40)      # $/MWh all-in operating cost, INL GAIN 2024 (includes fuel)

# lifecycle gCO2e/kWh medians -> t/MWh (IPCC AR5 medians: nuclear 12, onshore wind 11, utility PV 48, gas CC 490)
LC = dict(nuclear=0.012, wind=0.011, solar=0.048)

# ELCC class ratings, PJM 2028/29 (capacity.py): nuclear .96, onshore wind .34, tracking solar .10
ELCC = dict(nuclear=0.96, wind=0.34, solar=0.10)


def crf(r, n):
    return r * (1 + r) ** n / ((1 + r) ** n - 1)


def profile(kind, dc_zone, n):
    """Hourly availability (0-1) for the new wind/solar unit: the ICARUS file for the DC zone, or a
    synthetic shape in --demo mode (no files). Returns an array of length n."""
    if kind in m.AF:
        return m.AF[kind][dc_zone].values[:n].astype(float)
    t = np.arange(n)
    if kind == "solar":
        return np.clip(np.sin(np.pi * ((t % 24) - 6) / 12), 0, None) * 0.5     # mean ~0.16, demo only
    return np.clip(0.35 + 0.25 * np.sin(2 * np.pi * (t % 168) / 168), 0, 1)     # demo only


def variants(dc_zone, n, dc_avg):
    """Each entry: name, class, nameplate MW, availability (float or hourly array), $/MWh, tCO2/MWh."""
    wind, solar = profile("wind", dc_zone, n), profile("solar", dc_zone, n)
    V = []
    add = lambda *a, **k: V.append(dict(zip(("name", "cls", "mw", "avail", "cost", "co2"), a), **k))
    # 0. exactly what the current code does
    add("0 as coded (1000MW, $0, 0 CO2, 100% avail)", "nuclear", 1000, 1.0, 0.0, 0.0)
    # availability / reality of the unit, one factor at a time
    add("1 availability 93% (ATB nuclear CF)", "nuclear", 1000 * 0.93, 1.0, 0.0, 0.0)
    add("2 marginal cost $7.5/MWh (fuel+fee)", "nuclear", 1000, 1.0, 7.5, 0.0)
    add("3 lifecycle CO2 only (12 g/kWh)", "nuclear", 1000, 1.0, 0.0, LC["nuclear"])
    add("4 nuclear, all three together", "nuclear", 1000 * 0.93, 1.0, 7.5, LC["nuclear"])
    # other clean technologies, sized to match the DC's average energy (not 1,000 MW)
    add("5 wind, energy-matched, lifecycle CO2", "wind", dc_avg / wind.mean(), wind, 0.0, LC["wind"])
    add("6 solar, energy-matched, lifecycle CO2", "solar", dc_avg / solar.mean(), solar, 0.0, LC["solar"])
    # pessimistic-but-plausible price for a clean unit that is NOT marginal-cost-free
    add("7 high marginal cost $40/MWh, 93% avail", "nuclear", 1000 * 0.93, 1.0, 40.0, LC["nuclear"])
    return V


def own_cost(v):
    """$/MWh delivered for the DC's own unit. Only nuclear has a sourced range in this project."""
    if v["cls"] != "nuclear":
        return (np.nan, np.nan)
    cf = 0.93
    f = crf(GEN_RATE, GEN_YEARS)
    lo = NUC_CAPEX[0] * 1000 * f / (8760 * cf) + NUC_OPCOST[0]
    hi = NUC_CAPEX[1] * 1000 * f / (8760 * cf) + NUC_OPCOST[1]
    return (lo, hi)


def main(demo, out="clean_variants.csv"):
    blocks, lines, load, dc_zone = m.demo_data() if demo else m.load_icarus()
    load = load.iloc[:m.N_HOURS].reset_index(drop=True)
    n = len(load)
    ann = 8760 / n
    zero = pd.DataFrame(0.0, index=load.index, columns=load.columns)
    dc_avg = m.DC_MW * m.LOAD_FACTOR
    dc_full = zero.copy(); dc_full[dc_zone] = dc_avg
    no_out = np.zeros(n, bool)

    b = blocks.copy().reset_index(drop=True)
    k = b[(b.zone == dc_zone) & (b.fuel == "nuclear")].index[0]
    plant = b.loc[[k]].copy(); plant["cap"] = m.PLANT_MW
    b.loc[k, "cap"] -= m.PLANT_MW
    with_plant = pd.concat([b, plant], ignore_index=True)
    prow = len(with_plant) - 1

    base = m.run(with_plant, lines, load, zero, prow, no_out)
    ref = {"A_grid": m.run(with_plant, lines, load, dc_full, prow, no_out)}
    for gname, cost, co2 in [("C_gas", m.GAS_COST, m.GAS_CO2)]:
        new = pd.DataFrame([(dc_zone, gname, m.DC_MW, cost, co2)], columns=b.columns)
        ref[gname] = m.run(pd.concat([with_plant, new], ignore_index=True), lines, load, dc_full, prow, no_out)

    rows = []
    def record(name, r, v=None):
        d = dict(case=name,
                 dc_pay_M=r["dc_pay"] * ann / 1e6,
                 d_other_pay_M=(r["other_pay"] - base["other_pay"]) * ann / 1e6,
                 d_CO2_kt=(r["co2"] - base["co2"]) * ann / 1e3,
                 shed_MWh=r["shed"] * ann, lmp_mean=r["lmp_mean"])
        if v is not None:
            accr = v["mw"] * ELCC[v["cls"]]
            req = DC_PEAK * FPR
            gap = max(0.0, req - accr)
            lo, hi = own_cost(v)
            d.update(nameplate_MW=v["mw"], accredited_MW=accr, capacity_gap_MW=gap,
                     gap_value_M_yr=gap * CAP_PRICE * 365 / 1e6,
                     own_LCOE_lo=lo, own_LCOE_hi=hi)
        rows.append(d)

    for nm, r in ref.items():
        record(nm + " (reference)", r)
    for v in variants(dc_zone, n, dc_avg):
        fuel = "new_" + v["name"][:1]
        if not np.isscalar(v["avail"]):                      # hourly profile -> register for cap_by_hour
            m.AF[fuel] = pd.DataFrame({dc_zone: v["avail"]})
        new = pd.DataFrame([(dc_zone, fuel, v["mw"], v["cost"], v["co2"])], columns=b.columns)
        r = m.run(pd.concat([with_plant, new], ignore_index=True), lines, load, dc_full, prow, no_out)
        m.AF.pop(fuel, None)
        record(v["name"], r, v)

    df = pd.DataFrame(rows).set_index("case")
    # differences vs the as-coded row show what each assumption is worth
    key = [c for c in df.index if c.startswith("0 as coded")][0]
    for c in ("d_other_pay_M", "d_CO2_kt"):
        df[c + "_vs_asCoded"] = df[c] - df.loc[key, c]
    pd.set_option("display.width", 250)
    print(df[["dc_pay_M", "d_other_pay_M", "d_CO2_kt", "shed_MWh"]].round(2).to_string())
    print()
    print(df[["nameplate_MW", "accredited_MW", "capacity_gap_MW", "gap_value_M_yr",
              "own_LCOE_lo", "own_LCOE_hi"]].dropna(how="all").round(1).to_string())
    df.to_csv(out)
    return df


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--demo", action="store_true")
    main(p.parse_args().demo)
