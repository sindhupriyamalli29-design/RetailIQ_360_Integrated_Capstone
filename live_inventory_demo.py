
import argparse
import shutil
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data" / "retailiq.duckdb"
DEMO = BASE / "data" / "retailiq_demo.duckdb"

WAREHOUSE = "W006"
PRODUCT = "P09512"


def get_stock(con):
    return con.execute("""
        SELECT quantity_on_hand, reorder_level
        FROM main_silver.silver_inventory
        WHERE warehouse_id = ?
          AND product_id = ?
    """, [WAREHOUSE, PRODUCT]).fetchone()


def display(label, stock):
    quantity, reorder = stock
    gap = max(reorder - quantity, 0)
    status = "HIGH RISK" if gap else "HEALTHY"

    print(f"\n{label}")
    print(f"Warehouse: {WAREHOUSE}")
    print(f"Product: {PRODUCT}")
    print(f"Available stock: {quantity}")
    print(f"Reorder level: {reorder}")
    print(f"Replenishment gap: {gap}")
    print(f"Inventory status: {status}")


def reset():
    if not SOURCE.exists():
        raise FileNotFoundError(SOURCE)

    with duckdb.connect(str(SOURCE), read_only=True) as con:
        stock = get_stock(con)

    if stock is None or stock[0] <= stock[1]:
        raise RuntimeError(
            "Original inventory is not in the expected healthy state."
        )

    if DEMO.exists():
        DEMO.unlink()

    shutil.copy2(SOURCE, DEMO)

    with duckdb.connect(str(DEMO), read_only=True) as con:
        display("DEMO RESET - HEALTHY INVENTORY", get_stock(con))

    print("\nPASS: Demo reset successfully.")
    print("Original database unchanged.")


def trigger():
    if not DEMO.exists():
        raise FileNotFoundError(
            "Demo database missing. Run reset first."
        )

    con = duckdb.connect(str(DEMO))

    try:
        before = get_stock(con)
        if before is None:
            raise RuntimeError("Demo inventory record not found.")

        display("BEFORE BUSINESS EVENT", before)

        con.execute("BEGIN TRANSACTION")

        con.execute("""
            UPDATE main_silver.silver_inventory
            SET quantity_on_hand = 20
            WHERE warehouse_id = ?
              AND product_id = ?
        """, [WAREHOUSE, PRODUCT])

        after = get_stock(con)

        if after is None or after[0] != 20:
            raise RuntimeError("Inventory event failed.")

        con.execute("COMMIT")

        display("AFTER BUSINESS EVENT", after)
        print("\nPASS: Simulated inventory event completed.")
        print("Original database unchanged.")

    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=["reset", "trigger"]
    )
    args = parser.parse_args()

    if args.action == "reset":
        reset()
    else:
        trigger()
