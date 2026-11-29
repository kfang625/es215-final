"""Sweep gas price, plant outage share and grid share. Run next to colocation_dcopf.py.
   python sweep.py --demo     (test)      python sweep.py     (ICARUS data)

CHANGED vs. the original: setup B now builds its grid with m.system_B (plant keeps its unused
output on the grid when m.B_SELL_SURPLUS is on), and main() takes an output path and returns df."""
import argparse
import numpy as np
import pandas as pd
import colocation_dcopf as m

GAS_MULT = [0.5, 1.0, 2.0]       # multiplier on gas variable cost (fuel price proxy)
OUTAGE   = [0.0, 0.05, 0.15]     # share of hours the plant is offline
SHARE    = [0.0, 0.10, 0.50]     # setup B: share of DC load drawn from grid


def main(demo, out_path="sweep_results.csv"):
    blocks, lines, load, dc_zone = m.demo_data() if demo else m.load_icarus()
    load = load.iloc[:m.N_HOURS].reset_index(drop=True)
    zero = pd.DataFrame(0.0, index=load.index, columns=load.columns)
    dc_avg = m.DC_MW * m.LOAD_FACTOR
    dc_full = zero.copy(); dc_full[dc_zone] = dc_avg
    u = np.random.default_rng(m.SEED).random(len(load))   # same draws -> outage sets are nested
    recs = []

    for gm in GAS_MULT:
        b = blocks.copy().reset_index(drop=True)
        b["cost"] = b["cost"].astype(float)
        gas = b.fuel.isin(["gas", "gas_cc", "gas_ct"])
        b.loc[gas, "cost"] *= gm
        k = b[(b.zone == dc_zone) & (b.fuel == "nuclear")].index[0]
        plant = b.loc[[k]].copy(); plant["cap"] = m.PLANT_MW
        b.loc[k, "cap"] -= m.PLANT_MW
        with_plant = pd.concat([b, plant], ignore_index=True)
        pr = len(with_plant) - 1

        for of in OUTAGE:
            out = u < of
            base = m.run(with_plant, lines, load, zero, pr, out)
            res = {("A_grid", np.nan): m.run(with_plant, lines, load, dc_full, pr, out)}
            for name, cost, co2 in [("C_gas", m.GAS_COST * gm, m.GAS_CO2), ("C_clean", 0.0, 0.0)]:
                new = pd.DataFrame([(dc_zone, name, m.DC_MW, cost, co2)], columns=b.columns)
                res[(name, np.nan)] = m.run(pd.concat([with_plant, new], ignore_index=True),
                                            lines, load, dc_full, pr, out)
            for sh in SHARE:
                dcB = zero.copy(); dcB[dc_zone] = sh * dc_avg
                dcB.loc[out, dc_zone] = m.DC_MW              # fallback: full draw when plant is out
                Bb, Br = m.system_B(b, plant, dc_avg, sh)    # CHANGED
                res[("B_coloc", sh)] = m.run(Bb, lines, load, dcB, Br, out)
            for (case, sh), r in res.items():
                recs.append(dict(gas_mult=gm, outage=of, share=sh, case=case,
                                 d_other_pay_M=(r["other_pay"] - base["other_pay"]) / 1e6,
                                 d_CO2_kt=(r["co2"] - base["co2"]) / 1e3,
                                 shed_MWh=r["shed"],
                                 raw_pay_M=r["other_pay"] / 1e6, raw_CO2_kt=r["co2"] / 1e3))
            print(f"done gas x{gm}, outage {of:.0%}", flush=True)

    df = pd.DataFrame(recs)
    df.to_csv(out_path, index=False)
    pd.set_option("display.width", 160)

    print("\n=== RANGES over the whole sweep (min / median / max) ===")
    g = df.groupby("case")[["d_other_pay_M", "d_CO2_kt", "shed_MWh"]].agg(["min", "median", "max"])
    print(g.round(1).to_string())

    print("\n=== B_coloc: change in other customers' cost ($M), gas x1 ===")
    sub = df[(df.case == "B_coloc") & (df.gas_mult == 1.0)]
    print(sub.pivot(index="share", columns="outage", values="d_other_pay_M").round(1).to_string())
    print("\n=== B_coloc: change in CO2 (kt), gas x1 ===")
    print(sub.pivot(index="share", columns="outage", values="d_CO2_kt").round(1).to_string())

    print("\n=== FALLBACK increment for B: extra cost/CO2 caused by the full-1000 MW draw during outages ===")
    Bf = df[df.case == "B_coloc"].copy()
    for c in ["raw_pay_M", "raw_CO2_kt"]:
        Bf["fb_" + c] = Bf[c] - Bf.groupby(["gas_mult", "share"])[c].transform("first")
    f1 = Bf[Bf.gas_mult == 1.0]
    print("other customers' cost ($M):"); print(f1.pivot(index="share", columns="outage", values="fb_raw_pay_M").round(2).to_string())
    print("CO2 (kt):"); print(f1.pivot(index="share", columns="outage", values="fb_raw_CO2_kt").round(1).to_string())

    print("\n=== B minus A (positive = co-location is worse than staying on the grid) ===")
    A = df[df.case == "A_grid"].set_index(["gas_mult", "outage"])
    B = df[df.case == "B_coloc"].set_index(["gas_mult", "outage", "share"])
    d = B[["d_other_pay_M", "d_CO2_kt"]].copy()
    d["d_other_pay_M"] -= A["d_other_pay_M"].reindex(d.index.droplevel("share")).values
    d["d_CO2_kt"] -= A["d_CO2_kt"].reindex(d.index.droplevel("share")).values
    print(d.round(1).to_string())
    return df


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--demo", action="store_true")
    main(p.parse_args().demo)
