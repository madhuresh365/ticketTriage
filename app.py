"""
Customer Support Ticket Triage System
-------------------------------------
Flask + SQLite + Pydantic + LLM (Groq free tier, OpenAI-compatible API).
If no API key is set, or the API fails, a rule-based engine is used instead,
so the app always works without any paid service.
"""
import csv
import io
import json
import os
import re
import sqlite3
import time
from datetime import datetime
from typing import Literal

import requests
from flask import Flask, jsonify, render_template, request
from pydantic import BaseModel, Field, ValidationError

# ------------------------------------------------------------------ config
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "tickets.db")

LLM_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
LLM_API_URL = "https://api.groq.com/openai/v1/chat/completions"
LLM_MODEL = os.getenv("LLM_MODEL", "llama-3.1-8b-instant")
MAX_RETRIES = 3
MAX_COMPLAINT_LEN = 2000
MAX_CSV_ROWS = 200

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit

TEAM_MAP = {
    "Billing": "Payments Team",
    "Bug Report": "Technical Support",
    "Account": "Account Support",
    "Other": "General Support",
}


# ------------------------------------------------------------------ Pydantic model
class TriageResult(BaseModel):
    category: Literal["Billing", "Bug Report", "Account", "Other"]
    priority: Literal["P1 - Critical", "P2 - High", "P3 - Medium", "P4 - Low"]
    sentiment: Literal["Positive", "Neutral", "Frustrated"]
    assigned_team: Literal["Payments Team", "Technical Support", "Account Support", "General Support"]
    drafted_reply: str = Field(min_length=20)


# ------------------------------------------------------------------ LLM prompt
SYSTEM_PROMPT = """You are an expert customer support triage assistant.
Analyze the customer complaint and respond with STRICT JSON only (no markdown, no extra text) using exactly these keys:
{
  "category": one of ["Billing", "Bug Report", "Account", "Other"],
  "priority": one of ["P1 - Critical", "P2 - High", "P3 - Medium", "P4 - Low"],
  "sentiment": one of ["Positive", "Neutral", "Frustrated"],
  "assigned_team": one of ["Payments Team", "Technical Support", "Account Support", "General Support"],
  "drafted_reply": a polite, professional, empathetic reply to the customer in 3-5 sentences, with no placeholders like [Name]
}
Category and team rules:
- Billing (refunds, charges, payments, invoices, subscriptions) -> Payments Team
- Bug Report (app crashes, errors, broken features) -> Technical Support
- Account (login, password, OTP, profile, locked or hacked accounts) -> Account Support
- Other (orders, delivery, general questions, feedback) -> General Support
Priority rules:
- P1 - Critical: security issue, hacked account, fraud, money lost, service completely down
- P2 - High: customer blocked from a key task, double charge, failed payment, crash on every use
- P3 - Medium: partial problem or delay with a workaround
- P4 - Low: questions, feedback, feature requests, compliments
"""


def extract_json(text):
    """Pull the first JSON object out of the model output (handles ```json fences)."""
    text = re.sub(r"```(?:json)?", "", text).strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON object found in model output")
    return json.loads(match.group(0))


def classify_with_ai(complaint):
    """Call the LLM with retries. Raises RuntimeError if every attempt fails."""
    headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}
    payload = {
        "model": LLM_MODEL,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f'Customer complaint:\n"""{complaint}"""'},
        ],
    }
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.post(LLM_API_URL, headers=headers, json=payload, timeout=20)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            result = TriageResult(**extract_json(content))
            result.assigned_team = TEAM_MAP[result.category]  # keep routing consistent
            return result
        except (requests.RequestException, KeyError, IndexError, ValueError, ValidationError) as err:
            last_error = err
            print(f"[AI] attempt {attempt}/{MAX_RETRIES} failed: {err}")
            if attempt < MAX_RETRIES:
                time.sleep(attempt)  # simple backoff: 1s, 2s
    raise RuntimeError(f"AI classification failed after {MAX_RETRIES} attempts: {last_error}")


