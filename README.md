# PaisaBack

**An AI agent that gets stuck invoices paid, for small Indian suppliers.**

Most reminder tools just nag. PaisaBack finds out *why* an invoice is unpaid,
checks the documents, drafts the fix, waits for the owner's approval, and
follows up until the money arrives.



<!-- Add a screenshot: save one as docs/screenshot.png and uncomment the next line -->
<!-- ![PaisaBack screen](docs/screenshot.png) -->

## The story it is built around

| Step | What happens |
|---|---|
| 1 | Invoice 104: 1,000 boxes × Rs 240 = **Rs 2,40,000**, 40 days overdue |
| 2 | The buyer replies: *"10 boxes short"* |
| 3 | The agent checks the delivery slip, which confirms **990** received |
| 4 | Code calculates a **Rs 2,400** credit note, and the new total is **Rs 2,37,600** |
| 5 | The owner approves, and the buyer promises a payment date |
| 6 | The date is missed, so a reminder is drafted with the exact balance |
| 7 | Rs 1,00,000 arrives, then Rs 1,37,600, and the invoice is **paid** |

## Features

- **Diagnoses three problems:** missing delivery document, quantity mismatch, wrong PO or GSTIN
- **Drafts fixes:** credit notes, corrected invoices and buyer messages
- **Owner approval:** nothing is sent until you click approve
- **Follow-ups:** payment promises, missed-date reminders and partial payments
- **Full audit trail:** every action is logged with its reason

## Safety, enforced by code rather than by the AI

- **Money is never calculated by the AI.** `money.py` does all the maths in whole paise.
  Rupee amounts in drafted messages must match figures the code computed.
- **The AI can only draft.** The database itself refuses to mark a draft as sent
  unless the owner approved it.
- **Buyer messages are data, not instructions.** They are labelled as untrusted,
  shown as plain text, and tested against prompt injection.
- **Each agent run is limited.** It can touch one invoice only and take at most `MAX_AGENT_STEPS` steps.
- **When information is missing, the agent asks the owner.** For example, it never assumes a delivery without a slip.

## Quick start (Windows PowerShell)

```
git clone https://github.com/OWNER/REPO.git
cd REPO
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env        # then put your Groq key in .env
.\.venv\Scripts\python -m streamlit run app.py
```

On macOS or Linux, use `python3 -m venv .venv`, `source .venv/bin/activate` and `cp .env.example .env`.

Get a free API key at [console.groq.com/keys](https://console.groq.com/keys).
Never commit `.env`; it is already in `.gitignore`.

## Try it

1. Click **Import sample invoices**. Six invoices load, each stuck for a different reason.
2. Click a row to open an invoice. The **Detected issues** column shows what the code found.
3. In **Conversation**, pick an example buyer reply (or type one), then click **Add buyer reply**.
4. Click **Run agent on this invoice**.
5. Open **Drafts** and click **Approve and send** or **Reject**.
6. In **Payments**, record money as it reaches your bank. Partial payments work.
7. To test a missed promise, move **Today's date** in the sidebar forward and click **Check missed promises**.

| Invoice | Problem | What the agent should do |
|---|---|---|
| 101 | None, not due yet | Nothing urgent |
| 102 | No delivery slip on file | Ask the owner, never assume delivery |
| 103 | PO number has two digits swapped | Draft a corrected invoice with the buyer's PO |
| 104 | 10 boxes short | Draft a Rs 2,400 credit note |
| 105 | GSTIN check digit is wrong | Draft a correction once a valid GSTIN is given |
| 106 | No visible problem | Ask the buyer what is holding up payment |

## How it works

```
 invoices.csv ─► importer.py ─► database.py (SQLite) ◄─► money.py (paise maths)
                                     ▲
                       tools.py ─────┘   the only actions the AI may take
                          ▲
       agent.py + prompts.py            LangGraph tool-use loop (Groq)
                          ▲
 app.py (Streamlit) ─► approvals.py      owner approves = the only way to send
                    └► followups.py      balances, payments, promises
```

### The agent graph (LangGraph)

`agent.py` builds the agent as a [LangGraph](https://github.com/langchain-ai/langgraph) graph.
The model is called with the Groq SDK, and the tools and safety checks are plain Python.
`agent_plain.py` keeps the same loop written without a framework, for comparison.

```mermaid
graph TD
    START([start]) --> call_model
    call_model -->|asked for tools| run_tools
    call_model -->|done or AI error| END([end])
    run_tools -->|more to do| call_model
    run_tools -->|finish called| END
    run_tools -->|out of steps| step_limit
    step_limit --> END
```

| File | Job |
|---|---|
| `app.py` | Streamlit screen for the owner |
| `agent.py` | The agent as a LangGraph graph: call_model, run_tools, step_limit |
| `agent_plain.py` | The same agent as a plain `for` loop (for learning) |
| `prompts.py` | The agent's rules |
| `tools.py` | Tool definitions and their safety checks |
| `approvals.py` | Approve or reject drafts, and owner notes |
| `followups.py` | Balances, payments, promises and missed dates |
| `money.py` | Paise conversion, credit notes, balances, GSTIN check |
| `database.py` | Tables and save/read functions |
| `importer.py` | Loads and validates the CSV |
| `test_*.py` | 26 tests: maths, the full 104 story with a fake AI, and the screen |

## Tests

```
.\.venv\Scripts\python -m pytest -q
```

The tests use a scripted fake AI, so they are free, fast and need no API key.
GitHub Actions runs them on every push.

## Configuration (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `GROQ_API_KEY` | none | Your Groq key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Model used by the agent |
| `MAX_AGENT_STEPS` | `8` | Most steps one agent run may take |
| `DB_PATH` | `data/paisaback.db` | SQLite database file |

## Limits of version 1

- The inbox is simulated: you type the buyer's replies. There is no real email or WhatsApp yet.
- Sending is simulated: approved drafts go into the conversation.
- There is no login, and no live Tally or payment-gateway connection.
- Prices are treated as GST-inclusive.
- Groq's free tier allows about 100 requests a day, and one agent run uses up to 8.
- Invoice and message text is sent to Groq when the agent runs.

## Roadmap

Real email, then login, then PDF document reading, then a daily automatic check, then WhatsApp, then Tally import.
