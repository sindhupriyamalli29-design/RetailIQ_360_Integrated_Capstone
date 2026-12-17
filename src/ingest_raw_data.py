
import sqlite3
from pathlib import Path

import duckdb

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "retailiq.duckdb"

DATA_DIR.mkdir(parents=True, exist_ok=True)

csv_sources = {
    "sales": DATA_DIR / "raw/sales/retail_sales.csv",
    "customers": DATA_DIR / "raw/master/customers.csv",
    "products": DATA_DIR / "raw/master/products.csv",
    "suppliers": DATA_DIR / "raw/master/suppliers.csv",
    "returns": DATA_DIR / "raw/returns/retail_returns.csv",
}

expected_counts = {
    "sales": 1_000_000,
    "customers": 100_000,
    "products": 10_000,
    "suppliers": 5_000,
    "inventory": 250_000,
    "returns": 100_000,
}

# Check all source files before ingestion.
for name, path in csv_sources.items():
    if not path.exists():
        raise FileNotFoundError(f"Missing {name}: {path}")

inventory_path = DATA_DIR / "raw/inventory/inventory.db"

if not inventory_path.exists():
    raise FileNotFoundError(inventory_path)

conn = duckdb.connect(str(DB_PATH))

try:
    conn.execute("CREATE SCHEMA IF NOT EXISTS raw")

    # Load CSV files directly into DuckDB.
    for name, path in csv_sources.items():
        conn.execute(
            f"""
            CREATE OR REPLACE TABLE raw.{name} AS
            SELECT *
            FROM read_csv_auto(
                ?,
                all_varchar = true
            )
            """,
            [str(path)],
        )

        count = conn.execute(
            f"SELECT COUNT(*) FROM raw.{name}"
        ).fetchone()[0]

        print(f"Loaded {name}: {count:,} rows")

        assert count == expected_counts[name], (
            f"Unexpected row count for {name}"
        )

    # Load SQLite inventory in manageable batches.
    with sqlite3.connect(inventory_path) as source:
        cursor = source.execute("""
            SELECT inventory_id, snapshot_date,
                   product_id, warehouse_id,
                   quantity_on_hand, reorder_level,
                   unit_cost, stock_status
            FROM inventory
        """)

        conn.execute("""
            CREATE OR REPLACE TABLE raw.inventory (
                inventory_id BIGINT,
                snapshot_date VARCHAR,
                product_id VARCHAR,
                warehouse_id VARCHAR,
                quantity_on_hand BIGINT,
                reorder_level BIGINT,
                unit_cost DOUBLE,
                stock_status VARCHAR
            )
        """)

        batch_size = 10_000

        while True:
            rows = cursor.fetchmany(batch_size)

            if not rows:
                break

            conn.executemany(
                """
                INSERT INTO raw.inventory
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    count = conn.execute(
        "SELECT COUNT(*) FROM raw.inventory"
    ).fetchone()[0]

    print(f"Loaded inventory: {count:,} rows")
    assert count == expected_counts["inventory"]

    total = sum(expected_counts.values())

    print("\nRAW INGESTION COMPLETED")
    print(f"Total records: {total:,}")
    print("Tables: 6")
    print(f"Database: {DB_PATH}")

finally:
    conn.close()