# ------------------------------------------------------------------ rule-based fallback
CATEGORY_KEYWORDS = {  # order matters: on a tie, the first category wins
    "Bug Report": ["crash", "bug", "error", "not working", "broken", "freeze", "stuck", "glitch",
                   "blank screen", "doesn't work", "does not work", "not loading", "keeps closing"],
    "Billing": ["refund", "charge", "charged", "payment", "paid", "invoice", "bill", "subscription",
                "debit", "credit card", "money", "deducted", "transaction", "price", "upi", "wallet"],
    "Account": ["login", "log in", "password", "account", "sign in", "otp", "locked", "verify",
                "verification", "username", "profile", "hacked", "2fa", "two-factor", "authentication",
                "email address"],
}
P1_WORDS = ["hacked", "fraud", "unauthorized", "stolen", "security", "breach", "completely down",
            "site is down", "emergency", "lost money", "someone else"]
P2_WORDS = ["twice", "double", "can't log", "cannot log", "unable to log", "locked out", "crash",
            "failed", "deducted", "charged", "not received", "urgent", "every time", "refund"]
P4_WORDS = ["how do i", "how to", "question", "wondering", "suggestion", "feature request", "feedback",
            "thank", "is there", "would like to know", "curious"]
FRUSTRATED_WORDS = ["angry", "frustrat", "terrible", "worst", "ridiculous", "unacceptable", "disappointed",
                    "useless", "annoyed", "horrible", "fed up", "waste", "!!", "still", "again", "pathetic"]
POSITIVE_WORDS = ["thank", "great", "love", "appreciate", "awesome", "happy", "excellent", "good job"]

REPLY_BODIES = {
    "Billing": "Our Payments Team is reviewing your transaction now and will correct any incorrect "
               "charge or process an eligible refund to your original payment method.",
    "Bug Report": "Our Technical Support team has logged this issue and is investigating it. In the "
                  "meantime, updating to the latest app version and restarting the app may help.",
    "Account": "Our Account Support team will verify your identity and help restore secure access to "
               "your account. Please do not share your password or OTP with anyone.",
    "Other": "Our support team is looking into your request and will share an update with you shortly.",
}
RESPONSE_TIMES = {"P1 - Critical": "within 2 hours", "P2 - High": "within 24 hours",
                  "P3 - Medium": "within 2 business days", "P4 - Low": "within 3 business days"}


def has_any(text, words):
    return any(w in text for w in words)


def classify_with_rules(complaint):
    text = complaint.lower()

    scores = {cat: sum(text.count(w) for w in words) for cat, words in CATEGORY_KEYWORDS.items()}
    best = max(scores, key=scores.get)
    category = best if scores[best] > 0 else "Other"

    if has_any(text, FRUSTRATED_WORDS):
        sentiment = "Frustrated"
    elif has_any(text, POSITIVE_WORDS):
        sentiment = "Positive"
    else:
        sentiment = "Neutral"

    if has_any(text, P1_WORDS):
        priority = "P1 - Critical"
    elif has_any(text, P2_WORDS):
        priority = "P2 - High"
    elif has_any(text, P4_WORDS) and sentiment != "Frustrated":
        priority = "P4 - Low"
    else:
        priority = "P2 - High" if sentiment == "Frustrated" else "P3 - Medium"

    opening = ("We sincerely apologize for the frustration this has caused."
               if sentiment == "Frustrated" else "Thank you for reaching out to us.")
    reply = (f"Hello,\n\n{opening} {REPLY_BODIES[category]} You can expect an update "
             f"{RESPONSE_TIMES[priority]}. We appreciate your patience.\n\nBest regards,\nCustomer Support Team")

    return TriageResult(category=category, priority=priority, sentiment=sentiment,
                        assigned_team=TEAM_MAP[category], drafted_reply=reply)


