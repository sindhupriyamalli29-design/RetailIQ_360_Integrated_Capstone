
import csv
import random
from datetime import date, timedelta
from pathlib import Path

random.seed(45)

BASE_DIR = Path(__file__).resolve().parent.parent
SALES_FILE = BASE_DIR / "data/raw/sales/retail_sales.csv"
OUTPUT_DIR = BASE_DIR / "data/raw/returns"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = OUTPUT_DIR / "retail_returns.csv"
TOTAL_RETURNS = 100_000

# Select 100,000 distinct, valid sales transactions.
selected_ids = set(random.sample(range(501, 1_000_001), TOTAL_RETURNS))

reasons = [
    "Damaged Product",
    "Wrong Item",
    "Quality Issue",
    "Customer Changed Mind",
    "Late Delivery",
]

columns = [
    "return_id",
    "transaction_id",
    "return_date",
    "customer_id",
    "product_id",
    "return_quantity",
    "refund_amount",
    "return_reason",
    "return_status",
]

return_count = 0

with SALES_FILE.open(newline="", encoding="utf-8") as sales_file, \
     OUTPUT_FILE.open("w", newline="", encoding="utf-8") as output_file:

    reader = csv.DictReader(sales_file)
    writer = csv.DictWriter(output_file, fieldnames=columns)
    writer.writeheader()

    for sale in reader:
        transaction_number = int(sale["transaction_id"][3:])

        if transaction_number not in selected_ids:
            continue

        quantity = int(sale["quantity"])
        unit_price = float(sale["unit_price"])
        discount = float(sale["discount_pct"])

        return_quantity = random.randint(1, quantity)

        refund_amount = round(
            return_quantity * unit_price * (1 - discount / 100),
            2,
        )

        sale_date = date.fromisoformat(sale["transaction_date"])
        return_date = sale_date + timedelta(days=random.randint(1, 30))

        # Keep returns within the reporting cutoff.
        if return_date > date(2026, 12, 15):
            return_date = date(2026, 12, 15)

        return_count += 1

        writer.writerow({
            "return_id": f"RET{return_count:07d}",
            "transaction_id": sale["transaction_id"],
            "return_date": return_date.isoformat(),
            "customer_id": sale["customer_id"],
            "product_id": sale["product_id"],
            "return_quantity": return_quantity,
            "refund_amount": refund_amount,
            "return_reason": random.choice(reasons),
            "return_status": "COMPLETED",
        })

print(f"Returns generated: {return_count:,}")
print(f"Columns: {len(columns)}")
print(f"Output: {OUTPUT_FILE}")

assert return_count == TOTAL_RETURNS

print("Returns dataset generation completed successfully.")
