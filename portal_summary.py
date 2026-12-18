"""Company-wide summaries sourced exclusively from approved snapshot aggregates."""
import hashlib
import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import streamlit as st


def require(valid):
    if not valid:
        raise ValueError("Invalid executive summary inputs")


def number(row, name):
    value = row[name]
    require(type(value) in (int, float))
    amount = Decimal(str(value))
    require(amount.is_finite() and amount >= 0 and amount == amount.quantize(Decimal("0.01")))
    return amount


def count(row, name):
    value = row[name]
    require(type(value) is int and value >= 0)
    return value


def ratio(n, d):
    require(d > 0)
    return (Decimal(n) / d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def period(dates):
    start, end = (date.fromisoformat(dates[k]) for k in ("start", "end"))
    require(start <= end)
    return f"{start} to {end}"


def prepare_facts(data):
    """Validate cross-model totals and project only the facts used in the report."""
    sales, returns, stock = data["sales"], data["returns"], data["inventory"]
    dates = data["reporting_periods"]
    day = date.fromisoformat(dates["inventory"]["as_of"])
    require(str(day) == stock["snapshot_date"] == stock["snapshot"])
    transactions = count(sales, "total_transactions")
    net = number(sales, "net_sales_revenue")
    gross = number(sales, "gross_revenue")
    discounts = number(sales, "total_discount_amount")
    average = ratio(net, transactions)
    require(gross - discounts == net and average == number(sales, "average_transaction_value"))

    regions = {}
    for row in data["regions"]:
        name = row["region"]
        require(name in ("North", "South", "East", "West", "Central") and name not in regions)
        amount = number(row, "net_sales_revenue")
        volume = count(row, "total_transactions")
        require(ratio(100 * amount, net) == number(row, "revenue_contribution_pct"))
        regions[name] = (amount, volume)
    require(len(regions) == 5 and sum(v[0] for v in regions.values()) == net)
    require(sum(v[1] for v in regions.values()) == transactions)
    top_sales = max(v[0] for v in regions.values())
    top_volume = max(v[1] for v in regions.values())
    leaders = sorted(k for k, v in regions.items() if v[0] == top_sales)
    busiest = sorted(k for k, v in regions.items() if v[1] == top_volume)
    sales_unit = " each" if len(leaders) > 1 else ""
    volume_unit = " each" if len(busiest) > 1 else ""

    returned = count(returns, "returned_transactions")
    total_returns = count(returns, "total_returns")
    refunds = number(returns, "total_refund_amount")
    return_rate = ratio(100 * returned, transactions)
    require(returned <= min(transactions, total_returns))
    require(count(returns, "total_transactions") == transactions)
    require(return_rate == number(returns, "transaction_return_rate_pct"))
    require(net == number(returns, "sales_after_discounts"))
    require(net - refunds == number(returns, "sales_after_refunds"))

    low, out, records = (count(stock, k) for k in
                         ("low_stock_records", "out_of_stock_records", "total_inventory_records"))
    candidates = low + out
    candidate_rate = ratio(100 * candidates, records)
    require(count(stock, "in_stock_records") + candidates == records)
    require(candidates == count(stock, "replenishment_candidates"))
    require(candidate_rate == number(stock, "replenishment_candidate_pct"))
    return {
        "Executive overview": (
            f"Sales after refunds totaled {net - refunds:,.2f}. Across "
            f"{count(stock, 'total_warehouses'):,} warehouses, {out:,} warehouse-product records "
            "showed zero stock."
        ),
        "Sales": (
            f"Net sales reached {net:,.2f} across {transactions:,} transactions, averaging "
            f"{average:,.2f} per transaction. Gross sales were {gross:,.2f} before "
            f"{discounts:,.2f} in discounts."
        ),
        "Regions": (
            f"{', '.join(leaders)} led net sales with {top_sales:,.2f}{sales_unit} "
            f"({ratio(100*top_sales, net):.2f}% of total sales{sales_unit}). "
            f"{', '.join(busiest)} recorded the most transactions at {top_volume:,}{volume_unit}."
        ),
        "Returns": (
            f"{total_returns:,} completed returns involved {returned:,} transactions "
            f"({return_rate:.2f}% of sales transactions). Refunds totaled {refunds:,.2f}."
        ),
        "Inventory": (
            f"{candidates:,} of {records:,} warehouse-product records ({candidate_rate:.2f}%) "
            f"qualified for replenishment review, including {low:,} low-stock records and "
            f"{out:,} stockouts."
        ),
        "Management actions": "",
        "Sources and dates": (
            f"Sales and regions · gold_sales_kpis and gold_regional_sales · {period(dates['sales'])}\n"
            f"Returns · gold_returns_kpis · {period(dates['returns'])}\n"
            f"Inventory · gold_inventory_kpis · {day}\n"
            "Saved synthetic snapshot, all regions. Amounts are in unspecified source units."
        ),
    }


# Constrain explanations as well as figures. Never interpolate model prose into the report.
OPTIONS = {
    "Executive overview": {
        "availability": "Company-wide stock totals can hide shortages at individual sites.",
        "refunds": "Refunds explain the difference between net sales and sales after refunds.",
    },
    "Sales": {
        "net": "Use net sales to compare the value of transactions after discounts.",
        "average": "The average describes transaction size across regions, not customer spending over time.",
    },
    "Regions": {
        "volume": "Compare transaction size alongside volume when reviewing regional performance.",
        "scope": "Regional totals alone cannot identify which warehouse needs stock.",
    },
    "Returns": {
        "basis": "The rate counts transactions with returns, not individual units.",
        "causes": "These totals do not identify why customers returned items.",
    },
    "Inventory": {
        "threshold": "Low stock includes items exactly at the reorder level, even with no shortfall.",
        "scope": "A product can appear at several warehouses, so the count is not a unique product total.",
    },
    "Management actions": {
        "stock": "Review stockouts in the heatmap first. Check available stock at other sites before "
                 "proposing a transfer for human approval.",
        "returns": "Review return reasons with operations staff before changing product policies. "
                   "Check the heatmap for stockouts requiring attention.",
        "regions": "Compare regional transaction sizes before changing sales priorities. "
                   "Review warehouse shortages separately with the inventory team.",
    },
}


def unique_fields(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def validate_choices(text):
    require(isinstance(text, str) and 0 < len(text) <= 2048)
    selected = json.loads(text, object_pairs_hook=unique_fields)
    require(isinstance(selected, dict) and selected.keys() == OPTIONS.keys())
    for section, choice in selected.items():
        require(isinstance(choice, str) and choice in OPTIONS[section])
    return selected


def generate(facts, secret, reserve):
    key = secret("GEMINI_API_KEY")
    if not key:
        reason = "Gemini key unavailable."
    elif not reserve():
        reason = "Shared limit reached. Allow 10 seconds between attempts and up to 12 per hour."
    else:
        try:
            from portal_business_ai import request_summary

            model = secret("GEMINI_MODEL") or "gemini-3.5-flash-lite"
            choices = validate_choices(request_summary(facts, OPTIONS, key, model))
            return compose(facts, choices, "Gemini-assisted · Verified figures and AI-selected explanations")
        except Exception:
            # No provider errors, untrusted model text or credentials in the UI or download.
            reason = "Gemini did not return a validated response."
    defaults = {section: next(iter(options)) for section, options in OPTIONS.items()}
    return compose(facts, defaults, "Deterministic fallback · No AI content. " + reason)


def compose(facts, choices, label):
    sections = {}
    for section, text in facts.items():
        extra = OPTIONS[section][choices[section]] if section in OPTIONS else ""
        sections[section] = f"{text} {extra}".strip()
    return label, sections


def as_markdown(label, sections):
    lines = ["# RetailIQ 360 Executive Summary", label]
    for heading, body in sections.items():
        lines.extend(["## " + heading, body.replace("\n", "  \n")])
    return "\n\n".join(lines) + "\n"


def render_summary(data, secret, reserve):
    """Called only after the same reviewer gate used for inventory decisions."""
    try:
        facts = prepare_facts(data)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        st.session_state.pop("executive_summary", None)
        st.error("Summary unavailable. The snapshot totals or reporting dates failed validation.")
        return
    signature = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    if st.button("Generate AI Executive Summary", type="primary"):
        with st.spinner("Preparing the executive briefing…"):
            st.session_state.executive_summary = (signature, *generate(facts, secret, reserve))
    saved = st.session_state.get("executive_summary")
    if not saved or saved[0] != signature:
        return
    _, label, sections = saved
    if label.startswith("Deterministic"):
        st.warning(label)
    else:
        st.success(label)
    with st.container(border=True):
        for heading, body in sections.items():
            st.markdown(f"**{heading}**")
            st.markdown(body.replace("\n", "  \n"))
    report = as_markdown(label, sections)
    st.download_button("Download Markdown", report, file_name="RetailIQ_360_Executive_Summary.md",
                       mime="text/markdown", on_click="ignore")
    with st.expander("Copy summary text"):
        st.code(report, language=None, wrap_lines=True)
