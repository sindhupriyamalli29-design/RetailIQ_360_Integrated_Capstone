
from pathlib import Path
import duckdb

DB_PATH = Path(__file__).resolve().parent / "data" / "retailiq.duckdb"


def analyze_inventory_risk():
    con = duckdb.connect(str(DB_PATH), read_only=True)

    query = """
    WITH sales_period AS (
        SELECT
            GREATEST(
                date_diff(
                    'day',
                    MIN(transaction_date),
                    MAX(transaction_date)
                ) + 1,
                1
            ) AS days_observed
        FROM main_gold.fact_sales
    ),

    product_demand AS (
        SELECT
            product_id,
            SUM(quantity) AS units_sold,
            SUM(net_amount) AS sales_revenue
        FROM main_gold.fact_sales
        GROUP BY product_id
    ),

    latest_snapshot AS (
        SELECT MAX(snapshot_date) AS snapshot_date
        FROM main_silver.silver_inventory
    ),

    product_inventory AS (
        SELECT
            i.product_id,
            SUM(i.quantity_on_hand) AS available_units,
            SUM(i.reorder_level) AS reorder_level,
            COUNT(DISTINCT i.warehouse_id) AS warehouse_count
        FROM main_silver.silver_inventory i
        JOIN latest_snapshot s
          ON i.snapshot_date = s.snapshot_date
        GROUP BY i.product_id
    ),

    risk_analysis AS (
        SELECT
            p.product_id,
            p.product_name,
            p.category,

            COALESCE(d.units_sold, 0) AS units_sold,
            ROUND(COALESCE(d.sales_revenue, 0), 2) AS sales_revenue,

            COALESCE(i.available_units, 0) AS available_units,
            COALESCE(i.reorder_level, 0) AS reorder_level,

            ROUND(
                COALESCE(d.units_sold, 0) * 1.0
                / NULLIF(sp.days_observed, 0),
                2
            ) AS avg_daily_sales,

            ROUND(
                COALESCE(i.available_units, 0) * sp.days_observed
                / NULLIF(d.units_sold, 0),
                2
            ) AS stock_coverage_days,

            CASE
                WHEN COALESCE(i.available_units, 0) = 0
                     AND COALESCE(d.units_sold, 0) > 0
                    THEN 'CRITICAL'

                WHEN COALESCE(i.available_units, 0)
                     < COALESCE(i.reorder_level, 0)
                    THEN 'HIGH'

                WHEN COALESCE(i.available_units, 0) * sp.days_observed
                     / NULLIF(d.units_sold, 0) < 30
                    THEN 'MEDIUM'

                ELSE 'LOW'
            END AS risk_level

        FROM main_gold.dim_product p
        LEFT JOIN product_demand d
            ON p.product_id = d.product_id
        LEFT JOIN product_inventory i
            ON p.product_id = i.product_id
        CROSS JOIN sales_period sp
    )

    SELECT *
    FROM risk_analysis
    ORDER BY
        CASE risk_level
            WHEN 'CRITICAL' THEN 1
            WHEN 'HIGH' THEN 2
            WHEN 'MEDIUM' THEN 3
            ELSE 4
        END,
        sales_revenue DESC
    LIMIT 20
    """

    try:
        result = con.execute(query).df()

        print("\nRetailIQ 360 - AI Inventory Risk Advisor")
        print("=" * 65)
        print(result.to_string(index=False))

        print("\nRisk analysis completed successfully.")

        return result

    finally:
        con.close()


if __name__ == "__main__":
    analyze_inventory_risk()
