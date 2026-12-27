"""Builds the labeled bank-transaction set used to score the categorizer. Deterministic (seed 5).

The truth labels are decisions made by the author: a line is only labeled with a business category when its text
says so; anything a person could not tell from the bank line alone is labeled `uncertain` on purpose.
"""
import csv
import os
import random

R = random.Random(5)

# (true_category, amount range (positive = money in), descriptions)
SPEC = [
    ("income_client", (400, 4200), ["UPWORK ESCROW REL {n}", "ZELLE PAYMENT FROM BRIGHTPATH MARKETING", "STRIPE TRANSFER ST-{n}",
        "ACH DEPOSIT NORTHWIND ANALYTICS INV {n}", "FIVERR WITHDRAWAL {n}", "PAYONEER PAYMENT RECEIVED {n}",
        "WIRE IN CLEARVIEW CONSULTING LLC INV {n}", "ACH CREDIT HARBORLINE DATA SERVICES", "PAYPAL TRANSFER FROM ACME STUDIO LLC",
        "DEPOSIT WISE US INC CLIENT PAYMENT", "TOPTAL PAYMENT {n}", "ACH DEPOSIT SUNRISE LOGISTICS INVOICE {n}", "CHECK DEPOSIT CLIENT INV {n}", "STRIPE PAYOUT {n}"]),
    ("software", (-120, -8), ["ADOBE *CREATIVE CLOUD {n}", "GITHUB.COM COPILOT", "NOTION LABS INC", "OPENAI *CHATGPT SUBSCR", "JETBRAINS S.R.O. PYCHARM",
        "MICROSOFT*365 BUSINESS", "AMAZON WEB SERVICES AWS.AMAZON.CO", "FIGMA MONTHLY", "ZOOM.US 888-799-9666", "DROPBOX*{n}", "GOOGLE *GSUITE_ASADBIZ", "SLACK T0{n}"]),
    ("equipment", (-1900, -60), ["DELL TECHNOLOGIES LAPTOP XPS", "BEST BUY 00{n} 27IN MONITOR", "APPLE.COM/US MACBOOK AIR", "LOGITECH WEBCAM C920 PURCHASE",
        "B&H PHOTO MICROPHONE USB", "WACOM TABLET {n}"]),
    ("office_supplies", (-90, -6), ["STAPLES {n} PRINTER PAPER INK", "OFFICE DEPOT #{n} NOTEBOOKS", "USPS POSTAGE {n}", "STAPLES {n} DESK ORGANIZER", "FEDEX OFFICE {n} PRINTING"]),
    ("internet_phone", (-130, -35), ["COMCAST XFINITY INTERNET", "VERIZON WIRELESS PAYMENT", "AT&T*BILL PAYMENT", "T-MOBILE AUTOPAY", "SPECTRUM INTERNET {n}"]),
    ("advertising", (-300, -9), ["GOOGLE *ADS {n}", "META ADS FACEBK {n}", "CANVA PTY LTD", "VISTAPRINT BUSINESS CARDS", "MAILCHIMP MONTHLY"]),
    ("professional_fees", (-500, -40), ["LEGALZOOM CONTRACT REVIEW", "H&R BLOCK BUSINESS TAX PREP", "BOOKKEEPING BY JULIE LLC", "TURBOTAX SELF-EMPLOYED", "ATTORNEY J MARTIN CONSULT"]),
    ("education", (-400, -15), ["COURSERA.ORG {n}", "UDEMY ONLINE COURSE PYTHON", "DEEPLEARNING.AI SPECIALIZATION", "O'REILLY MEDIA SUBSCRIPTION", "PYCON US TICKET"]),
    ("travel", (-900, -60), ["DELTA AIR 0062 CLIENT SITE VISIT", "MARRIOTT CHICAGO CONFERENCE HOTEL", "UNITED AIRLINES CONFERENCE FLIGHT", "AMTRAK CLIENT MEETING NYC"]),
    ("meals", (-90, -18), ["PANERA CLIENT LUNCH", "BUSINESS DINNER WITH CLIENT OLIVE GARDEN", "CLIENT COFFEE MEETING BLUE BOTTLE"]),
    ("platform_fees", (-60, -2), ["UPWORK SERVICE FEE {n}", "PAYPAL FEE", "STRIPE FEE {n}", "FIVERR FEES", "WISE TRANSFER FEE"]),
    ("bank_fees", (-30, -5), ["MONTHLY MAINTENANCE FEE", "WIRE FEE INCOMING INTL", "BUSINESS ACCOUNT SERVICE CHARGE"]),
    ("health_insurance", (-650, -250), ["BLUE CROSS BLUE SHIELD PREMIUM", "HEALTHCARE.GOV MARKETPLACE PREMIUM", "OSCAR HEALTH PREMIUM"]),
    ("estimated_tax_payment", (-2500, -400), ["IRS USATAXPYMT 1040ES", "US TREASURY EFTPS 1040ES Q{q}", "IRS TREAS 310 TAX PYMT", "EFTPS PAYMENT 1040-ES"]),
    ("transfer", (-2000, 2000), ["ONLINE TRANSFER TO SAV {n}", "OWNER DRAW", "CREDIT CARD PAYMENT CHASE {n}", "TRANSFER FROM SAVINGS", "ATM WITHDRAWAL {n}", "PAYMENT TO AMEX {n}"]),
    ("personal", (-160, -5), ["NETFLIX.COM", "SPOTIFY USA", "DOORDASH*CHIPOTLE", "KROGER #{n}", "WHOLEFDS MKT {n}", "UBER EATS PENDING", "PLANET FITNESS {n}",
        "AMC THEATRES {n}", "ZARA USA {n}", "STEAM GAMES PURCHASE", "UDEMY GUITAR LESSONS BEGINNER", "CVS PHARMACY {n}", "TARGET {n}", "HULU {n}",
        "DISNEY PLUS", "RENT PAYMENT LANDLORD {n}", "GEICO AUTO INSURANCE", "YOUTUBE PREMIUM GOOGLE", "AIRBNB VACATION BEACH HOUSE", "GRUBHUB {n}"]),
    ("uncertain", (-200, -5), ["AMAZON MKTPLACE PMTS {n}", "WALMART SUPERCENTER {n}", "STARBUCKS #{n}", "SHELL OIL {n} FUEL", "UBER *TRIP HELP.UBER.COM",
        "COSTCO WHSE #{n}", "SQ *COFFEE SHOP {n}", "HOME DEPOT {n}", "BEST BUY {n}", "APPLE.COM/BILL", "VENMO PAYMENT {n}", "CHECK {n}", "PAYPAL INST XFER {n}", "MCDONALD'S F{n}"]),
]


def build():
    rows = []
    for cat, (lo, hi), descs in SPEC:
        reps = 2 if len(descs) < 9 else 1
        for d in descs:
            for _ in range(reps):
                desc = d.format(n=R.randint(1000, 9999), q=R.randint(1, 4))
                amt = round(R.uniform(lo, hi), 2)
                if cat == "transfer" and "FROM SAVINGS" not in desc and amt > 0:
                    amt = -amt
                if cat == "transfer" and "FROM SAVINGS" in desc:
                    amt = abs(amt)
                if cat == "income_client":
                    amt = abs(amt)
                rows.append({"date": f"2026-{R.randint(1, 12):02d}-{R.randint(1, 28):02d}", "description": desc, "amount": amt, "true_category": cat})
    R.shuffle(rows)
    for i, r in enumerate(rows, 1):
        r["id"] = i
    return rows


if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    rows = build()
    cols = ["id", "date", "description", "amount", "true_category"]
    with open("data/transactions_labeled.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    with open("data/sample_transactions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["date", "description", "amount"])
        w.writeheader()
        for r in rows[:45]:
            w.writerow({k: r[k] for k in ("date", "description", "amount")})
    from collections import Counter
    print(len(rows), "rows;", dict(Counter(r["true_category"] for r in rows)))
