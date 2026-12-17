
import json
import os
import tkinter as tk
from tkinter import simpledialog

from google import genai
from google.genai import types
from warehouse_risk_advisor import analyze_warehouse_risks


def get_api_key():
    key = os.getenv("GEMINI_API_KEY")
    if key:
        return key

    root = tk.Tk()
    root.withdraw()
    try:
        key = simpledialog.askstring(
            "Gemini API Key",
            "Enter your Gemini API key:",
            show="*",
            parent=root,
        )
    finally:
        root.destroy()

    if not key:
        raise ValueError("Gemini API key was not provided.")
    return key


def generate_recommendations(risks=None):
    if risks is None:
        risks = analyze_warehouse_risks()

    if risks.empty:
        print("No high-risk inventory records found.")
        return []

    records = json.loads(
        risks.head(5).to_json(orient="records", date_format="iso")
    )

    prompt = f"""
You are the RetailIQ 360 Inventory Decision Copilot.

Analyze ONLY these validated warehouse inventory records:
{json.dumps(records, indent=2)}

Return one recommendation for EACH warehouse-product pair.

Rules:
- Do not invent quantities, lead times, forecasts or suppliers.
- Historical sales are company-wide, not warehouse-specific.
- Replenishment gaps are NOT approved purchase quantities.
- Do not claim stock transfers or orders have been executed.
- Require human approval before any inventory action.
- Currency is unspecified; do not add currency symbols.
- Historical revenue is not proven lost revenue.
- Do not claim high revenue without a comparison threshold.

For every recommendation:
1. Identify the exact warehouse_id and product_id.
2. Explain the inventory shortage.
3. Recommend practical inventory-manager actions.
4. Suggest checking other warehouses for transfer stock.
5. Identify missing information before replenishment.
6. State that human approval is required.

Return valid JSON matching the requested schema.
"""

    schema = {
        "type": "OBJECT",
        "properties": {
            "recommendations": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "warehouse_id": {"type": "STRING"},
                        "product_id": {"type": "STRING"},
                        "recommendation": {"type": "STRING"},
                    },
                    "required": [
                        "warehouse_id",
                        "product_id",
                        "recommendation",
                    ],
                },
            },
        },
        "required": ["recommendations"],
    }

    client = genai.Client(api_key=get_api_key())

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )

    if not response.text:
        raise RuntimeError("Gemini returned an empty response.")

    try:
        result = json.loads(response.text)
        recommendations = result["recommendations"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Invalid Gemini JSON response.") from exc

    expected = {
        (str(r["warehouse_id"]), str(r["product_id"]))
        for r in records
    }

    actual = [
        (r["warehouse_id"], r["product_id"])
        for r in recommendations
    ]

    if (
        len(actual) != len(expected)
        or len(set(actual)) != len(actual)
        or set(actual) != expected
        or any(
            not isinstance(r.get("recommendation"), str)
            or not r["recommendation"].strip()
            for r in recommendations
        )
    ):
        raise RuntimeError(
            "Gemini recommendations failed warehouse-product validation."
        )

    print(
        f"\nPASS: {len(recommendations)} individually matched "
        "AI recommendations generated."
    )

    return recommendations


if __name__ == "__main__":
    generate_recommendations()
