"""Streamlit app: bank lines -> categories (LLM labels only) -> tax estimate (plain code) -> quarterly plan."""
import os

import pandas as pd
import streamlit as st

import categorize as C
import tax_engine as t

st.set_page_config(page_title="Freelancer Tax Estimator", page_icon="🧾", layout="wide")
st.title("🧾 Freelancer Tax Estimator (US, federal)")
st.caption("An estimate to plan your quarterly payments. Single filer, federal tax only, standard deduction, no credits. "
           "Not tax advice. Check numbers on irs.gov or with a tax professional.")

OCCUPATION = "freelance data analyst or developer"


def api_key():
    try:
        if "GROQ_API_KEY" in st.secrets:
            return st.secrets["GROQ_API_KEY"]
    except Exception:  # noqa: BLE001
        pass
    return os.environ.get("GROQ_API_KEY")


def make_llm(model):
    import llm
    os.environ.setdefault("GROQ_API_KEY", api_key() or "")
    return lambda system, user: llm.complete(model, system, user, max_tokens=3000)["text"]


tab1, tab2, tab3 = st.tabs(["1. Income and expenses", "2. Tax estimate", "3. Quarterly plan"])

# ------------------------------------------------------------------ tab 1
with tab1:
    st.write("Upload a CSV with columns **date, description, amount** (money in is positive, money out is negative), "
             "or use the sample. The AI only picks a *label* for each line. It never touches an amount or a tax number.")
    c1, c2 = st.columns([2, 1])
    up = c1.file_uploader("Bank export CSV", type="csv")
    model = c2.text_input("Model (Groq)", "openai/gpt-oss-120b")
    use_sample = c2.button("Use sample data")
    if up is not None or use_sample:
        df = pd.read_csv(up) if up is not None else pd.read_csv("data/sample_transactions.csv")
        missing = {"date", "description", "amount"} - set(df.columns.str.lower())
        if missing:
            st.error(f"Missing columns: {sorted(missing)}")
        else:
            df.columns = df.columns.str.lower()
            df = df[["date", "description", "amount"]].dropna(subset=["description", "amount"]).reset_index(drop=True)
            df["id"] = range(1, len(df) + 1)
            st.session_state["rows"] = df.to_dict("records")
            st.session_state.pop("labels", None)
    rows = st.session_state.get("rows")
    if rows:
        st.write(f"{len(rows)} lines loaded.")
        if st.button("Categorize"):
            key = api_key()
            if key:
                with st.spinner("Labeling..."):
                    labels = C.categorize(rows, make_llm(model), OCCUPATION, passes=2)
            else:
                st.warning("No GROQ_API_KEY set, so only the built-in rules ran. Everything else is 'uncertain'.")
                labels = C.categorize(rows, lambda s, u: '{"results":[]}')
            st.session_state["labels"] = labels
        labels = st.session_state.get("labels")
        if labels:
            table = pd.DataFrame(rows).merge(pd.DataFrame(labels)[["id", "category", "note"]], on="id")
            st.write("Check the labels. Change any wrong one: **uncertain lines are NOT deducted** until you label them.")
            edited = st.data_editor(
                table[["id", "date", "description", "amount", "category", "note"]], hide_index=True, use_container_width=True,
                disabled=["id", "date", "description", "amount", "note"],
                column_config={"category": st.column_config.SelectboxColumn("category", options=list(C.CATEGORIES), required=True)})
            st.session_state["final_labels"] = [{"id": int(r.id), "category": r.category} for r in edited.itertuples()]
            ov = {"internet_phone": st.slider("Business share of internet + phone", 0, 100, 50) / 100,
                  "meals": 0.5}
            summ = C.summarize(rows, st.session_state["final_labels"], ov)
            st.session_state["summary"] = summ
            m = st.columns(4)
            m[0].metric("Client income", f"${summ['income']:,.0f}")
            m[1].metric("Deductible expenses", f"${summ['total_expenses']:,.0f}")
            m[2].metric("Net profit", f"${summ['net_profit']:,.0f}")
            m[3].metric("Still uncertain", f"{summ['uncertain_count']} lines", f"${summ['uncertain_amount']:,.0f}", delta_color="off")
            if summ["expenses_by_category"]:
                st.bar_chart(pd.Series(summ["expenses_by_category"]).sort_values(ascending=False))
            if summ["tax_payments_found"]:
                st.info(f"Found ${summ['tax_payments_found']:,.0f} in payments to the IRS. Confirm they are estimated payments for the year you are planning.")

