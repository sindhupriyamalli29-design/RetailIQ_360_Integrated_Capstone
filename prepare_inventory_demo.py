
from pathlib import Path
import shutil
import duckdb

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data" / "retailiq.duckdb"
DEMO = BASE / "data" / "retailiq_demo.duckdb"

if not SOURCE.exists():
    raise FileNotFoundError(SOURCE)

if DEMO.exists():
    raise FileExistsError(
        "Demo database already exists. Original preserved."
    )

shutil.copy2(SOURCE, DEMO)

con = duckdb.connect(str(DEMO))

try:
    before = con.execute("""
        SELECT quantity_on_hand, reorder_level
        FROM main_silver.silver_inventory
        WHERE warehouse_id = 'W006'
          AND product_id = 'P09512'
    """).fetchone()

    if before is None:
        raise RuntimeError("Demo product not found.")

    print("BEFORE EVENT:", before)

    con.execute("BEGIN TRANSACTION")

    con.execute("""
        UPDATE main_silver.silver_inventory
        SET quantity_on_hand = 20
        WHERE warehouse_id = 'W006'
          AND product_id = 'P09512'
    """)

    after = con.execute("""
        SELECT quantity_on_hand, reorder_level
        FROM main_silver.silver_inventory
        WHERE warehouse_id = 'W006'
          AND product_id = 'P09512'
    """).fetchone()

    if after[0] != 20 or after[1] != before[1]:
        raise RuntimeError("Inventory event validation failed.")

    con.execute("COMMIT")

    print("AFTER EVENT:", after)
    print("REPLENISHMENT GAP:", max(after[1] - after[0], 0))
    print("PASS: Demo inventory event created.")
    print("Original database unchanged.")

except Exception:
    con.execute("ROLLBACK")
    raise
finally:
    con.close()
