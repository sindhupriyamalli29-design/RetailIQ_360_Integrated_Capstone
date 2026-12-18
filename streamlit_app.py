"""RetailIQ 360 mentor portal. No database or cloud pipeline connections."""
import hmac
import json
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="RetailIQ 360", layout="wide")
root = Path(__file__).parent
repo = "https://github.com/sindhupriyamalli29-design/RetailIQ_360_Integrated_Capstone"
source = repo + "/blob/master/"

@st.cache_data(max_entries=1, show_spinner=False)
def load_snapshot(path, modified_ns):
    return json.loads(path.read_bytes())


snapshot = root / "portal_snapshot.json"
data = load_snapshot(snapshot, snapshot.stat().st_mtime_ns)
item = data["item"]
inventory = data["inventory"]
s = st.session_state
s.setdefault("audit", [])
s.setdefault("shortage", False)
s.setdefault("pending", None)


def read_setting(name):
    try:
        return st.secrets.get(name)
    except FileNotFoundError:
        return None


def secret(name):
    value = read_setting(name)
    return value.strip() if isinstance(value, str) else ""


def reviewer_password():
    value = read_setting("REVIEWER_PASSWORD")
    if value is None:
        reason = "Set REVIEWER_PASSWORD at the top of Streamlit Secrets, before any [section]."
    elif not isinstance(value, str):
        reason = "REVIEWER_PASSWORD must be a quoted TOML string."
    elif not 16 <= len(value.strip()) <= 256:
        reason = "REVIEWER_PASSWORD must contain 16 to 256 characters after trimming outer whitespace."
    else:
        return value.strip()
    s.pop("until", None)
    s.pop("reviewer_tag", None)
    st.warning("Reviewer access is unavailable. " + reason)
    st.stop()


def require_reviewer():
    """Stop execution until this session passes the shared reviewer gate."""
    password = reviewer_password()
    # Invalidate existing access after rotation without storing the password.
    nonce = s.setdefault("reviewer_nonce", secrets.token_bytes(32))
    tag = hmac.digest(nonce, password.encode(), "sha256")
    if s.get("until", 0) <= time.time() or not hmac.compare_digest(s.get("reviewer_tag", b""), tag):
        s.pop("reviewer_tag", None)
        with st.form("review", clear_on_submit=True):
            entered = st.text_input("Reviewer password", type="password", max_chars=256)
            if st.form_submit_button("Unlock reviewer controls"):
                if hmac.compare_digest(entered.encode(), password.encode()):
                    s.reviewer_tag = tag
                    s.until = time.time() + 1800
                    st.rerun()
                else:
                    time.sleep(1)
                    st.error("Access denied.")
        st.stop()
    if st.button("Lock reviewer controls"):
        s.until = 0
        st.rerun()


@st.cache_resource
def quota():
    return threading.Lock(), []


def reserve():
    lock, attempts = quota()
    with lock:
        now = time.monotonic()
        attempts[:] = [t for t in attempts if now - t < 3600]
        if len(attempts) >= 12 or (attempts and now - attempts[-1] < 10):
            return False
        attempts.append(now)
        return True


def set_stock(shortage):
    s.shortage = shortage
    s.pending = None
    s.pop("decision", None)


def decide(choice):
    if not s.pending or not authorized:
        return
    s.audit.insert(0, dict(**s.pending, decision=choice, execution_status="NOT_EXECUTED",
                           timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="seconds")))
    s.pending = None
    s.decision = choice


pages = ["Project Overview", "Executive Dashboard", "AI Business Copilot", "Inventory Risk Heatmap",
         "Data Engineering & Fabric",
         "AI Inventory Advisor", "Human Approval", "Final Submission"]
with st.sidebar:
    st.title("RetailIQ 360")
    st.caption("INTEGRATED CAPSTONE")
    page = st.radio("Workspace", pages, label_visibility="collapsed")
    st.divider()
    st.caption("Synthetic retail data · Saved snapshot")
    st.link_button("Explore source on GitHub", repo)

