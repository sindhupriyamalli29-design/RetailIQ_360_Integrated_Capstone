
SELECT *
FROM {{ ref('silver_sales') }}
WHERE quantity <= 0
   OR unit_price <= 0
   OR discount_pct NOT BETWEEN 0 AND 100
   OR region IS NULL
   OR TRIM(region) = ''
