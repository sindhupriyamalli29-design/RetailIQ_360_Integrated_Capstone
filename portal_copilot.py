"""Reviewer-only, session-local snapshot chat."""
import json
import time
from dataclasses import dataclass

import streamlit as st

from portal_queries import MAX_INPUT, Result, Unsupported, query
from portal_summary import OPTIONS, unique_fields

HISTORY_LIMIT = 10
SUGGESTIONS = (
    "What are total net sales?", "What is the return rate?",
    "Which region has the highest sales?", "Compare East and North",
    "Show inventory overview", "Which warehouse has the most candidates?",
    "How many stockouts are there?", "Stock for P09512 at W006", "Show reporting periods",
)


@dataclass(frozen=True)
class Answer:
    question: str
    result: Result
    explanation: str
    label: str


def validated_explanation(text, options):
    if not isinstance(text, str) or len(text) > 256:
        raise ValueError("Invalid response")
    obj = json.loads(text, object_pairs_hook=unique_fields)
    if not isinstance(obj, dict) or set(obj) != {"choice"} or not isinstance(obj["choice"], str):
        raise ValueError("Invalid selection")
    if obj["choice"] not in options:
        raise ValueError("Unknown selection")
    return options[obj["choice"]]


def answer(data, question, previous, secret, reserve):
    try:
        result = query(data, question, previous)
    except Unsupported as exc:
        # Do not repeat or store a rejected prompt, even in the current session.
        return Answer("Unsupported question", Result(str(exc), "", ""), "", "No query run")
    except (LookupError, ValueError, TypeError, ArithmeticError, OSError, EOFError):
        return Answer("Snapshot check", Result("I could not verify the requested data. "
                      "Please check the saved snapshot.", "", ""), "", "Data unavailable")
    if result.topic == "Dates":
        return Answer(question, result, "", "Verified dates · No AI needed")

    options = OPTIONS[result.topic]
    key = secret("GEMINI_API_KEY")
    if not key:
        reason = "Gemini key unavailable"
    elif not reserve():
        reason = "Shared limit reached · 10 seconds between attempts, 12 per hour"
    else:
        try:
            from portal_business_ai import request_explanation

            model = secret("GEMINI_MODEL") or "gemini-3.5-flash-lite"
            response = request_explanation(result.text, options, key, model)
            interpretation = validated_explanation(response, options)
            return Answer(question, result, interpretation, "Gemini-assisted · AI-selected explanation")
        except Exception:
            reason = "No validated Gemini response"
    return Answer(question, result, next(iter(options.values())), "Deterministic fallback · " + reason)


EXAMPLES = SUGGESTIONS + (
    "How many buyers purchased more than once?",
    "Top five products by revenue",
    "Which suppliers are linked to stockouts?",
)
BASES = {
    "sale_day": "Transaction dates", "sale_month": "Transaction months",
    "return_month": "Return events", "cohort": "Original sale cohort",
    "inventory": "Inventory snapshot", "customers": "Full customer purchase period",
    "catalog": "Catalog snapshot", "aligned_sales": "Sales through inventory snapshot",
}


def _name(field):
    return (field.replace("_rate_pct", "_rate").replace("_pct", "_rate")
            .replace("_", " ").capitalize().replace(" id", " ID"))


def _period(window):
    basis, start, end = window["basis"], window["start"], window["end"]
    dates = start if start == end else f"{start} to {end}"
    return BASES[basis] + (" · " + dates if dates else " · effective date unavailable")


def _format(value, unit=""):
    from decimal import Decimal

    if value is None:
        return "WITHHELD"
    if unit.startswith("amount") or unit == "percent":
        return f"{Decimal(value):,.2f}" + ("%" if unit == "percent" else "")
    return f"{value:,}" if isinstance(value, int) else value


