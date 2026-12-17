
from ai_inventory_advisor import generate_recommendations
from warehouse_risk_advisor import analyze_warehouse_risks
from inventory_approval_workflow import request_approval


def main():
    print("=" * 65)
    print("RETAILIQ 360 - AI INVENTORY DECISION WORKFLOW")
    print("=" * 65)

    risks = analyze_warehouse_risks()

    if risks.empty:
        print("No inventory risks found.")
        return

    top_risks = risks.head(5)

    print("\nGenerating structured Gemini recommendations...")

    try:
        recommendations = generate_recommendations(top_risks)
    except Exception as exc:
        print(f"AI generation failed: {exc}")
        print("No approval decisions requested.")
        return

    recommendation_map = {
        (r["warehouse_id"], r["product_id"]): r["recommendation"]
        for r in recommendations
    }

    decisions = []

    for index, (_, risk) in enumerate(top_risks.iterrows(), start=1):
        risk_data = risk.to_dict()

        key = (
            str(risk_data["warehouse_id"]),
            str(risk_data["product_id"]),
        )

        print(f"\nReviewing recommendation {index}/{len(top_risks)}")

        decision = request_approval(
            risk=risk_data,
            recommendation=recommendation_map[key],
        )

        decisions.append(decision)

    print("\n" + "=" * 65)
    print("RETAILIQ 360 - APPROVAL SUMMARY")
    print("=" * 65)

    for decision in decisions:
        print(
            f"{decision['warehouse_id']} / "
            f"{decision['product_id']} -> "
            f"{decision['decision']}"
        )

    print("\nTotal reviewed:", len(decisions))
    print(
        "Approved:",
        sum(d["decision"] == "APPROVE" for d in decisions),
    )
    print(
        "Rejected:",
        sum(d["decision"] == "REJECT" for d in decisions),
    )
    print(
        "Skipped:",
        sum(d["decision"] == "SKIP" for d in decisions),
    )
    print("Execution status: NOT_EXECUTED")


if __name__ == "__main__":
    main()
