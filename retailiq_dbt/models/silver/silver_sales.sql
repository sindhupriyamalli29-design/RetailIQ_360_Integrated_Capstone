
{{ config(
    materialized='table',
    schema='silver'
) }}

WITH typed_sales AS (

    SELECT
        TRIM(transaction_id) AS transaction_id,
        TRY_CAST(transaction_date AS DATE) AS transaction_date,
        TRIM(customer_id) AS customer_id,
        TRIM(product_id) AS product_id,
        TRIM(product_name) AS product_name,
        TRIM(category) AS category,
        TRIM(region) AS region,
        TRY_CAST(quantity AS INTEGER) AS quantity,
        TRY_CAST(unit_price AS DECIMAL(18, 2)) AS unit_price,
        TRY_CAST(discount_pct AS DECIMAL(5, 2)) AS discount_pct

    FROM raw.sales

),

valid_sales AS (

    SELECT *
    FROM typed_sales
    WHERE transaction_id IS NOT NULL
      AND transaction_id <> ''
      AND transaction_date IS NOT NULL
      AND customer_id IS NOT NULL
      AND customer_id <> ''
      AND product_id IS NOT NULL
      AND product_id <> ''
      AND region IS NOT NULL
      AND region <> ''
      AND quantity > 0
      AND unit_price > 0
      AND discount_pct BETWEEN 0 AND 100

),

deduplicated_sales AS (

    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY transaction_id
            ORDER BY transaction_date, customer_id, product_id
        ) AS row_num

    FROM valid_sales

)

SELECT
    transaction_id,
    transaction_date,
    customer_id,
    product_id,
    product_name,
    category,
    region,
    quantity,
    unit_price,
    discount_pct,

    quantity * unit_price AS gross_amount,

    ROUND(
        quantity * unit_price * (1 - discount_pct / 100),
        2
    ) AS net_amount

FROM deduplicated_sales

WHERE row_num = 1