def triage(complaint, use_ai=True):
    """Try AI first (if a key exists), otherwise / on failure use rules."""
    if use_ai and LLM_API_KEY:
        try:
            return classify_with_ai(complaint), "AI"
        except RuntimeError as err:
            print(f"[AI] falling back to rules: {err}")
    return classify_with_rules(complaint), "Rules"


# ------------------------------------------------------------------ database
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                sentiment TEXT NOT NULL,
                assigned_team TEXT NOT NULL,
                drafted_reply TEXT NOT NULL,
                engine TEXT NOT NULL,
                source TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                created_at TEXT NOT NULL
            )""")


def row_to_dict(row):
    d = dict(row)
    d["ticket_id"] = f"TKT-{d['id']:04d}"
    return d


def save_ticket(complaint, result, engine, source):
    with get_db() as conn:
        cur = conn.execute(
            """INSERT INTO tickets (complaint, category, priority, sentiment, assigned_team,
               drafted_reply, engine, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (complaint, result.category, result.priority, result.sentiment, result.assigned_team,
             result.drafted_reply, engine, source, datetime.now().strftime("%Y-%m-%d %H:%M")))
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
    return row_to_dict(row)


def process_many(complaints, use_ai, source):
    saved = []
    for c in complaints:
        result, engine = triage(c, use_ai)
        saved.append(save_ticket(c, result, engine, source))
    return saved


# ------------------------------------------------------------------ sample data
SAMPLE_TICKETS = [
    "I was charged twice for my order #45821. Please refund the extra payment immediately!",
    "I requested a refund 10 days ago and still haven't received it. This is unacceptable.",
    "My payment failed but the money was deducted from my bank account. Where is my money?",
    "Can you send me the invoice for my last month's subscription? I need it for my records.",
    "Your app charged my credit card for a premium plan I never signed up for.",
    "I cancelled my subscription last month but I was billed again this month. Fix this!!",
    "UPI payment shows successful on my side but your app says payment pending for 2 days.",
    "Why did the price change after I added the item to my cart? I was charged more than shown.",
    "I can't log in to my account. It keeps saying invalid password even after resetting it.",
    "I am not receiving the OTP on my phone so I cannot sign in.",
    "I think my account has been hacked. Someone else changed my email address and phone number.",
    "My account got locked after three login attempts. Please unlock it urgently.",
    "How do I change the username on my profile?",
    "I want to delete my account and all my personal data. What is the process?",
    "The verification email never arrives, so I can't verify my new account.",
    "Two-factor authentication stopped working after I changed my phone.",
    "The app crashes every time I open the payments page. I'm using Android 14.",
    "The website shows a blank screen after I log in. Tried two different browsers.",
    "I keep getting 'Error 500' when I try to upload my documents.",
    "The search feature is not working, it returns no results for anything.",
    "The app freezes when I try to apply a coupon code at checkout. Very frustrating.",
    "Notifications are broken, I don't get any alerts for my order updates.",
    "The iOS app keeps closing on its own after the latest update. Worst update ever.",
    "Images are not loading on the product pages, everything shows a broken icon.",
    "My order was supposed to arrive 5 days ago and it still hasn't been delivered.",
    "I received the wrong item in my package. I ordered a blue shirt and got a red one.",
    "Is there a way to schedule a delivery for a specific time slot?",
    "Do you ship internationally? I'm wondering if you deliver to Singapore.",
    "Just wanted to say thank you! Your support team solved my issue quickly. Great service.",
    "I have a suggestion: please add a dark mode to the app.",
    "The delivery agent was rude and left my package outside in the rain.",
    "What are your customer support working hours?",
    "Your entire website is completely down, none of our team members can access anything!",
    "I noticed an unauthorized transaction of Rs. 4,999 on my account. Is this fraud?",
]


