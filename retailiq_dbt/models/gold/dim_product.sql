
{{ config(
    materialized='table',
    schema='gold'
) }}

WITH cleaned_products AS (

    SELECT
        NULLIF(TRIM(product_id), '') AS product_id,
        NULLIF(TRIM(product_name), '') AS product_name,
        NULLIF(TRIM(category), '') AS category,

        TRY_CAST(
            NULLIF(TRIM(unit_price), '')
            AS DECIMAL(18,2)
        ) AS unit_price,

        NULLIF(TRIM(supplier_id), '') AS supplier_id

    FROM {{ source('raw', 'products') }}

),

valid_products AS (

    SELECT *
    FROM cleaned_products

    WHERE product_id IS NOT NULL
      AND unit_price >= 0

),

deduplicated AS (

    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY product_id
            ORDER BY
                product_name,
                category,
                supplier_id
        ) AS row_num

    FROM valid_products

)

SELECT
    product_id,
    product_name,
    category,
    unit_price,
    supplier_id

FROM deduplicated

WHERE row_num = 1
