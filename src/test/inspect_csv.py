import pandas as pd

plant_path = "data/raw/pjm_plant.csv"
cost_path = "data/raw/pjm_gencost.csv"

plants = pd.read_csv(plant_path)
costs = pd.read_csv(cost_path)

print("Plant metadata:")
print(plants.columns.tolist())
print(plants.head())

print("\nGenerator cost data:")
print(costs.columns.tolist())
print(costs.head())