
{{ config(
    materialized='table',
    schema='gold'
) }}

WITH date_range AS (

    SELECT
        MIN(transaction_date) AS min_date,
        MAX(transaction_date) AS max_date

    FROM {{ ref('silver_sales') }}

),

calendar AS (

    SELECT
        CAST(calendar_date AS DATE) AS date_key

    FROM date_range,
    generate_series(
        min_date,
        max_date,
        INTERVAL 1 DAY
    ) AS dates(calendar_date)

)

SELECT
    date_key,

    EXTRACT(YEAR FROM date_key) AS year,

    EXTRACT(QUARTER FROM date_key) AS quarter,

    EXTRACT(MONTH FROM date_key) AS month_number,

    STRFTIME(date_key, '%B') AS month_name,

    STRFTIME(date_key, '%Y-%m') AS year_month,

    EXTRACT(DAY FROM date_key) AS day_of_month,

    STRFTIME(date_key, '%A') AS day_name,

    EXTRACT(ISODOW FROM date_key) AS day_of_week,

    CASE
        WHEN EXTRACT(ISODOW FROM date_key) IN (6, 7)
        THEN TRUE
        ELSE FALSE
    END AS is_weekend

FROM calendar
