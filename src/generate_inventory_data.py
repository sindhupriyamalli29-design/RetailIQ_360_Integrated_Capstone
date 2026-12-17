
import csv
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

random.seed(44)

BASE_DIR = Path(__file__).resolve().parent.parent
PRODUCT_FILE = BASE_DIR / "data/raw/master/products.csv"
DB_FILE = BASE_DIR / "data/raw/inventory/inventory.db"

DB_FILE.parent.mkdir(parents=True, exist_ok=True)

with PRODUCT_FILE.open(newline="", encoding="utf-8") as f:
    products = [row["product_id"] for row in csv.DictReader(f)]

if len(products) != 10_000 or len(set(products)) != 10_000:
    raise ValueError("Expected 10,000 unique products.")

WAREHOUSE_COUNT = 25
SNAPSHOT_COUNT = 250_000
BATCH_SIZE = 10_000

# Ten daily snapshots for every product-warehouse pair.
# 10,000 products x 25 warehouses = 250,000 records
# for one snapshot date. We use one snapshot per pair.
snapshot_date = date(2026, 12, 15)

with sqlite3.connect(DB_FILE) as conn:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            inventory_id INTEGER PRIMARY KEY,
            snapshot_date TEXT NOT NULL,
            product_id TEXT NOT NULL,
            warehouse_id TEXT NOT NULL,
            quantity_on_hand INTEGER NOT NULL,
            reorder_level INTEGER NOT NULL,
            unit_cost REAL NOT NULL,
            stock_status TEXT NOT NULL
        )
    """)

    # Rebuild synthetic source reproducibly.
    conn.execute("DELETE FROM inventory")

    batch = []
    inventory_id = 0

    for product_id in products:
        for warehouse_num in range(1, WAREHOUSE_COUNT + 1):
            inventory_id += 1

            quantity = random.randint(0, 500)
            reorder_level = random.randint(20, 100)
            unit_cost = round(random.uniform(50, 50000), 2)

            status = (
                "OUT_OF_STOCK" if quantity == 0
                else "LOW_STOCK" if quantity <= reorder_level
                else "IN_STOCK"
            )

            batch.append((
                inventory_id,
                snapshot_date.isoformat(),
                product_id,
                f"W{warehouse_num:03d}",
                quantity,
                reorder_level,
                unit_cost,
                status,
            ))

            if len(batch) >= BATCH_SIZE:
                conn.executemany("""
                    INSERT INTO inventory VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, batch)
                batch.clear()

    if batch:
        conn.executemany("""
            INSERT INTO inventory VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, batch)

    count = conn.execute(
        "SELECT COUNT(*) FROM inventory"
    ).fetchone()[0]

    distinct_products = conn.execute(
        "SELECT COUNT(DISTINCT product_id) FROM inventory"
    ).fetchone()[0]

    print(f"Inventory records: {count:,}")
    print(f"Distinct products: {distinct_products:,}")
    print(f"Warehouses: {WAREHOUSE_COUNT}")
    print(f"Database: {DB_FILE}")

    assert count == SNAPSHOT_COUNT
    assert distinct_products == 10_000

print("Inventory database generation completed successfully.")
