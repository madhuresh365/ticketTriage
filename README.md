# TriageDesk – Customer Support Ticket Triage System

An AI-powered web app that reads customer complaints and automatically assigns a
**category, priority, sentiment and support team**, and drafts a reply. A dashboard
shows ticket statistics with Chart.js. Tickets are stored in SQLite.

## Tech stack
Python, Flask, SQLite, Pydantic, HTML/CSS/JavaScript, Chart.js, Groq LLM API (free tier, optional).

## How the AI works
1. One structured prompt asks the LLM for **strict JSON** (category, priority, sentiment, team, reply).
2. The JSON is extracted and **validated with Pydantic** (only allowed values pass).
3. On API errors or invalid JSON it **retries up to 3 times** with backoff.
4. If there is no API key or all retries fail, a **rule-based keyword engine** classifies the
   ticket instead, so the app always works for free.

## Run it
```bash
python -m venv venv
venv\Scripts\activate          # Windows  (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

### Optional: turn on real AI (free)
Create a free key at https://console.groq.com/keys, then before `python app.py`:
```bash
set GROQ_API_KEY=your_key_here        # Windows CMD
$env:GROQ_API_KEY="your_key_here"     # Windows PowerShell
export GROQ_API_KEY=your_key_here     # macOS/Linux
```

## Features
- Triage a single complaint (Ctrl+Enter shortcut)
- Upload a CSV (needs a `complaint` column) – try `sample_tickets.csv`
- Load 34 built-in sample tickets
- Copy the drafted reply
- Dashboard: totals, critical/high, resolved, frustrated, category doughnut, priority bar chart
- Ticket history with search, category filter, resolve/reopen and delete all

## API endpoints
| Method | URL | Purpose |
|---|---|---|
| POST | /api/triage | Classify one complaint |
| POST | /api/upload | Classify a CSV file |
| POST | /api/samples | Load sample tickets |
| GET | /api/tickets | Ticket history |
| POST | /api/tickets/<id>/resolve | Toggle resolved |
| DELETE | /api/tickets | Delete all tickets |
| GET | /api/stats | Dashboard numbers |
