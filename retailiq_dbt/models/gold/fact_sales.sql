
{{ config(
    materialized='table',
    schema='gold'
) }}

SELECT
    s.transaction_id,
    s.transaction_date,
    s.customer_id,
    s.product_id,
    s.region,

    s.quantity,
    s.unit_price,
    s.discount_pct,

    s.gross_amount,
    s.net_amount,

    CAST(
        ROUND(s.gross_amount - s.net_amount, 2)
        AS DECIMAL(18,2)
    ) AS discount_amount

FROM {{ ref('silver_sales') }} AS s

INNER JOIN {{ ref('dim_customer') }} AS c
    ON s.customer_id = c.customer_id

INNER JOIN {{ ref('dim_product') }} AS p
    ON s.product_id = p.product_id
