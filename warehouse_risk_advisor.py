
from pathlib import Path
import os
import duckdb

BASE_DIR = Path(__file__).resolve().parent

DB_PATH = Path(
    os.getenv(
        "RETAILIQ_DB_PATH",
        str(BASE_DIR / "data" / "retailiq.duckdb")
    )
)


def analyze_warehouse_risks():
    con = duckdb.connect(str(DB_PATH), read_only=True)

    query = """
    WITH latest_snapshot AS (
        SELECT MAX(snapshot_date) AS snapshot_date
        FROM main_silver.silver_inventory
    ),

    product_sales AS (
        SELECT
            product_id,
            SUM(quantity) AS historical_units_sold,
            ROUND(SUM(net_amount), 2) AS historical_revenue
        FROM main_gold.fact_sales
        GROUP BY product_id
    ),

    warehouse_risks AS (
        SELECT
            i.snapshot_date,
            i.warehouse_id,
            i.product_id,
            p.product_name,
            p.category,
            i.quantity_on_hand,
            i.reorder_level,

            GREATEST(
                i.reorder_level - i.quantity_on_hand,
                0
            ) AS replenishment_gap,

            COALESCE(s.historical_units_sold, 0)
                AS historical_units_sold,

            COALESCE(s.historical_revenue, 0)
                AS historical_revenue,

            CASE
                WHEN i.quantity_on_hand = 0
                    THEN 'CRITICAL'
                WHEN i.quantity_on_hand < i.reorder_level
                    THEN 'HIGH'
                ELSE 'LOW'
            END AS risk_level

        FROM main_silver.silver_inventory i
        JOIN latest_snapshot l
            ON i.snapshot_date = l.snapshot_date
        JOIN main_gold.dim_product p
            ON i.product_id = p.product_id
        LEFT JOIN product_sales s
            ON i.product_id = s.product_id
    )

    SELECT *
    FROM warehouse_risks
    WHERE risk_level IN ('CRITICAL', 'HIGH')
    ORDER BY
        CASE risk_level
            WHEN 'CRITICAL' THEN 1
            WHEN 'HIGH' THEN 2
            ELSE 3
        END,
        replenishment_gap DESC,
        historical_revenue DESC
    LIMIT 20
    """

    demo_warehouse = os.getenv("RETAILIQ_DEMO_WAREHOUSE")
    demo_product = os.getenv("RETAILIQ_DEMO_PRODUCT")

    # Optional focused demonstration mode.
    # Normal risk analysis remains unchanged.
    if demo_warehouse and demo_product:
        query = query.replace(
            "WHERE risk_level IN ('CRITICAL', 'HIGH')",
            "WHERE risk_level IN ('CRITICAL', 'HIGH') "
            "AND warehouse_id = ? AND product_id = ?"
        )

        query = query.replace("LIMIT 20", "LIMIT 1")

        params = [demo_warehouse, demo_product]
    else:
        params = []

    try:
        df = con.execute(query, params).df()

        print("\nRetailIQ 360 - Warehouse Risk Advisor")
        print("=" * 75)

        if df.empty:
            print("No matching high-risk inventory records found.")
        else:
            print(df.to_string(index=False))

        print("\nRisk analysis completed successfully.")
        print("Priority warehouse-product records:", len(df))

        return df

    finally:
        con.close()


if __name__ == "__main__":
    analyze_warehouse_risks()
