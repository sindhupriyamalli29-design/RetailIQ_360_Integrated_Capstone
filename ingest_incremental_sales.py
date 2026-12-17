
from pathlib import Path
import csv
import duckdb

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "retailiq.duckdb"
CSV_FILE = BASE / "data" / "incremental_sales_20261216.csv"

COLUMNS = [
    "transaction_id", "transaction_date", "customer_id",
    "product_id", "product_name", "category", "region",
    "quantity", "unit_price", "discount_pct"
]


def main():
    if not CSV_FILE.exists():
        raise FileNotFoundError(CSV_FILE)

    with CSV_FILE.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames != COLUMNS:
            raise ValueError("CSV column structure does not match")

        rows = list(reader)

    if len(rows) != 100:
        raise ValueError("Expected exactly 100 sales records")

    ids = [r["transaction_id"] for r in rows]

    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate IDs found inside CSV")

    for row in rows:
        if not all(row[c].strip() for c in COLUMNS):
            raise ValueError("Missing value in incremental batch")

        if row["transaction_date"] != "2026-12-16":
            raise ValueError("Unexpected transaction date")

        if int(row["quantity"]) <= 0:
            raise ValueError("Invalid quantity")

        if float(row["unit_price"]) <= 0:
            raise ValueError("Invalid unit price")

        if not 0 <= float(row["discount_pct"]) <= 100:
            raise ValueError("Invalid discount")

    con = duckdb.connect(str(DB))

    try:
        con.execute("BEGIN TRANSACTION")

        con.execute("""
            CREATE TEMP TABLE incremental_batch
            AS SELECT * FROM raw.sales WHERE 1 = 0
        """)

        placeholders = ", ".join(["?"] * len(COLUMNS))

        con.executemany(
            f"INSERT INTO incremental_batch VALUES ({placeholders})",
            [[row[c] for c in COLUMNS] for row in rows],
        )

        duplicates = con.execute("""
            SELECT COUNT(*)
            FROM incremental_batch b
            INNER JOIN raw.sales r
                ON b.transaction_id = r.transaction_id
        """).fetchone()[0]

        if duplicates:
            raise ValueError(
                f"{duplicates} transaction IDs already exist"
            )

        before = con.execute(
            "SELECT COUNT(*) FROM raw.sales"
        ).fetchone()[0]

        con.execute("""
            INSERT INTO raw.sales
            SELECT * FROM incremental_batch
        """)

        after = con.execute(
            "SELECT COUNT(*) FROM raw.sales"
        ).fetchone()[0]

        if after - before != 100:
            raise RuntimeError("Inserted row count mismatch")

        con.execute("COMMIT")

        print("SUCCESS: Incremental sales ingested")
        print("Before:", before)
        print("Inserted:", after - before)
        print("After:", after)

    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


if __name__ == "__main__":
    main()