st.caption("RETAILIQ 360   /   MENTOR DEMO")
st.title(page)
if page == "Project Overview":
    st.subheader("From a sales summary to a warehouse decision")
    st.write("Regional sales totals can hide a shortage at one warehouse. Explore the reporting "
             "model, then investigate a single product and decide whether to act on Gemini’s advice.")
    cols = st.columns(3)
    for col, title, value, desc in zip(cols, ["Data engineering", "Microsoft Fabric", "AI / ML"],
            ["24 / 24", "8", "1"], ["dbt checks passed in the saved run",
            "Gold tables in the export script", "warehouse-product pair in the simulation"]):
        with col.container(border=True):
            st.caption(title)
            st.metric(desc, value, label_visibility="collapsed")
            st.write(desc)
    st.subheader("How the tracks connect")
    st.markdown("**CSV + SQLite → DuckDB → dbt Silver → Gold → Parquet → OneLake → Power BI**")
    st.write("The advisor uses warehouse detail from Silver. This Streamlit portal reads a small "
             "snapshot, so exploring the dashboard never triggers Fabric or changes warehouse data.")
    st.info("Start with Executive Dashboard. Then open AI Inventory Advisor and simulate a shortage.")

elif page == "Executive Dashboard":
    st.caption("Saved Gold results · Inventory as of " + inventory["snapshot"] +
               " · Sales amounts in source units, currency unspecified")
    regions = pd.DataFrame(data["regions"]).set_index("region")
    region = st.selectbox("Sales region", ["All regions", *regions.index])
    sales = data["sales"] if region == "All regions" else regions.loc[region]
    a, b, c, d = st.columns(4)
    a.metric("Net sales · billions", f"{sales['net_sales_revenue']/1e9:,.3f}")
    b.metric("Transactions", f"{sales['total_transactions']:,.0f}")
    c.metric("Returns · all regions", f"{data['returns']['total_returns']:,}")
    d.metric("Units on hand · all sites", f"{inventory['total_available_units']:,.0f}")
    st.caption("The region filter affects sales only. Returns and inventory are company-wide.")
    st.subheader("Regional net sales")
    view = regions if region == "All regions" else regions.loc[[region]]
    st.bar_chart((view.net_sales_revenue / 1e9).rename("Billions"), color="#00796B", height=235)
    with st.expander("View exact sales figures"):
        st.dataframe(view, width="stretch")
    st.subheader("Replenishment candidates by warehouse")
    st.write(f"{inventory['replenishment_candidates']:,} low or out-of-stock records across "
             f"{inventory['total_warehouses']} warehouses · Silver counts reconciled with Gold")
    sites = pd.DataFrame(data["warehouses"]).set_index("warehouse_id")
    limit = st.slider("Show highest counts", 5, len(sites), 10)
    st.bar_chart(sites.nlargest(limit, "candidates"), sort=False, color="#4164A5", height=260)

    from portal_summary import render_summary

    st.subheader("AI Executive Summary")
    st.caption("Company-wide snapshot across all regions. Dashboard filters and simulated stock changes "
               "do not affect this report. Reviewer access required.")
    require_reviewer()
    render_summary(data, secret, reserve)

elif page == "AI Business Copilot":
    st.caption("Read-only analysis of the saved retail snapshot. Amounts use unspecified source units.")
    require_reviewer()
    from portal_copilot import render_copilot

    render_copilot(data, secret, reserve)

elif page == "Inventory Risk Heatmap":
    from portal_heatmap import render_heatmap

    render_heatmap(data)

elif page == "Data Engineering & Fabric":
    st.markdown("**Bronze / raw** · Synthetic CSV and SQLite sources land in DuckDB.\n\n"
                "**Silver** · dbt applies sales rules and calculates inventory status.\n\n"
                "**Gold** · Dimensions, sales facts and KPI tables feed Parquet exports. "
                "The desktop pipeline syncs files to OneLake and requests a Fabric run.")
    st.info("Saved evidence only. These links show implementation and local tests. "
            "No live Fabric execution or Power BI refresh is reported here.")
    st.markdown(f"[Architecture]({source}docs/System_Architecture.md) · "
                f"[Pipeline stages]({source}run_retailiq_pipeline.py) · "
                f"[Gold export]({source}export_gold_to_parquet.py)")
    tests = (root / "docs/dbt-results.md").read_text()
    st.markdown(tests.replace("# dbt test results", "### Saved dbt results"))

