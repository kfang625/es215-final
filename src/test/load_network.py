
import pandapower as pp
from pandapower.converter.matpower import from_mpc
import pandas as pd

# Load ICARUS MATPOWER case
CASE_PATH = "data/raw/case_pjm.m"

net = from_mpc(
    CASE_PATH,
    f_hz=60
)

# Basic network information
print("Network successfully imported!")

print("Buses:", len(net.bus))
print("Generators:", len(net.gen))
print("Static generators:", len(net.sgen))
print("Loads:", len(net.load))
print("Transmission lines:", len(net.line))
print("Transformers:", len(net.trafo))

# Save a copy of the converted network
pp.to_pickle(
    net,
    "data/processed/pjm_network.p"
)

# Inspect generators
print("\nGenerator table:")
print(net.gen.head())

print("\nStatic generator table:")
print(net.sgen.head())

# Inspect loads
print("\nLoad table:")
print(net.load.head())
