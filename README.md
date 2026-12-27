# Freelancer Tax Estimator (US, federal)

US freelancers get no tax withheld, so they must work out and pay **quarterly estimated tax** themselves, on top of a
15.3% self-employment tax. Many learn this the hard way in April. This tool turns a bank export into a tax estimate and a
payment plan: how much to pay each quarter, by when, and what share of every client payment to set aside.

**Not tax advice.** It is an estimate for planning. Scope is deliberately small (see Limits). Check figures on irs.gov or with a tax professional.

## How it works

```
bank CSV --> categorize.py (LLM picks a LABEL per line, rules + human review) --> net profit
net profit --> tax_engine.py (plain code, no AI) --> SE tax + income tax --> quarterly plan
```

The model only chooses a label such as `software` or `personal`. It never sees a tax rate and never produces a dollar
figure. Deduction shares (meals 50%, internet/phone 50% placeholder, others 100%) come from a table in `categorize.py`.
Lines the model is unsure about, or that break a rule, become `uncertain`, and **uncertain lines are never deducted** until a person relabels them in the app.

Safety rules around the model (`categorize.py`):
- IRS payments are recognised by rule and counted as taxes already paid, not as an expense.
- A list of clearly personal merchants (Netflix, DoorDash, grocery chains...) can never become a deduction.
- Money-in cannot be an expense and money-out cannot be income.
- `meals` and `travel` are accepted only when the bank line itself gives a business reason (client, conference, meeting...).
- Low confidence becomes `uncertain`.
- The app asks the model **twice** (second time in reverse order, so batches differ) and keeps a label only if both answers agree.

## What the engine computes (single filer)

Net profit -> x 0.9235 -> Social Security 12.4% up to the wage base (W-2 wages use up the cap first) + Medicare 2.9% ->
half of SE tax is deducted -> standard deduction -> 20% QBI deduction (limited by 20% of taxable income; reduced by
self-employed health insurance and retirement contributions) -> brackets. Plus 0.9% Additional Medicare tax over $200,000.
Quarterly plan: the smaller of 90% of this year's tax or 100% of last year's (110% if last year's AGI was over $150,000),
no payments needed if you expect to owe under $1,000. Due dates move for weekends and federal holidays.

Numbers (`tax_data.json`), all single filer:

| | 2026 | 2027 |
|---|---|---|
| Standard deduction | $16,100 | $16,600 |
| 10% / 12% / 22% / 24% / 32% / 35% / 37% start at | $0 / 12,400 / 50,400 / 105,700 / 201,775 / 256,225 / 640,600 | $0 / 12,800 / 52,025 / 109,125 / 208,325 / 264,550 / 661,375 |
| Social Security wage base | $184,500 | $192,300 |
| QBI full-deduction limit (taxable income) | $201,750 | $208,300 |

Sources: IRS IR-2025-103 (Rev. Proc. 2025-32) for 2026, IRS IR-2026-133 (Rev. Proc. 2026-35) for 2027, SSA wage-base announcements.
2024 and 2025 are in the file only so the engine can be cross-checked.

## Checks and results

**Tax engine** (`pytest`, `eval_engine.py`)
- A $60,000-profit example worked out by hand matches to the cent ($12,037.20 total for 2026).
- The 2027 bracket function reproduces the cumulative tax amounts printed in the IRS table in Rev. Proc. 2026-35 exactly.
- Cross-check against an independent open-source calculator (`tenforty`, built on OpenTaxSolver), ~800 random profiles for 2024 and 2025:
  SE tax differs by $0.00; QBI differs by $0.00 when there are no SE deductions; income tax differs by $0.00 at $100k+ taxable income and by up to ~$6 below it (the IRS Tax Table rounds to $50 steps, this engine uses the formula).
  With health-insurance/retirement deductions `tenforty` does not reduce QBI; the IRS rule (Treas. Reg. 1.199A-3(b)(1)(vi)) does and so does this engine. All 405 such cases were reproduced exactly once that one difference was applied.
  The cross-check covers the formulas. It cannot cover 2026/2027 because `tenforty` stops at 2025; those years rest on the IRS tables above.

**Categorizer** (`eval.py`): 178 bank-style lines, labels written by me, model `openai/gpt-oss-120b` on Groq (free tier), Dec 2026.
"Unsafe" = a personal / unclear / transfer line labeled as a deductible expense. "Missed" = a truly deductible line not deducted.

| | accuracy | unsafe | missed | deduction too high / too low |
|---|---|---|---|---|
| Rules only (no model) | 19.7% | 0/54 | 110/110 | $0 / $27,308 |
| Run 1: model alone | 94.9% | 0/54 | 0/110 | $0 / $0 |
| Run 1: model + rules | 96.1% | 0/54 | 0/110 | $0 / $0 |
| Run 2: model + rules (different batches) | 91.0% | 2/54 ($181) | 3/110 | $181 / $1,005 |
| Runs 1 and 2 must agree | 91.0% | 0/54 | 9/110 | $0 / $4,017 |

What the numbers say, honestly:
- The model is good at this task, and the rules add a little (two food-delivery lines it called `uncertain`).
- It is **not perfectly repeatable**. In run 2 one batch of answers looks misaligned with its lines (Verizon labeled `travel`, a Logitech webcam labeled `bank_fees`), which produced two over-deductions (APPLE.COM/BILL, Costco) that no rule could catch.
- That is why the app asks twice and keeps only agreeing labels. On these two runs that gave 0 unsafe lines, at the price of 9 lines sent to human review. This was worked out on the same data that exposed the problem, so treat it as a design fix that still needs a fresh run to confirm.
- 178 lines, one model, synthetic descriptions, author-written labels. Real bank statements are messier. Use the review table in the app.

## Run it

```bash
pip install -r requirements.txt
python -m pytest -q                                   # 47 tests, no key and no network needed
python estimate.py --year 2027 --profit 60000         # command line estimate
streamlit run app.py                                  # app (set GROQ_API_KEY in Streamlit secrets or env for the AI step)
python eval.py --replay results/llm_labels.json --replay2 results/llm_labels_run2.json   # re-score saved model answers
python eval.py                                        # live run, needs GROQ_API_KEY
pip install tenforty && python eval_engine.py         # independent cross-check
```

## Limits (on purpose)

Single filer, US resident, federal tax only (no state tax), standard deduction, no credits, no itemizing, no loss carry-over.
Above the QBI income limit the QBI deduction is set to 0 and the app warns that the estimate may be too high.
Equipment is deducted in full (real rules depend on Section 179 / de minimis choices). The internet/phone business share is a placeholder you can change.
Home office, vehicle mileage, and the exact underpayment-penalty amount are not modelled. 2027 due dates (including 18 Jan 2028) come from the weekend/holiday rule; confirm on irs.gov.

## Files

`tax_engine.py` engine and quarterly plan, `tax_data.json` numbers with sources, `categorize.py` labeling and rules, `app.py` Streamlit app, `estimate.py` CLI,
`eval.py` categorizer scoring, `eval_engine.py` independent cross-check, `make_data.py` builds the labeled set, `results/` saved outputs, `tests/`.
