
import pandas as pd
import pandapower as pp
from pandapower.converter.matpower import from_mpc

CASE_PATH = "data/raw/case_pjm.m"
PLANT_PATH = "data/raw/pjm_plant.csv"

# Load the network and plant metadata
net = from_mpc(CASE_PATH, f_hz=60)
plants = pd.read_csv(PLANT_PATH)

# Select nuclear units
nuclear = plants[
    plants["type"].astype(str).str.lower() == "nuclear"
].copy()

print("Number of nuclear plant records:", len(nuclear))

print("\nNuclear plant records:")
print(
    nuclear[
        ["plant_id", "bus_id", "Pg", "Pmax", "Pmin", "GenFuelCost"]
    ].to_string(index=False)
)

# Match nuclear plant records to pandapower elements by bus
print("\nMatching nuclear records to pandapower generators:")

for _, plant in nuclear.iterrows():
    bus = int(plant["bus_id"])

    gen_matches = net.gen[net.gen["bus"] == bus]
    sgen_matches = net.sgen[net.sgen["bus"] == bus]

    print(
        f"\nPlant ID: {plant['plant_id']} | "
        f"Bus: {bus} | "
        f"Pg: {plant['Pg']} MW | "
        f"Pmax: {plant['Pmax']} MW"
    )

    if not gen_matches.empty:
        print("  Matches in net.gen:")
        print(
            gen_matches[
                ["bus", "p_mw", "min_p_mw", "max_p_mw"]
            ].to_string()
        )

    if not sgen_matches.empty:
        print("  Matches in net.sgen:")
        print(
            sgen_matches[
                ["bus", "p_mw", "min_p_mw", "max_p_mw"]
            ].to_string()
        )

    if gen_matches.empty and sgen_matches.empty:
        print("  No generator found at this bus.")
