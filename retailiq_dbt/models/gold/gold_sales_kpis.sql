
{{ config(
    materialized='table',
    schema='gold'
) }}

SELECT
    COUNT(*) AS total_transactions,
    COUNT(DISTINCT customer_id) AS unique_customers,
    COUNT(DISTINCT product_id) AS unique_products,

    SUM(quantity) AS total_units_sold,

    ROUND(SUM(gross_amount), 2) AS gross_revenue,

    ROUND(SUM(net_amount), 2) AS net_sales_revenue,

    ROUND(
        SUM(gross_amount - net_amount),
        2
    ) AS total_discount_amount,

    ROUND(
        AVG(net_amount),
        2
    ) AS average_transaction_value

FROM {{ ref('silver_sales') }}
