
{{ config(
    materialized='table',
    schema='silver'
) }}

WITH typed_inventory AS (

    SELECT
        TRY_CAST(inventory_id AS BIGINT) AS inventory_id,
        TRY_CAST(snapshot_date AS DATE) AS snapshot_date,
        TRIM(product_id) AS product_id,
        TRIM(warehouse_id) AS warehouse_id,
        TRY_CAST(quantity_on_hand AS BIGINT) AS quantity_on_hand,
        TRY_CAST(reorder_level AS BIGINT) AS reorder_level,
        TRY_CAST(unit_cost AS DECIMAL(18, 2)) AS unit_cost,
        UPPER(TRIM(stock_status)) AS source_stock_status

    FROM raw.inventory

),

valid_inventory AS (

    SELECT *
    FROM typed_inventory
    WHERE inventory_id IS NOT NULL
      AND snapshot_date IS NOT NULL
      AND product_id IS NOT NULL
      AND product_id <> ''
      AND warehouse_id IS NOT NULL
      AND warehouse_id <> ''
      AND quantity_on_hand >= 0
      AND reorder_level >= 0
      AND unit_cost >= 0

),

deduplicated_inventory AS (

    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY snapshot_date, product_id, warehouse_id
            ORDER BY inventory_id DESC
        ) AS row_num

    FROM valid_inventory

)

SELECT
    inventory_id,
    snapshot_date,
    product_id,
    warehouse_id,
    quantity_on_hand,
    reorder_level,
    unit_cost,

    CASE
        WHEN quantity_on_hand = 0 THEN 'OUT_OF_STOCK'
        WHEN quantity_on_hand <= reorder_level THEN 'LOW_STOCK'
        ELSE 'IN_STOCK'
    END AS calculated_stock_status,

    source_stock_status,

    ROUND(
        quantity_on_hand * unit_cost,
        2
    ) AS inventory_value

FROM deduplicated_inventory
WHERE row_num = 1