# ------------------------------------------------------------------ routes
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/triage", methods=["POST"])
def api_triage():
    data = request.get_json(silent=True) or {}
    complaint = str(data.get("complaint", "")).strip()
    if len(complaint) < 10:
        return jsonify(error="Complaint must be at least 10 characters long."), 400
    complaint = complaint[:MAX_COMPLAINT_LEN]
    result, engine = triage(complaint, use_ai=True)
    return jsonify(ticket=save_ticket(complaint, result, engine, "Manual"))


@app.route("/api/samples", methods=["POST"])
def api_samples():
    data = request.get_json(silent=True) or {}
    tickets = process_many(SAMPLE_TICKETS, bool(data.get("use_ai")), "Sample")
    return jsonify(count=len(tickets), tickets=tickets)


@app.route("/api/upload", methods=["POST"])
def api_upload():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify(error="Choose a CSV file to upload."), 400
    if not file.filename.lower().endswith(".csv"):
        return jsonify(error="Only .csv files are supported."), 400
    try:
        text = file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return jsonify(error="The file must be UTF-8 encoded text."), 400

    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            return jsonify(error="The CSV file is empty."), 400
        fields = {f.strip().lower(): f for f in reader.fieldnames if f}
        column = next((fields[k] for k in ["complaint", "ticket", "message", "text", "description", "issue"]
                       if k in fields), None)
        if column is None:
            return jsonify(error="CSV needs a header column named 'complaint'."), 400
        complaints = [(row.get(column) or "").strip()[:MAX_COMPLAINT_LEN] for row in reader]
    except csv.Error as err:
        return jsonify(error=f"Could not read CSV: {err}"), 400

    complaints = [c for c in complaints if len(c) >= 10]
    if not complaints:
        return jsonify(error="No valid complaints found (each needs at least 10 characters)."), 400
    if len(complaints) > MAX_CSV_ROWS:
        return jsonify(error=f"Too many rows. Maximum is {MAX_CSV_ROWS}."), 400

    tickets = process_many(complaints, request.form.get("use_ai") == "true", "CSV")
    return jsonify(count=len(tickets), tickets=tickets)


@app.route("/api/tickets")
def api_tickets():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()
    return jsonify(tickets=[row_to_dict(r) for r in rows])


@app.route("/api/tickets/<int:ticket_id>/resolve", methods=["POST"])
def api_resolve(ticket_id):
    with get_db() as conn:
        row = conn.execute("SELECT status FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            return jsonify(error="Ticket not found."), 404
        new_status = "Open" if row["status"] == "Resolved" else "Resolved"
        conn.execute("UPDATE tickets SET status = ? WHERE id = ?", (new_status, ticket_id))
    return jsonify(status=new_status)


@app.route("/api/tickets", methods=["DELETE"])
def api_clear():
    with get_db() as conn:
        conn.execute("DELETE FROM tickets")
    return jsonify(message="All tickets deleted.")


@app.route("/api/stats")
def api_stats():
    with get_db() as conn:
        rows = conn.execute("SELECT category, priority, sentiment, status FROM tickets").fetchall()
    by_category = {c: 0 for c in TEAM_MAP}
    by_priority = {p: 0 for p in RESPONSE_TIMES}
    for r in rows:
        by_category[r["category"]] += 1
        by_priority[r["priority"]] += 1
    return jsonify(
        total=len(rows),
        urgent=by_priority["P1 - Critical"] + by_priority["P2 - High"],
        resolved=sum(1 for r in rows if r["status"] == "Resolved"),
        frustrated=sum(1 for r in rows if r["sentiment"] == "Frustrated"),
        by_category=by_category,
        by_priority=by_priority,
        ai_enabled=bool(LLM_API_KEY),
    )


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="File is too large. Maximum size is 2 MB."), 413


init_db()

if __name__ == "__main__":
    print("AI mode:", "ON (Groq)" if LLM_API_KEY else "OFF - using rule-based engine")
    app.run(debug=True)
