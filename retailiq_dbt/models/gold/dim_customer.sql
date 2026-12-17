
{{ config(
    materialized='table',
    schema='gold'
) }}

WITH cleaned_customers AS (

    SELECT
        NULLIF(TRIM(customer_id), '') AS customer_id,
        NULLIF(TRIM(customer_name), '') AS customer_name,
        NULLIF(TRIM(region), '') AS region,
        NULLIF(TRIM(customer_type), '') AS customer_type

    FROM {{ source('raw', 'customers') }}

),

valid_customers AS (

    SELECT *
    FROM cleaned_customers
    WHERE customer_id IS NOT NULL

),

deduplicated AS (

    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY customer_id
            ORDER BY customer_name, region, customer_type
        ) AS row_num

    FROM valid_customers

)

SELECT
    customer_id,
    customer_name,
    region,
    customer_type

FROM deduplicated
WHERE row_num = 1
