
from pathlib import Path
import csv
import duckdb

BASE = Path(__file__).resolve().parent
DB = BASE / "data" / "retailiq.duckdb"
OUTPUT = BASE / "data" / "incremental_sales_20261216.csv"

START_ID = 1000001
BATCH_SIZE = 100
BATCH_DATE = "2026-12-16"

COLUMNS = [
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


def main():
    con = duckdb.connect(str(DB), read_only=True)

    try:
        source = con.execute("""
            SELECT
                customer_id,
                product_id,
                product_name,
                category,
                region,
                unit_price,
                discount_pct
            FROM raw.sales
            WHERE TRY_CAST(unit_price AS DECIMAL(18,2)) > 0
              AND TRY_CAST(discount_pct AS DECIMAL(5,2))
                  BETWEEN 0 AND 100
              AND customer_id IS NOT NULL
              AND product_id IS NOT NULL
              AND region IS NOT NULL
              AND TRIM(region) <> ''
            ORDER BY transaction_id
            LIMIT 100
        """).fetchall()

        if len(source) != BATCH_SIZE:
            raise RuntimeError("Insufficient valid source records")

        new_ids = [
            f"TXN{START_ID + i:07d}"
            for i in range(BATCH_SIZE)
        ]

        existing = con.execute(
            """
            SELECT COUNT(*)
            FROM raw.sales
            WHERE transaction_id BETWEEN ? AND ?
            """,
            [new_ids[0], new_ids[-1]],
        ).fetchone()[0]

        if existing:
            raise RuntimeError(
                "Batch transaction IDs already exist in raw.sales"
            )

        OUTPUT.parent.mkdir(parents=True, exist_ok=True)

        with OUTPUT.open(
            "w", newline="", encoding="utf-8"
        ) as file:
            writer = csv.DictWriter(
                file,
                fieldnames=COLUMNS,
            )
            writer.writeheader()

            for i, record in enumerate(source):
                (
                    customer_id,
                    product_id,
                    product_name,
                    category,
                    region,
                    price,
                    discount,
                ) = record

                writer.writerow({
                    "transaction_id": new_ids[i],
                    "transaction_date": BATCH_DATE,
                    "customer_id": customer_id,
                    "product_id": product_id,
                    "product_name": product_name,
                    "category": category,
                    "region": region,
                    "quantity": (i % 5) + 1,
                    "unit_price": price,
                    "discount_pct": discount,
                })

        print("SUCCESS: Incremental sales batch generated")
        print("Records:", BATCH_SIZE)
        print("Date:", BATCH_DATE)
        print("First ID:", new_ids[0])
        print("Last ID:", new_ids[-1])
        print("File:", OUTPUT)

    finally:
        con.close()


if __name__ == "__main__":
    main()
