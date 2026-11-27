
import pandapower as pp
import pandas as pd
from pandapower.converter.matpower import from_mpc

CASE_PATH = "data/raw/case_pjm.m"

net = from_mpc(CASE_PATH, f_hz=60)

# Print the tables available in the network
print("\nNetwork tables:")
print(net.keys())

# Inspect the main tables
tables = [
    "bus",
    "gen",
    "sgen",
    "load",
    "line",
    "trafo",
    "poly_cost",
    "pwl_cost",
]

for table_name in tables:
    if hasattr(net, table_name):
        table = getattr(net, table_name)

        if isinstance(table, pd.DataFrame):
            print(f"\n{table_name}:")
            print("Rows:", len(table))
            print("Columns:", list(table.columns))
            print(table.head(3))

# Check for missing transmission ratings
print("\nLine rating summary:")
if "max_i_ka" in net.line.columns:
    print(net.line["max_i_ka"].describe())

if "max_loading_percent" in net.line.columns:
    print(net.line["max_loading_percent"].describe())

# Check generator capacity ranges
print("\nGenerator capacity summary:")
print(net.gen[["p_mw", "min_p_mw", "max_p_mw"]].describe())

# Save tables to Excel
net.gen.to_csv("data/processed/imported_generators.csv")
net.sgen.to_csv("data/processed/imported_static_generators.csv")
net.bus.to_csv("data/processed/imported_buses.csv")
net.line.to_csv("data/processed/imported_lines.csv")

print(net.poly_cost.head())
print(net.pwl_cost.head())

print("Polynomial cost rows:", len(net.poly_cost))
print("Piecewise linear cost rows:", len(net.pwl_cost))