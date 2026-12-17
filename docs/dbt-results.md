# dbt test results

The local dbt run produced this result on 17 December 2026 at 19:37 UTC. All 24 tests passed. This extract includes only test names and outcomes from retailiq_dbt/target/run_results.json.

| Test | Result |
| --- | --- |
| not_null_dim_date_date_key | Pass |
| assert_silver_sales_business_rules | Pass |
| not_null_dim_customer_customer_id | Pass |
| not_null_dim_product_product_id | Pass |
| not_null_fact_sales_product_id | Pass |
| not_null_fact_sales_customer_id | Pass |
| not_null_fact_sales_transaction_id | Pass |
| not_null_fact_sales_transaction_date | Pass |
| not_null_silver_sales_discount_pct | Pass |
| not_null_silver_sales_customer_id | Pass |
| not_null_silver_sales_product_id | Pass |
| not_null_silver_sales_quantity | Pass |
| not_null_silver_sales_region | Pass |
| not_null_silver_sales_transaction_date | Pass |
| not_null_silver_sales_transaction_id | Pass |
| not_null_silver_sales_unit_price | Pass |
| relationships_fact_sales_product_id__product_id__ref_dim_product_ | Pass |
| relationships_fact_sales_transaction_date__date_key__ref_dim_date_ | Pass |
| unique_dim_customer_customer_id | Pass |
| relationships_fact_sales_customer_id__customer_id__ref_dim_customer_ | Pass |
| unique_dim_date_date_key | Pass |
| unique_dim_product_product_id | Pass |
| unique_fact_sales_transaction_id | Pass |
| unique_silver_sales_transaction_id | Pass |