def _summary(result):
    row = result["rows"][0]
    metric = _name(result["metric"])
    value = _format(row["value"], result["unit"])
    if result["unit"] == "units":
        value += " units"
    scope = [", ".join(values) for values in result["filters"].values()]
    if result["operation"] == "rank":
        scope.extend(row[field] for field in result["group_by"])
        metric = ("Highest " if result["sort"] == "desc" else "Lowest ") + metric.lower()
    elif len(result["rows"]) > 1:
        return metric + (" · " + " / ".join(scope) if scope else "")
    return " · ".join([metric, *scope, value])


def _table(result):
    records = []
    for row in result["rows"]:
        fields = (["rank"] if "rank" in row else []) + result["group_by"]
        record = {_name(field): row[field] for field in fields}
        record[_name(result["metric"])] = _format(row["value"], result["unit"])
        for field, value in row.items():
            if field not in fields and field not in ("status", "value", result["metric"]):
                unit = "amount" if field in ("net_sales", "refunds") else ""
                record[_name(field)] = _format(value, unit)
        records.append(record)
    return records


def _display(turn):
    status = turn["status"]
    if status == "ERROR":
        st.error(turn["message"])
        return
    if status == "CLARIFICATION":
        st.info(turn["message"])
        return
    if status == "UNSUPPORTED":
        st.warning(turn["message"])
        example = "What are total net sales?"
        if "warehouse" in turn["message"].lower():
            example = "Which warehouse has the most candidates?"
        elif "supplier" in turn["message"].lower():
            example = "Which suppliers are linked to stockouts?"
        st.caption("Try asking “" + example + "”")
        return
    assisted = turn["interpretation"] == "gemini"
    st.caption(("Gemini-assisted interpretation" if assisted else "Deterministic interpretation")
               + " · " + turn["message"])
    if "windows" in turn:
        for window in turn["windows"]:
            st.text(_period(window["period"]))
    else:
        result = turn["result"]
        st.text(_summary(result))
        if result.get("overview"):
            st.text(" · ".join(_summary(r) for r in result["overview"]))
        if result["group_by"] or len(result["rows"][0]) > 2:
            st.dataframe(_table(result), hide_index=True, width="stretch")
        st.caption(_period(result["period"]) + " · " + result["definition"])
        if result["limitations"]:
            st.caption(" ".join(result["limitations"]))
    st.caption("Source · " + ", ".join(turn["sources"]))


def render_copilot(data, secret, reserve):
    import portal_intents as intents

    state = st.session_state
    identity = intents.scope(state)
    if state.get("copilot_scope") != identity:
        state.copilot_scope = identity
        state.copilot_history = []
        intents.reset(state)
    history = state.copilot_history
    st.write("Ask about sales, customers, products, returns, inventory or suppliers. "
             "Answers use verified snapshots and exclude Advisor simulations.")
    st.caption("Screened questions and relevant filters may be sent to Gemini when authorized. "
               "Omit private details. I may ask for clarification. This session keeps the last 10 exchanges.")
    with st.expander("Suggested questions", expanded=not history):
        cols = st.columns(3)
        selected = None
        for index, prompt in enumerate(EXAMPLES):
            if cols[index % 3].button(prompt, width="stretch"):
                selected = prompt
        st.caption("After a product lookup, try “What about W007?”")
    if st.button("Clear Conversation"):
        history.clear()
        intents.reset(state)
        st.rerun()
    typed = st.chat_input("Ask a business question or reply to a clarification", max_chars=MAX_INPUT)
    question = selected or typed
    if question:
        state.copilot_turn = state.get("copilot_turn", 0) + 1
        with st.spinner("Checking the snapshot…"):
            turn = intents.submit(question, state.copilot_turn, state, secret, reserve)
        if turn["status"] == "ERROR" and state.get("until", 0) <= time.time():
            st.rerun()
        history.append(turn)
        del history[:-HISTORY_LIMIT]
    for turn in history:
        with st.chat_message("user"):
            st.text(turn["question"] or "Question not retained")
        with st.chat_message("assistant"):
            _display(turn)
