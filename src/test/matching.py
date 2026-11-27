# # # import pandas as pd
# # # from pandapower.converter.matpower import from_mpc

# # # CASE_PATH = "data/raw/case_pjm.m"
# # # PLANT_PATH = "data/raw/pjm_plant.csv"

# # # net = from_mpc(CASE_PATH, f_hz=60)
# # # plants = pd.read_csv(PLANT_PATH)

# # # nuclear = plants[
# # #     plants["type"].astype(str).str.lower() == "nuclear"
# # # ].copy()

# # # def find_candidates(table, table_name, pg, pmax):
# # #     if table.empty:
# # #         return

# # #     # Match current output and capacity within 0.1 MW
# # #     mask = (
# # #         (table["p_mw"] - pg).abs() < 0.1
# # #     ) & (
# # #         (table["max_p_mw"] - pmax).abs() < 0.1
# # #     )

# # #     matches = table.loc[mask]

# # #     if not matches.empty:
# # #         print(f"\n  Candidates in net.{table_name}:")
# # #         cols = [
# # #             "bus", "p_mw", "min_p_mw", "max_p_mw"
# # #         ]
# # #         print(matches[cols].to_string())

# # # for _, plant in nuclear.iterrows():
# # #     print(
# # #         f"\nPlant {int(plant.plant_id)} | "
# # #         f"bus {int(plant.bus_id)} | "
# # #         f"Pg {plant.Pg} | Pmax {plant.Pmax} | "
# # #         f"Pmin {plant.Pmin}"
# # #     )

# # #     find_candidates(
# # #         net.gen, "gen", plant.Pg, plant.Pmax
# # #     )
# # #     find_candidates(
# # #         net.sgen, "sgen", plant.Pg, plant.Pmax
# # #     )

import pandas as pd
from pandapower.converter.matpower import from_mpc

net = from_mpc("data/raw/case_pjm.m", f_hz=60)
plants = pd.read_csv("data/raw/pjm_plant.csv")

nuclear = plants[
    plants["type"].astype(str).str.lower() == "nuclear"
].copy()

rows = []

for _, plant in nuclear.iterrows():
    # Match the metadata Pmin to net.gen min_p_mw
    matches = net.gen[
        (net.gen["min_p_mw"] - plant["Pmin"]).abs() < 0.01
    ]

    for gen_idx, gen in matches.iterrows():
        rows.append({
            "plant_id": plant["plant_id"],
            "metadata_bus": plant["bus_id"],
            "gen_idx": gen_idx,
            "network_bus": gen["bus"],
            "Pg_metadata": plant["Pg"],
            "Pg_network": gen["p_mw"],
            "Pmin_metadata": plant["Pmin"],
            "Pmin_network": gen["min_p_mw"],
            "Pmax_metadata": plant["Pmax"],
            "Pmax_network": gen["max_p_mw"],
        })

mapping = pd.DataFrame(rows)

# print(mapping.to_string(index=False))
# print("\nNumber of metadata records:", len(nuclear))
# print("Number of matched records:", mapping["plant_id"].nunique())
# print("Number of candidate matches:", len(mapping))

import pandas as pd
from pandapower.converter.matpower import from_mpc

CASE_PATH = "data/raw/case_pjm.m"
PLANT_PATH = "data/raw/pjm_plant.csv"

net = from_mpc(CASE_PATH, f_hz=60)
plants = pd.read_csv(PLANT_PATH)

nuclear = plants[
    plants["type"].astype(str).str.lower() == "nuclear"
].copy()

# print("Pandapower generator records:")
# print(
#     net.gen.loc[
#         net.gen.index.isin(
#             [2, 3, 43, 50, 184, 194, 195]
#         ),
#         ["bus", "p_mw", "min_p_mw", "max_p_mw"]
#     ]
# )

import re
import pandas as pd

CASE_PATH = "data/raw/case_pjm.m"

with open(CASE_PATH, "r") as f:
    content = f.read()

# Extract the mpc.gen matrix
match = re.search(
    r"mpc\.gen\s*=\s*\[(.*?)\];",
    content,
    re.DOTALL
)

if not match:
    raise ValueError("Could not find mpc.gen matrix")

rows = []

for line in match.group(1).splitlines():
    line = line.split("%")[0].strip()
    if not line:
        continue

    values = [
        float(x)
        for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", line)
    ]

    if values:
        rows.append(values)

raw_gen = pd.DataFrame(rows)

