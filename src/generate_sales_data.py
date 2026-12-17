
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(43)

BASE_DIR = Path(__file__).resolve().parent.parent
MASTER_DIR = BASE_DIR / "data" / "raw" / "master"
OUTPUT_DIR = BASE_DIR / "data" / "raw" / "sales"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "retail_sales.csv"

TOTAL_ROWS = 1_000_000
BATCH_SIZE = 50_000

# Read products from the generated master dataset
products = []

with (MASTER_DIR / "products.csv").open(
    "r", newline="", encoding="utf-8"
) as file:
    reader = csv.DictReader(file)
    products = [
        (
            row["product_id"],
            row["product_name"],
            row["category"],
            float(row["unit_price"]),
        )
        for row in reader
    ]

if len(products) != 10_000:
    raise ValueError("Expected 10,000 products in master data.")

regions = ["North", "South", "East", "West", "Central"]
start_date = date(2025, 1, 1)
end_date = date(2026, 12, 15)
date_range = (end_date - start_date).days

columns = [
    "transaction_id",
    "transaction_date",
    "customer_id",
    "product_id",
    "product_name",
    "category",
    "region",
    "quantity",
    "unit_price",
    "discount_pct",
]

with OUTPUT_FILE.open(
    "w", newline="", encoding="utf-8"
) as file:

    writer = csv.DictWriter(file, fieldnames=columns)
    writer.writeheader()

    for batch_start in range(1, TOTAL_ROWS + 1, BATCH_SIZE):
        batch_end = min(
            batch_start + BATCH_SIZE,
            TOTAL_ROWS + 1,
        )

        rows = []

        for i in range(batch_start, batch_end):
            product_id, name, category, price = (
                random.choice(products)
            )

            row = {
                "transaction_id": f"TXN{i:07d}",
                "transaction_date": (
                    start_date
                    + timedelta(
                        days=random.randint(0, date_range)
                    )
                ).isoformat(),
                "customer_id": (
                    f"C{random.randint(1, 100000):06d}"
                ),
                "product_id": product_id,
                "product_name": name,
                "category": category,
                "region": random.choice(regions),
                "quantity": random.randint(1, 10),
                "unit_price": price,
                "discount_pct": random.choice(
                    [0, 5, 10, 15, 20]
                ),
            }

            # Controlled data-quality issues
            if i == 100:
                row["quantity"] = -3
            elif i == 200:
                row["unit_price"] = -500
            elif i == 300:
                row["region"] = ""
            elif i == 400:
                row["discount_pct"] = 150
            elif i == 500:
                row["transaction_id"] = "TXN0000499"

            rows.append(row)

        writer.writerows(rows)

        print(
            f"Generated {batch_end - 1:,} "
            f"of {TOTAL_ROWS:,} transactions"
        )

print("\nSales data generation completed.")
print(f"Total rows: {TOTAL_ROWS:,}")
print(f"Columns: {len(columns)}")
print(f"Output: {OUTPUT_FILE}")
print("Controlled data-quality issues: 5")
