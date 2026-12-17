
{{ config(
    materialized='table',
    schema='gold'
) }}

SELECT
    snapshot_date,

    COUNT(*) AS total_inventory_records,

    COUNT(DISTINCT product_id) AS total_products,

    COUNT(DISTINCT warehouse_id) AS total_warehouses,

    SUM(quantity_on_hand) AS total_available_units,

    ROUND(
        SUM(inventory_value),
        2
    ) AS total_inventory_value,

    COUNT(*) FILTER (
        WHERE calculated_stock_status = 'IN_STOCK'
    ) AS in_stock_records,

    COUNT(*) FILTER (
        WHERE calculated_stock_status = 'LOW_STOCK'
    ) AS low_stock_records,

    COUNT(*) FILTER (
        WHERE calculated_stock_status = 'OUT_OF_STOCK'
    ) AS out_of_stock_records,

    COUNT(*) FILTER (
        WHERE calculated_stock_status IN (
            'LOW_STOCK',
            'OUT_OF_STOCK'
        )
    ) AS replenishment_candidates,

    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE calculated_stock_status IN (
                'LOW_STOCK',
                'OUT_OF_STOCK'
            )
        ) / NULLIF(COUNT(*), 0),
        2
    ) AS replenishment_candidate_pct

FROM {{ ref('silver_inventory') }}

GROUP BY snapshot_date
