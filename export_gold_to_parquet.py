
from pathlib import Path
import duckdb
import os
import tempfile

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "retailiq.duckdb"
EXPORT_DIR = BASE_DIR / "data" / "fabric_export" / "gold"

GOLD_TABLES = [
    "dim_customer",
    "dim_product",
    "dim_date",
    "fact_sales",
    "gold_sales_kpis",
    "gold_returns_kpis",
    "gold_inventory_kpis",
    "gold_regional_sales",
]


def export_gold_tables():
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH), read_only=True)

    try:
        for table in GOLD_TABLES:
            source = f"main_gold.{table}"
            destination = EXPORT_DIR / f"{table}.parquet"

            count = con.execute(
                f"SELECT COUNT(*) FROM {source}"
            ).fetchone()[0]

            if count == 0:
                raise RuntimeError(
                    f"Export stopped: {source} is empty."
                )

            fd, temp_path = tempfile.mkstemp(
                suffix=".parquet",
                dir=EXPORT_DIR
            )
            os.close(fd)

            try:
                safe_path = temp_path.replace("'", "''")

                con.execute(
                    f"COPY (SELECT * FROM {source}) "
                    f"TO '{safe_path}' (FORMAT PARQUET)"
                )

                exported_count = con.execute(
                    f"SELECT COUNT(*) FROM "
                    f"read_parquet('{safe_path}')"
                ).fetchone()[0]

                if exported_count != count:
                    raise RuntimeError(
                        f"Row mismatch: {source} "
                        f"{count} != {exported_count}"
                    )

                os.replace(temp_path, destination)

                print(
                    f"PASS: {table} | "
                    f"Rows: {count:,} | "
                    f"File: {destination.name}"
                )

            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)

        print("\nSUCCESS: All 8 Gold tables exported.")

    finally:
        con.close()


if __name__ == "__main__":
    export_gold_tables()