# ------------------------------------------------------------------ tab 2
with tab2:
    summ = st.session_state.get("summary", {})
    c1, c2, c3 = st.columns(3)
    year = c1.selectbox("Tax year", t.SUPPORTED_YEARS, index=len(t.SUPPORTED_YEARS) - 1)
    profit = c1.number_input("Expected net profit for the whole year ($)", value=float(summ.get("net_profit", 60000.0)), step=1000.0,
                             help="Freelance income minus business expenses. Prefilled from step 1 if you used it (that is only part of a year if the statement is).")
    w2 = c2.number_input("W-2 wages from a regular job, same year ($)", value=0.0, step=1000.0)
    wh = c2.number_input("Tax already withheld from that job ($)", value=0.0, step=500.0)
    sed = c3.number_input("Self-employed health insurance + retirement contributions ($)", value=float(summ.get("se_health_insurance", 0.0)), step=500.0)
    prior_tax = c3.number_input("Last year's total tax ($, 0 = skip)", value=0.0, step=500.0)
    prior_agi = c3.number_input("Last year's AGI ($, 0 = skip)", value=0.0, step=1000.0)
    res = t.estimate_tax(year, profit, w2, sed)
    st.session_state["res"] = (res, wh, prior_tax or None, prior_agi or None)
    m = st.columns(4)
    m[0].metric("Self-employment tax", f"${res.se_tax:,.0f}")
    m[1].metric("Income tax", f"${res.income_tax:,.0f}")
    m[2].metric("Total federal tax", f"${res.total_tax:,.0f}")
    m[3].metric("Set aside from each payment", f"{(res.total_tax / profit if profit > 0 else 0):.1%}")
    steps = pd.DataFrame([
        ("Net profit", res.net_profit), ("Net SE earnings (x 0.9235)", res.se_net_earnings), ("Social Security (12.4%, capped)", res.social_security_tax),
        ("Medicare (2.9%)", res.medicare_tax), ("Half of SE tax (deduction)", -res.half_se_tax), ("AGI", res.agi),
        ("Standard deduction", -res.standard_deduction), ("QBI deduction (20%)", -res.qbi_deduction), ("Taxable income", res.taxable_income),
        ("Income tax", res.income_tax), ("Additional Medicare tax", res.additional_medicare_tax), ("TOTAL", res.total_tax)], columns=["Step", "$"])
    steps["$"] = steps["$"].map(lambda v: f"{v:,.2f}")
    st.dataframe(steps, hide_index=True, use_container_width=True)
    for w in res.warnings:
        st.warning(w)

# ------------------------------------------------------------------ tab 3
with tab3:
    res, wh, pt, pa = st.session_state.get("res", (None, 0, None, None))
    if res is None:
        st.info("Fill step 2 first.")
    else:
        plan = t.plan_payments(res, wh, pt, pa)
        if not plan.needs_payments:
            st.success("You expect to owe under $1,000 after withholding, so no estimated payments are required.")
        else:
            st.write(f"**Rule used:** {plan.safe_harbor_used} (the smaller of the two safe harbors).")
            c = st.columns(2)
            c[0].metric("Each quarter, to avoid the penalty", f"${plan.per_installment_minimum:,.0f}")
            c[1].metric("Each quarter, to owe nothing in April", f"${plan.per_installment_full:,.0f}")
            st.dataframe(pd.DataFrame({"Installment": ["1", "2", "3", "4"], "Due": plan.due,
                                       "Minimum ($)": round(plan.per_installment_minimum), "Full estimate ($)": round(plan.per_installment_full)}),
                         hide_index=True, use_container_width=True)
            st.write(f"**Simple habit:** move about **{plan.set_aside_pct:.0%}** of every client payment into a separate savings account.")
        for n in plan.notes:
            st.caption("• " + n)
        st.caption("Due dates move to the next business day when the 15th is a weekend or a federal holiday. "
                   "State income tax is not included. Pay at irs.gov/payments (Direct Pay).")