raw_gen.columns = [
    "bus", "Pg", "Qg", "Qmax", "Qmin",
    "Vg", "mBase", "status", "Pmax", "Pmin"
]

# Nuclear metadata
plants = pd.read_csv("data/raw/pjm_plant.csv")
nuclear = plants[
    plants["type"].astype(str).str.lower() == "nuclear"
].copy()

# Match raw MATPOWER rows by Pmin, Pmax, and Pg
results = []

for _, plant in nuclear.iterrows():
    matches = raw_gen[
    ((raw_gen["Pmin"] - plant["Pmin"]).abs() < 0.01)
    & ((raw_gen["Pmax"] - plant["Pmax"]).abs() < 0.01)
    & ((raw_gen["Pg"] - plant["Pg"]).abs() < 0.01)
    ]

    for idx, gen in matches.iterrows():
        results.append({
            "plant_id": plant["plant_id"],
            "metadata_bus": plant["bus_id"],
            "raw_row": idx,
            "raw_bus": gen["bus"],
            "Pg": gen["Pg"],
            "Pmin": gen["Pmin"],
            "Pmax": gen["Pmax"],
        })

raw_mapping = pd.DataFrame(results)
# print(raw_mapping.to_string(index=False))

# print("BREAK")

tol = 1e-3

online = raw_gen[raw_gen["status"] == 1].copy()
online["exceeds_pmax"] = online["Pg"] > online["Pmax"] + tol
online["excess_mw"] = online["Pg"] - online["Pmax"]
online["pg_to_pmax"] = online["Pg"] / online["Pmax"]

# print("Online generators:", len(online))
# print("Generators exceeding Pmax:", online["exceeds_pmax"].sum())
# print(
#     "Share exceeding Pmax:",
#     f"{online['exceeds_pmax'].mean():.1%}"
# )

# print("\nLargest violations:")
# print(
#     online.loc[online["exceeds_pmax"]]
#     .sort_values("pg_to_pmax", ascending=False)
#     [["bus", "Pg", "Pmax", "excess_mw", "pg_to_pmax"]]
#     .head(20)
# )

# print("Base MVA:")
# print(re.search(r"mpc\.baseMVA\s*=\s*([^;]+);", content).group(1))

# print("\nComments before mpc.gen:")
# print(content[max(0, match.start() - 1500):match.start()])

# print("BREAK 2")

# import numpy as np

# online = raw_gen.loc[raw_gen["status"] == 1].copy()
# online = online.loc[online["Pmax"] > 0].copy()

# online["ratio"] = online["Pg"] / online["Pmax"]
# online["excess_mw"] = online["Pg"] - online["Pmax"]

# print("Ratio distribution:")
# print(online["ratio"].describe(percentiles=[.1, .25, .5, .75, .9, .95, .99]))

# print("\nMost common ratios (rounded to 3 decimals):")
# print(
#     online["ratio"].round(3)
#     .value_counts()
#     .head(20)
# )

# print("\nGenerators grouped by ratio range:")
# bins = [0, 0.5, 0.9, 1.0, 1.1, 1.25, 1.5, 2, 3, 5, np.inf]
# print(
#     pd.cut(online["ratio"], bins=bins)
#     .value_counts()
#     .sort_index()
# )

# nuclear_raw_rows = mapping["raw_row"].tolist()

# print(
#     online.loc[
#         online.index.isin(nuclear_raw_rows),
#         ["bus", "Pg", "Pmax", "Pmin", "ratio", "excess_mw"]
#     ].to_string()
# )

# gen_match = re.search(
#     r"mpc\.gen\s*=\s*\[(.*?)\];",
#     content,
#     re.DOTALL
# )

# print(content[max(0, gen_match.start() - 1000):gen_match.start() + 300])

# print("BREAK 3")

nuclear = plants[
    plants["type"].astype(str).str.lower().eq("nuclear")
].copy()

nuclear_raw_mapping = []

for _, p in nuclear.iterrows():
    mask = (
        (raw_gen["Pg"] - p["Pg"]).abs().lt(0.01)
        & (raw_gen["Pmax"] - p["Pmax"]).abs().lt(0.01)
        & (raw_gen["Pmin"] - p["Pmin"]).abs().lt(0.01)
    )

    matches = raw_gen.loc[mask]

    for raw_idx, g in matches.iterrows():
        nuclear_raw_mapping.append({
            "plant_id": p["plant_id"],
            "metadata_bus": p["bus_id"],
            "raw_row": raw_idx,
            "raw_bus": g["bus"],
            "Pg": g["Pg"],
            "Pmin": g["Pmin"],
            "Pmax": g["Pmax"],
            "ratio": g["Pg"] / g["Pmax"] if g["Pmax"] > 0 else None
        })

