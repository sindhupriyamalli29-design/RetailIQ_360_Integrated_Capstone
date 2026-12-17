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


def page(index):
    app.radio[0].set_value(app.radio[0].options[index])
    check()


check()
page(1)
assert app.metric[1].value == "1,000,095"
app.selectbox[0].select("North")
check()
assert app.metric[1].value == "200,317"
page(2)
page(5)
page(3)
assert app.metric[0].value == "500"
click("Simulate Stock Shortage")
assert [m.value for m in app.metric] == ["20", "74", "54", "HIGH"]
password = secrets.token_urlsafe(24)
app.secrets["REVIEWER_PASSWORD"] = password
app.secrets["GEMINI_API_KEY"] = secrets.token_urlsafe(24)
page(4)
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
        page(3)
        # Reset only the test process rate limiter between independent scenarios.
        import streamlit as st
        st.cache_resource.clear()
        click("Generate Gemini recommendation")
        assert app.session_state.pending
        page(4)
        click(choice)
        row = app.session_state.audit[0]
        assert row["decision"] == choice.upper() and row["execution_status"] == "NOT_EXECUTED"
    assert len({r["recommendation_id"] for r in app.session_state.audit}) == 3
    page(3)
    click("Reset demo")
    assert app.metric[0].value == "500" and len(app.session_state.audit) == 3
    click("Lock reviewer controls")
    page(4)
    assert not app.json
print("Portal smoke checks passed. Gemini transport mocked.")