elif page in ("AI Inventory Advisor", "Human Approval"):
    record = dict(item)
    if s.shortage:
        record["quantity_on_hand"] = 20
    qty = record["quantity_on_hand"]
    gap = max(0, record["reorder_level"] - qty)
    risk = "CRITICAL" if not qty else "HIGH" if gap else "LOW"
    record.update(replenishment_gap=gap, risk_level=risk)
    st.subheader("Warehouse W006   /   Product P09512")
    cols = st.columns(4)
    for col, label, value in zip(cols, ["On hand", "Reorder level", "Gap", "Risk"],
                                 [qty, record["reorder_level"], gap, risk]):
        col.metric(label, value)
    if page == "AI Inventory Advisor":
        if gap:
            st.warning("Simulated shortage · 500 → 20 units. The gap is not a purchase quantity.")
        else:
            st.success("Healthy inventory · Saved Silver baseline")
        left, right = st.columns(2)
        left.button("Simulate Stock Shortage", disabled=s.shortage, on_click=set_stock,
                    args=(True,), type="primary")
        right.button("Reset demo", on_click=set_stock, args=(False,))
        st.caption("Reset discards pending advice and retains decisions in this session.")
    require_reviewer()
    authorized = True
    key = secret("GEMINI_API_KEY")
    if page == "AI Inventory Advisor":
        if not key:
            st.warning("Gemini is unavailable. Configure the hosting secret to enable generation.")
        if st.button("Generate Gemini recommendation", disabled=not (key and gap) or bool(s.pending)):
            if not reserve():
                st.warning("Please wait. The app allows 12 attempts per hour, at least 10 seconds apart.")
            else:
                with st.spinner("Checking the shortage with Gemini…"):
                    try:
                        from portal_gemini import recommend
                        model = secret("GEMINI_MODEL") or "gemini-3.5-flash-lite"
                        advice = recommend(pd.DataFrame([record]), key, model)[0]["recommendation"]
                        s.pending = dict(**record, recommendation_id=str(uuid.uuid4()),
                                         recommendation=advice, model=model)
                        st.rerun()
                    except Exception:
                        st.error("No validated response. Ask the host to check model access, key and quota.")
        if s.pending:
            st.success("Recommendation ready. Open Human Approval to record a decision.")
            st.text(s.pending["recommendation"])
    else:
        st.info("NOT_EXECUTED · No purchase order or stock transfer is performed.")
        if s.pending:
            st.text(s.pending["recommendation"])
            st.caption(s.pending["recommendation_id"])
            for col, choice in zip(st.columns(3), ["Approve", "Reject", "Skip"]):
                if col.button(choice, type="primary" if choice == "Approve" else "secondary"):
                    decide(choice.upper())
                    st.rerun()
        elif s.get("decision"):
            st.success("Decision recorded in this session · " + s.decision)
        else:
            st.write("Generate a recommendation in AI Inventory Advisor first.")
        st.subheader("Session audit history")
        st.caption("Private to this browser session. Reloading or ending the session can clear it.")
        if not s.audit:
            st.write("No decisions yet.")
        for row in s.audit:
            with st.expander(f"{row['timestamp_utc']} · {row['decision']} · NOT_EXECUTED"):
                st.json(row)
else:
    st.subheader("Mentor walkthrough")
    st.markdown("""1. Filter sales by region and inspect warehouse replenishment counts.
2. In **AI Inventory Advisor**, simulate a stock shortage. Confirm the gap is 54.
3. Unlock with the reviewer password shared privately and generate advice.
4. Open **Human Approval**, review the text and choose Approve, Reject or Skip.
5. Expand the audit entry. Return to the advisor to reset the simulation.""")
    st.link_button("Open the GitHub submission", repo)
    for title, path in [("Engineering · saved dbt checks", "docs/dbt-results.md"),
                        ("Fabric · OneLake synchronization", "upload_gold_to_fabric.py"),
                        ("AI · grounded recommendations", "ai_inventory_advisor.py"),
                        ("Human review · desktop audit workflow", "inventory_approval_workflow.py")]:
        st.markdown(f"[{title}]({source}{path})")
    st.caption("No verified public Power BI report or Word submission was supplied.")
