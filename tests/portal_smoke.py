"""Run from the repository root with python -m pytest (or set PYTHONPATH to the root and run this file)."""
from unittest.mock import patch
import secrets
from streamlit.testing.v1 import AppTest

app = AppTest.from_file("../streamlit_app.py", default_timeout=30)


def check():
    app.run()
    assert not app.exception, app.exception


def click(label):
    next(b for b in app.button if b.label == label and not b.disabled).click()
    check()


def page(name):
    app.radio[0].set_value(name)
    check()


check()
page("Executive Dashboard")
assert app.metric[1].value == "1,000,095"
app.selectbox[0].select("North")
check()
assert app.metric[1].value == "200,317"
page("Data Engineering & Fabric")
page("Final Submission")
page("AI Inventory Advisor")
assert app.metric[0].value == "500"
click("Simulate Stock Shortage")
assert [m.value for m in app.metric] == ["20", "74", "54", "HIGH"]
app.secrets.clear()
app.secrets["review"] = {"REVIEWER_PASSWORD": secrets.token_urlsafe(24)}
page("Human Approval")
assert "before any [section]" in app.warning[0].value
assert not app.text_input
for invalid, message in [
    (secrets.randbits(60), "quoted TOML string"),
    ({"nested": secrets.token_hex(16)}, "quoted TOML string"),
    ("  ", "16 to 256"),
    (" " + secrets.token_hex(8)[:15] + " ", "16 to 256"),
    (secrets.token_hex(129), "16 to 256"),
]:
    app.secrets["REVIEWER_PASSWORD"] = invalid
    check()
    assert message in app.warning[0].value and not app.text_input
for size in (16, 256):
    candidate = secrets.token_hex(size // 2)
    app.secrets["REVIEWER_PASSWORD"] = " " + candidate + " "
    check()
    assert app.text_input and not app.json
    app.text_input[0].input(candidate)
    click("Unlock reviewer controls")
    assert not app.text_input
password = secrets.token_urlsafe(24)
app.secrets["REVIEWER_PASSWORD"] = password
app.secrets["GEMINI_API_KEY"] = secrets.token_urlsafe(24)
page("Human Approval")
assert not any(b.label == "Approve" for b in app.button)
app.text_input[0].input("incorrect")
click("Unlock reviewer controls")
assert app.error
app.text_input[0].input(password)
click("Unlock reviewer controls")
with patch("portal_gemini.genai.Client") as client:
    client.return_value.models.generate_content.return_value.text = (
        '{"recommendations":[{"warehouse_id":"W006","product_id":"P09512",'
        '"recommendation":"Test fixture for human review"}]}')
    for choice in ["Approve", "Reject", "Skip"]:
        page("AI Inventory Advisor")
        # Reset only the test process rate limiter between independent scenarios.
        import streamlit as st
        st.cache_resource.clear()
        click("Generate Gemini recommendation")
        assert app.session_state.pending
        page("Human Approval")
        click(choice)
        row = app.session_state.audit[0]
        assert row["decision"] == choice.upper() and row["execution_status"] == "NOT_EXECUTED"
    assert len({r["recommendation_id"] for r in app.session_state.audit}) == 3
    page("AI Inventory Advisor")
    click("Reset demo")
    assert app.metric[0].value == "500" and len(app.session_state.audit) == 3
    click("Lock reviewer controls")
    page("Human Approval")
    assert not app.json
print("Portal smoke checks passed. Gemini transport mocked.")
