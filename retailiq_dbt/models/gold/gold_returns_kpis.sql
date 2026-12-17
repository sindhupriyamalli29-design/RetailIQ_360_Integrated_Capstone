
{{ config(
    materialized='table',
    schema='gold'
) }}

WITH valid_returns AS (

    SELECT
        r.return_id,
        r.transaction_id,
        TRY_CAST(r.return_quantity AS INTEGER) AS return_quantity,
        TRY_CAST(r.refund_amount AS DECIMAL(18, 2)) AS refund_amount

    FROM raw.returns r

    INNER JOIN {{ ref('silver_sales') }} s
        ON r.transaction_id = s.transaction_id

    WHERE r.return_status = 'COMPLETED'
      AND TRY_CAST(r.return_quantity AS INTEGER) > 0
      AND TRY_CAST(r.refund_amount AS DECIMAL(18, 2)) >= 0
      AND TRY_CAST(r.return_quantity AS INTEGER) <= s.quantity

),

return_summary AS (

    SELECT
        COUNT(*) AS total_returns,
        COUNT(DISTINCT transaction_id) AS returned_transactions,
        SUM(return_quantity) AS total_returned_units,
        ROUND(SUM(refund_amount), 2) AS total_refund_amount

    FROM valid_returns

)

SELECT
    k.total_transactions,
    r.total_returns,
    r.returned_transactions,
    r.total_returned_units,
    r.total_refund_amount,

    ROUND(
        100.0 * r.returned_transactions
        / NULLIF(k.total_transactions, 0),
        2
    ) AS transaction_return_rate_pct,

    k.net_sales_revenue AS sales_after_discounts,

    ROUND(
        k.net_sales_revenue - r.total_refund_amount,
        2
    ) AS sales_after_refunds

FROM {{ ref('gold_sales_kpis') }} k
CROSS JOIN return_summary r