nuclear_raw_mapping = pd.DataFrame(nuclear_raw_mapping)

# print(nuclear_raw_mapping.to_string(index=False))
# print("\nUnique plants matched:",
#       nuclear_raw_mapping["plant_id"].nunique(), "/", len(nuclear))

online = raw_gen.loc[
    (raw_gen["status"] == 1) & (raw_gen["Pmax"] > 0)
].copy()

online["ratio"] = online["Pg"] / online["Pmax"]
online["excess_mw"] = online["Pg"] - online["Pmax"]

extreme = online.loc[online["ratio"] > 2].copy()

# print(
#     extreme[
#         ["bus", "Pg", "Pmax", "Pmin", "mBase", "status", "ratio"]
#     ]
#     .sort_values("ratio", ascending=False)
#     .to_string()
# )

# print(
#     nuclear_raw_mapping[
#         ["plant_id", "raw_bus", "Pg", "Pmax", "ratio"]
#     ].to_string(index=False)
# )

# print(
#     raw_gen.loc[
#         nuclear_raw_mapping["raw_row"],
#         ["bus", "Pg", "mBase", "Pmax", "Pmin"]
#     ].to_string()
# )

nuclear_check = nuclear_raw_mapping.copy()

nuclear_check["mBase"] = [
    raw_gen.loc[i, "mBase"]
    for i in nuclear_check["raw_row"]
]

nuclear_check["mBase_to_Pmax"] = (
    nuclear_check["mBase"] / nuclear_check["Pmax"]
)

# print(
#     nuclear_check[
#         ["plant_id", "raw_bus", "Pg", "Pmax", "mBase",
#          "ratio", "mBase_to_Pmax"]
#     ].to_string(index=False)
# )

# print("BREAK 4")

online = raw_gen.loc[
    (raw_gen["status"] == 1) & (raw_gen["mBase"] > 0)
].copy()

online["Pg_to_mBase"] = online["Pg"] / online["mBase"]
online["Pmax_to_mBase"] = online["Pmax"] / online["mBase"]
online["Pg_to_Pmax"] = online["Pg"] / online["Pmax"]

# print("Pg / mBase distribution:")
# print(online["Pg_to_mBase"].describe(
#     percentiles=[.1, .25, .5, .75, .9, .95, .99]
# ))

# print("\nMost common Pg / mBase ratios:")
# print(online["Pg_to_mBase"].round(3).value_counts().head(20))

# print("\nPmax / mBase distribution:")
# print(online["Pmax_to_mBase"].describe())

# print("BREAK 5")

online = raw_gen.loc[
    (raw_gen["status"] == 1) & (raw_gen["mBase"] > 0)
].copy()

online["Pg_to_mBase"] = online["Pg"] / online["mBase"]
online["Pg_to_Pmax"] = online["Pg"] / online["Pmax"].replace(0, float("nan"))
online["exceeds_Pmax"] = online["Pg"] > online["Pmax"] + 0.001

# Compare generators above and below their Pmax
# print(
#     online.groupby("exceeds_Pmax")[
#         ["Pg_to_mBase", "Pg_to_Pmax", "Pmax", "mBase"]
#     ].agg(["count", "median", "mean", "min", "max"]).round(4)
# )

# # Inspect units whose Pg exceeds Pmax substantially
# print(
#     online.loc[online["Pg_to_Pmax"] > 1.1, [
#         "bus", "Pg", "Pmin", "Pmax", "mBase",
#         "Pg_to_mBase", "Pg_to_Pmax"
#     ]].sort_values("Pg_to_Pmax", ascending=False).head(20)
# )

# print("BREAK 6")

plant = pd.read_csv("data/raw/pjm_plant.csv")

# Buses with the largest Pg/Pmax mismatches
extreme_buses = (
    online.loc[online["Pg_to_Pmax"] > 1.1, "bus"]
    .unique()
)

# print("Plant metadata columns:")
# print(plant.columns.tolist())

# print("\nPlant types:")
# print(plant["type"].value_counts(dropna=False))

# print("\nMetadata for generators with Pg/Pmax > 1.1:")
# print(
#     plant.loc[
#         plant["bus_id"].isin(extreme_buses),
#         ["plant_id", "bus_id", "type", "Pg", "Pmax", "Pmin"]
#     ].sort_values("bus_id").to_string(index=False)
# )

