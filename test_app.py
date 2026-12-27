"""The app is exercised with Streamlit's AppTest: no browser, no network, a fake model."""
import json
import os

from streamlit.testing.v1 import AppTest

import llm

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def fake_complete(model, system, user, temperature=0.0, max_tokens=1500):
    out = []
    for line in user.splitlines():
        row = json.loads(line)
        d = row["description"].lower()
        cat = "income_client" if row["amount"] > 0 else "software" if any(k in d for k in ("adobe", "github", "notion", "openai", "zoom", "aws", "amazon web")) else "uncertain"
        out.append({"id": row["id"], "category": cat, "confidence": "high"})
    return {"text": json.dumps({"results": out}), "latency_s": 0, "tokens": 0, "cached": False}


def test_happy_path_with_fake_model(monkeypatch):
    monkeypatch.setattr(llm, "complete", fake_complete)
    monkeypatch.setenv("GROQ_API_KEY", "test-not-a-real-key")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Use sample data").click().run()
    next(b for b in at.button if b.label == "Categorize").click().run()
    assert not at.exception
    assert any("Net profit" in m.label for m in at.metric)
    assert any("Self-employment tax" in m.label for m in at.metric)


def test_without_a_key_only_rules_run(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=30).run()
    next(b for b in at.button if b.label == "Use sample data").click().run()
    next(b for b in at.button if b.label == "Categorize").click().run()
    assert not at.exception
    assert any("No GROQ_API_KEY" in w.value for w in at.warning)


def test_estimate_tab_changes_with_profit():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.number_input[0].set_value(100000.0).run()
    total = next(m for m in at.metric if m.label == "Total federal tax").value
    at.number_input[0].set_value(20000.0).run()
    total2 = next(m for m in at.metric if m.label == "Total federal tax").value
    assert float(total.replace("$", "").replace(",", "")) > float(total2.replace("$", "").replace(",", ""))
