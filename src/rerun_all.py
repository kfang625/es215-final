"""Run the model under four switch settings so each change can be seen on its own.
   python rerun_all.py main              -> out/<variant>/results.csv  (all four variants, ~20 s each)
   python rerun_all.py sweep V0 V3       -> out/<variant>/sweep_results.csv for the named variants
Variants:  V0 = original behaviour | V1 = B sells surplus only | V2 = hourly wind/solar only | V3 = both
Run from the folder that contains data/PJM 21 Zone."""
import contextlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import colocation_dcopf as m
import sweep as sw

VARIANTS = {"V0": (False, False), "V1": (True, False), "V2": (False, True), "V3": (True, True)}


def go(kind, names):
    for name in names:
        m.B_SELL_SURPLUS, m.USE_HOURLY_VRE = VARIANTS[name]
        os.makedirs(f"out/{name}", exist_ok=True)
        with open(f"out/{name}/{kind}.log", "w") as log, contextlib.redirect_stdout(log):
            if kind == "main":
                m.main(False, out=f"out/{name}/results.csv")
            else:
                sw.main(False, out_path=f"out/{name}/sweep_results.csv")
        print("finished", kind, name, flush=True)


if __name__ == "__main__":
    kind = sys.argv[1]
    go(kind, sys.argv[2:] or list(VARIANTS))
