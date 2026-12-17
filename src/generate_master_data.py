
import csv
import random
from pathlib import Path

random.seed(42)

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "data" / "raw" / "master"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def write_csv(filename, headers, rows):
    path = OUTPUT_DIR / filename

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(headers)
        writer.writerows(rows)

    print(f"Generated {filename}: {len(rows):,} rows")

# 1. Suppliers
suppliers = [
    (
        f"S{i:05d}",
        f"Supplier_{i:05d}",
        random.choice(["India", "USA", "Germany", "Japan", "China"]),
    )
    for i in range(1, 5001)
]

write_csv(
    "suppliers.csv",
    ["supplier_id", "supplier_name", "country"],
    suppliers,
)

# 2. Products
categories = [
    "Electronics", "Furniture", "Accessories",
    "Appliances", "Office Supplies"
]

products = [
    (
        f"P{i:05d}",
        f"Product_{i:05d}",
        random.choice(categories),
        round(random.uniform(100, 100000), 2),
        random.choice(suppliers)[0],
    )
    for i in range(1, 10001)
]

write_csv(
    "products.csv",
    [
        "product_id", "product_name", "category",
        "unit_price", "supplier_id"
    ],
    products,
)

# 3. Customers
regions = ["North", "South", "East", "West", "Central"]

customers = [
    (
        f"C{i:06d}",
        f"Customer_{i:06d}",
        random.choice(regions),
        random.choice(["Retail", "Corporate"]),
    )
    for i in range(1, 100001)
]

write_csv(
    "customers.csv",
    ["customer_id", "customer_name", "region", "customer_type"],
    customers,
)

print("Master data generation completed successfully.")
