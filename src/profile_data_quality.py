
import duckdb

DB_PATH = "data/retailiq.duckdb"

conn = duckdb.connect(DB_PATH, read_only=True)

checks = {
    "Total sales records": """
        SELECT COUNT(*) FROM raw.sales
    """,

    "Invalid quantity": """
        SELECT COUNT(*) FROM raw.sales
        WHERE TRY_CAST(quantity AS INTEGER) IS NULL
           OR TRY_CAST(quantity AS INTEGER) <= 0
    """,

    "Invalid unit price": """
        SELECT COUNT(*) FROM raw.sales
        WHERE TRY_CAST(unit_price AS DOUBLE) IS NULL
           OR TRY_CAST(unit_price AS DOUBLE) <= 0
    """,

    "Missing region": """
        SELECT COUNT(*) FROM raw.sales
        WHERE region IS NULL OR TRIM(region) = ''
    """,

    "Invalid discount": """
        SELECT COUNT(*) FROM raw.sales
        WHERE TRY_CAST(discount_pct AS DOUBLE) IS NULL
           OR TRY_CAST(discount_pct AS DOUBLE)
              NOT BETWEEN 0 AND 100
    """,

    "Duplicate transaction IDs": """
        SELECT COALESCE(SUM(record_count - 1), 0)
        FROM (
            SELECT transaction_id, COUNT(*) AS record_count
            FROM raw.sales
            GROUP BY transaction_id
            HAVING COUNT(*) > 1
        )
    """
}

print("RETAILIQ 360 - DATA QUALITY PROFILE")
print("-" * 48)

results = {}

for name, query in checks.items():
    count = conn.execute(query).fetchone()[0]
    results[name] = count
    print(f"{name:28} : {count:,}")

print("-" * 48)

expected = {
    "Total sales records": 1_000_000,
    "Invalid quantity": 1,
    "Invalid unit price": 1,
    "Missing region": 1,
    "Invalid discount": 1,
    "Duplicate transaction IDs": 1
}

assert results == expected, (
    f"Unexpected data quality results: {results}"
)

print("DATA QUALITY PROFILING PASSED")

conn.close()