# print("BREAK 7")

online = online.merge(
    plant[["bus_id", "plant_id", "type"]],
    left_on="bus",
    right_on="bus_id",
    how="left"
)

# print(
#     online.groupby("type").agg(
#         generators=("bus", "size"),
#         pct_exceeding_Pmax=("exceeds_Pmax", "mean"),
#         median_Pg_Pmax=("Pg_to_Pmax", "median"),
#         median_Pg_mBase=("Pg_to_mBase", "median")
#     ).assign(
#         pct_exceeding_Pmax=lambda x: 100 * x["pct_exceeding_Pmax"]
#     ).round(3)
# )

online_meta = plant.loc[plant["status"] == 1].copy()

bus_groups = (
    online_meta.groupby(["bus_id", "type"])
    .agg(
        n_generators=("plant_id", "size"),
        n_unique_Pg=("Pg", "nunique"),
        Pg=("Pg", "first"),
        sum_Pmax=("Pmax", "sum"),
        max_Pmax=("Pmax", "max"),
        sum_Pmin=("Pmin", "sum")
    )
    .reset_index()
)

# Focus on buses with multiple generators and repeated Pg
repeated = bus_groups.loc[
    (bus_groups["n_generators"] > 1) &
    (bus_groups["n_unique_Pg"] == 1)
].copy()

repeated["Pg_to_sum_Pmax"] = repeated["Pg"] / repeated["sum_Pmax"]

# print(repeated.sort_values(
#     "Pg_to_sum_Pmax", ascending=False
# ).head(30).to_string(index=False))

# print("BREAK 8")

plant = pd.read_csv("data/raw/pjm_plant.csv")

# Group records sharing the same type, Pg, and Pmax
groups = (
    plant.groupby(["type", "Pg", "Pmax"], dropna=False)
    .agg(
        n_records=("plant_id", "size"),
        n_buses=("bus_id", "nunique"),
        buses=("bus_id", lambda x: list(sorted(x.unique()))),
        sum_Pmax=("Pmax", "sum"),
        sum_Pmin=("Pmin", "sum"),
        plant_ids=("plant_id", list)
    )
    .reset_index()
)

groups["Pg_to_sum_Pmax"] = groups["Pg"] / groups["sum_Pmax"]

# Focus on repeated records with identical Pg and Pmax
repeated = groups.loc[groups["n_records"] > 1].copy()

# print(
#     repeated.sort_values(
#         ["type", "Pg_to_sum_Pmax"],
#         ascending=[True, False]
#     ).to_string(index=False)
# )

plant = pd.read_csv("data/raw/pjm_plant.csv")

nuclear = plant.loc[plant["type"] == "nuclear"].copy()

nuclear = nuclear.sort_values(["Pg", "bus_id"])

# print(
#     nuclear[
#         ["plant_id", "bus_id", "Pg", "Pmin", "Pmax",
#          "GenFuelCost"]
#     ].to_string(index=False)
# )

nuclear_groups = (
    nuclear.groupby(["Pg", "Pmax"], dropna=False)
    .agg(
        n_records=("plant_id", "size"),
        n_buses=("bus_id", "nunique"),
        bus_ids=("bus_id", list),
        plant_ids=("plant_id", list),
        total_Pmax=("Pmax", "sum"),
        total_Pmin=("Pmin", "sum")
    )
    .reset_index()
)

nuclear_groups["Pg_to_total_Pmax"] = (
    nuclear_groups["Pg"] / nuclear_groups["total_Pmax"]
)

# print(nuclear_groups.to_string(index=False))

plant = pd.read_csv("data/raw/pjm_plant.csv")

# print(plant.columns.tolist())

# print(
#     plant.loc[plant["type"] == "nuclear"]
#     .sort_values("plant_id")
#     .to_string(index=False)
# )

from pathlib import Path
import pandas as pd

raw_dir = Path("data/raw/breakthrough-usa-test-system")

plant_files = list(raw_dir.rglob("plant.csv"))
print(plant_files)

for path in plant_files:
    print(f"\nFile: {path}")
    raw_plant = pd.read_csv(path)
    print(raw_plant.columns.tolist())

    nuclear_ids = nuclear["plant_id"].tolist()

    print(
        raw_plant.loc[
            raw_plant["plant_id"].isin(nuclear_ids)
        ].sort_values("plant_id").to_string(index=False)
    )