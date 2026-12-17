
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

APPROVAL_FILE = (
    Path(__file__).resolve().parent
    / "data"
    / "inventory_approvals.jsonl"
)


def request_approval(risk, recommendation):
    if not isinstance(recommendation, str) or not recommendation.strip():
        raise ValueError("Valid AI recommendation required.")

    recommendation_id = f"REC-{uuid.uuid4().hex[:12].upper()}"

    print("\n" + "=" * 65)
    print("RETAILIQ 360 - INVENTORY DECISION")
    print("=" * 65)

    print(f"Recommendation ID: {recommendation_id}")
    print(f"Warehouse: {risk['warehouse_id']}")
    print(f"Product: {risk['product_id']}")
    print(f"Risk: {risk['risk_level']}")
    print(f"Stock: {risk['quantity_on_hand']}")
    print(f"Reorder level: {risk['reorder_level']}")
    print(f"Replenishment gap: {risk['replenishment_gap']}")

    print("\nAI Recommendation:")
    print(recommendation)

    while True:
        decision = input(
            "\nDecision (approve/reject/skip): "
        ).strip().lower()

        decision_map = {
            "approve": "APPROVE",
            "approved": "APPROVE",
            "reject": "REJECT",
            "rejected": "REJECT",
            "skip": "SKIP",
            "skipped": "SKIP",
        }

        if decision in decision_map:
            decision = decision_map[decision]
            break

        print("Enter approve, reject, or skip.")

    record = {
        "recommendation_id": recommendation_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "warehouse_id": str(risk["warehouse_id"]),
        "product_id": str(risk["product_id"]),
        "risk_level": str(risk["risk_level"]),
        "quantity_on_hand": int(risk["quantity_on_hand"]),
        "reorder_level": int(risk["reorder_level"]),
        "replenishment_gap": int(risk["replenishment_gap"]),
        "ai_recommendation": recommendation,
        "decision": decision,
        "execution_status": "NOT_EXECUTED",
    }

    APPROVAL_FILE.parent.mkdir(parents=True, exist_ok=True)

    with APPROVAL_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"\nDecision recorded: {decision}")
    print("Execution status: NOT_EXECUTED")

    return record
