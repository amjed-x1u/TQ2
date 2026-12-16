# TQ2: instant QR payment risk for Algeria

**TQ2** decides, in a few milliseconds, whether an instant QR payment should be **approved**, sent to a
**review** queue, or **blocked** until an analyst checks it. For every payment it shows the signals behind the
decision in plain language, and it records what the analyst decided.

> **Prototype.** The model is trained on **synthetic** data (QR-Sim DZ), not on real Algerian transactions.
> APPROVE, REVIEW and BLOCK are **recommendations** for a human analyst. A flagged payment is a candidate case,
> not a confirmed fraud. Nothing in this project moves money.

---

## 1. The problem

Instant QR payments are fast, so fraud has little time to be stopped. The bank needs to:

1. **Classify** each payment as APPROVE, REVIEW or BLOCK.
2. **Explain** the main signals to the analyst.
3. **Queue** the doubtful cases and record the analyst's disposition (confirmed fraud, legitimate, escalated).
4. **Measure** fraud detection and false alarms **separately**, on data the model never saw during training.

## 2. What is in this project

| Requirement | Where it is met |
|---|---|
| Score and classify each payment | `qtrust/engine.py`, `qtrust/xgb.py`, `qtrust/policy.py` |
| Plain-language signals for the analyst | `qtrust/policy.py` (`describe_signal`, `reasons`) |
| Analyst queue and dispositions | `app_pages/review_queue.py`, `qtrust/workflow.py` |
| Basic decision log | `data/decision_log.jsonl`, shown on **Decision log** |
| Fraud detection and false alarms, reported separately | **Model and evaluation** page, dashboard |
| Time-based split, no label or future information | `training/features_qrsim.py`, `reports/qrsim/evaluation.json` |
| Hard case: burst of small payments from a new device | **Hard case demo** page, `qtrust/demo.py` |
| Clearly labelled synthetic Algerian data (DZD, local merchants) | `training/generate_qrsim_dz.py`, `docs/DATA_QRSIM.md` |

Extra: a signed-QR layer (Ed25519 merchant signatures, replay protection, merchant registry) that can raise a
payment to VERIFY or BLOCK when the QR itself is not genuine. It is in `qtrust/qr/`.

Built for the hackathon on top of that:

| Feature | What it does | Where |
|---|---|---|
| Check before you pay | The customer sees five plain checks (genuine QR, registered shop, the shop they chose, fresh code, payment pattern) before any money moves. A "fake sticker" button shows a quishing attack being stopped. | **Customer: pay with a QR code**, `qtrust/qr/ui.py` |
| Ask the customer first | REVIEW cases can go to the customer ("was this you?") instead of an analyst. Yes releases the payment; "not me" puts the case first in the analyst queue. BLOCK always goes to an analyst. | **Analyst review queue**, `qtrust/workflow.py` |
| Cost and thresholds | What each way of deciding costs in DZD (fraud lost, analyst time, held payments, messages), with thresholds chosen by cost on validation and costed on test. The app's own thresholds are not changed. | **Cost and thresholds**, `qtrust/costs.py` |
| Decision agent | Recommends or decides APPROVE / REVIEW / BLOCK, with a human or the agent in control. | **Analyst review queue**, `qtrust/agent.py` |
| Scam warning | Before paying, the customer says why they pay. Known scam stories (a fine by QR, a caller, a prize, a fake seller, a relative by message) give a warning in English, French, Arabic or Darija; a "stop" warning must be acknowledged before Confirm works. Separate warning signs (someone on the phone now, someone posing as Algérie Poste or bank staff, a request for a code, a link to install an app) are a "stop" whatever reason was chosen, because scammers often tell victims what to answer. Fixed rules decide the level; Claude may reword it when `QTRUST_AGENT_ENGINE=claude`, falling back to the rule text. The Darija texts are a first draft for a native speaker to check. | **Customer: pay with a QR code**, `qtrust/scam.py` |
| Community scam reports | A payer reports a QR code as a scam (one report per customer and shop; the customer is kept only as a salted hash). From 3 reports in 30 days (ASSUMPTION) other payers see a warning, even when shopping, and the shop's self-check says its sticker may have been swapped. Reports never block: analysts confirm or dismiss them. | **Customer: pay with a QR code**, **Merchant: check my QR sticker**, **Analyst: QR case details**, `qtrust/community.py` |
| Daily safety limit | The payer sets their own daily cap (default 50,000 DZD, like BaridiMob's published cap). Lowering applies at once; raising waits 24 hours (ASSUMPTION), because scam callers tell victims to raise their limit. A payment over what is left cannot be confirmed. | **Customer: pay with a QR code**, `qtrust/limits.py` |
| Stress test | Fraud patterns written outside the training generator, plus your own, run through the real engine. It reports honestly what is missed (mules on old or registered accounts, slow night-time testing). The simulation page also shows precision at a real-world fraud rate. | **Stress test**, **Model simulation**, `qtrust/stress.py` |
| Mule network | A second check on receivers, across many payers: a daily watch list from the last 14 days (many distinct payers, mostly first-time, payments the model finds odd), with no labels. Chosen on validation, measured on test: it lists 753 of 872 mule and fake-merchant accounts, 91% of watched accounts are real mules, 0.2% of legitimate payments are touched. It adds no payment-level catches on this data (every fraud the model misses goes to a real shop); its value is freezing and tracing accounts. | **Mule network**, `qtrust/mules.py` |
| Analyst assistant | For a case: the 50 most similar past payments and how many were fraud, what to check, and a draft reason without amounts or ids. It never decides; Claude may reword the note (`QTRUST_AGENT_ENGINE=claude`), falling back to the rule note. | **Analyst review queue**, `qtrust/assistant.py` |
| Shared warning list | Banks share keyed account tokens (HMAC with a consortium key), never names, amounts or account numbers. With payers and accounts spread over 3 synthetic banks, 67% of mule payments cross banks. Alone, banks hold 75% of mule payments; sharing per-token counts (payers, first-time payments, score total) holds 89% with 0.2% of legitimate payments touched. Sharing verdicts reaches the same 89% but touches 1.7%. A hit means hold and warn, never an automatic block. | **Shared warning list**, `qtrust/consortium.py` |
| Merchant self-check | The shop scans or photographs the sticker on its counter and gets plain answers: readable, genuine, yours, pays you, shows your name, registration active, up to date. The verdict is ok, renew, or replace now, plus what to do. It can print a fresh signed sticker. It reuses the existing QR checks unchanged. | **Merchant: check my QR sticker**, `qtrust/merchant_check.py` |

Business case, the open questions and the go/no-go gates for a pilot: `docs/BUSINESS_PLAN.md`.

## 3. How a payment is decided

```
payment ──► QR integrity (qtrust/qr)  ──┐
   │                                    ├─► combined recommendation ──► APPROVE / VERIFY / REVIEW / BLOCK
   └─► 24 pre-transaction features ──► XGBoost risk score ──► two thresholds ──┘
        (qtrust/features.py)              (qtrust/xgb.py)     (qtrust/policy.py)
```

- **Risk score** (0 to 1) from the trained model, with two thresholds chosen on the **validation** window only:
  - score below **0.0206** → APPROVE
  - score from **0.0206** to **0.4674** → REVIEW
  - score **0.4674 and above** → BLOCK
- **Features** use only information known *before* the payment and earlier payments in the history: amount
  against the shop's usual amount and the payer's balance, the payer's recent payment counts, device age, new
  receiver, hour of the day, and the QR signals. The label and any future information are never inputs.
- **QR integrity** can only make a decision stricter. A forged or expired QR is never lowered to APPROVE.
- **Explanation**: the three strongest signals that pushed the risk up, each with a plain sentence.

## 4. Results (synthetic test window, days 81 to 89)

Data: 547,425 payments over 90 days, 43,791 frauds (8.0%). Split: train days 0-62, validation days 63-80, test days 81-89.

| Measure (test window, scores as the model gives them) | Value |
|---|---|
| Average precision (AP), all scores | 0.976 |
| ROC-AUC, all scores | 0.989 |
| BLOCK threshold (0.4674): precision at 8% fraud | **0.963** |
| BLOCK threshold: share of all frauds caught in BLOCK | **0.959** |
| BLOCK threshold: precision at a realistic 0.5% fraud rate | **0.607** |

**Decision counts, test window (C1):**

| Decision | Payments | Share | Fraud | Legitimate | Precision |
|---|---:|---:|---:|---:|---:|
| APPROVE | 47,798 | 87.7% | 125 | 47,673 | 0.3% |
| REVIEW | 2,491 | 4.6% | 50 | 2,441 | 2.0% |
| BLOCK | 4,242 | 7.8% | 4,085 | 157 | 96.3% |
| **Flagged (REVIEW + BLOCK)** | **6,733** | **12.3%** | **4,135** | **2,598** | **61.4%** |

Fraud detected: 4,135 of 4,260 (97.1%) fraud cases were flagged. 125 frauds (2.9%) were approved and missed.

### What these numbers mean (read before presenting)

- **The model learns the generator's rules.** QR-Sim DZ was built by a script with known fraud patterns, so these
  scores show the model can find those patterns. They say nothing yet about real fraud.
- **REVIEW is mostly false alarms.** 98% of the REVIEW band is legitimate. The band is useful only as a
  queue for a human. This was not tuned away on the test window, and the report says so.
- **At realistic fraud rates precision falls.** At 0.5% fraud, precision at the BLOCK threshold drops from 96%
  to 61%: about 4 of every 10 BLOCKs would be false alarms. That is the number a bank would feel.
- **The hard case is not solved.** The "burst of small payments from a new device" is blocked when the receiver
  is an unregistered shop (scenario A), but a burst to a registered shop with 30 days of history is still
  approved (scenario B). The demo shows this on purpose.
- **The analyst queue numbers are simulated.** The dashboard's dispositions assume an analyst who is right 90% of
  the time, computed from the known labels. They are labelled SIMULATED. They are not real analyst work.

Full tables: `reports/qrsim/evaluation.json`, `tradeoff_thresholds.csv`, `pr_curve_test.png`,
`confusion_matrix_test.png`. Reproduce them with `training/evaluate_qrsim.py` (section 7).

## 5. Run the prototype

Windows, from the project folder:

```powershell
run_streamlit.bat     # web app for the bank, the customer and the analyst (opens in the browser)
run_api.bat           # Flask API on 127.0.0.1:5000 (for integration tests)
```

The first start creates `.venv` and installs `requirements.txt`. Pages:

| Audience | Page |
|---|---|
| Overview | **Dashboard**: counts kept apart, model quality, session decisions |
| Bank | **Assess a payment** (form, explanation, send to analyst, accept), **Hard case demo**, **Analyst review queue**, **Decision log** |
| QR payments | **Customer: pay with a QR code**, **Analyst: QR case details**, **QR Security Lab** (attack simulations) |
| Model | **Model and evaluation**, **System architecture** |
| Info | **About and settings** |

The sidebar has a **presentation mode** (larger numbers, fewer technical panels) and an explanation language
(English, French, Arabic). The language changes text only, never the decision.

### Decision agent engines

The analyst review queue's agent has three engines. All see only payment facts (no customer or merchant ids),
all pass the same guardrails, and any failure falls back to the built-in rules, which the case then says.

| Engine | How to turn it on |
|---|---|
| Built-in rules (default) | nothing to set; works offline |
| Claude | `QTRUST_AGENT_ENGINE=claude`, and `ant auth login` or `ANTHROPIC_API_KEY` |
| Grok (xAI) | `QTRUST_AGENT_ENGINE=grok` and `XAI_API_KEY`; optional `QTRUST_GROK_MODEL` (default `grok-4.7`) |

Keys are read from the environment only. Never put a key in a file of this project or in git. With Grok, the
payment facts are sent to xAI.

### Security center

The **Security center** page (Bank admin) is one checklist of what protects TQ2 and what still uses demo
settings. It changes nothing; it only reads settings and files.

- **Tamper-evident decision log.** Every line carries `chain_prev` and `chain`, an HMAC-SHA256 of the line and
  the previous chain value. Changing, deleting, inserting or reordering a line breaks the chain; "Check now"
  names the first broken line. Set `QTRUST_AUDIT_KEY` to a secret kept apart from the log (the demo key is
  public). Lines written before this version are accepted as "legacy".
- **Speed limit on QR checks.** At most 20 checks in 10 minutes per customer session (ASSUMPTION), against
  someone testing many codes or amounts.
- **Checks listed:** demo secrets still in use (`QTRUST_AUDIT_KEY`, `QTRUST_HISTORY_SALT`,
  `QTRUST_CONSORTIUM_KEY`), signing keys and data files excluded from git, sign-in, XSRF protection, hidden error
  details, and the Flask API, which has no login: keep it on 127.0.0.1 behind the bank's gateway.

### Customer privacy

Built with Algeria's personal-data law in mind (Law 18-07 of 2018, amended by Law 25-11 of July 2025). This is
not legal advice: a lawyer must review a real deployment.

- **Hashed identifiers.** The history keeps payer, receiver and device identifiers as salted SHA-256 hashes,
  never in clear text. The **Privacy and data** page warns while the public demo secret is in use: set
  `QTRUST_HISTORY_SALT` to a secret value before real use.
- **Least data in the analyst view.** The review queue shows the payer's balance as a range. The exact value
  needs a reason; the reveal (case, field, reason, never the value) goes to the decision log and is listed on
  the Privacy page.
- **Retention.** History is kept for `QTRUST_RETENTION_DAYS` days (ASSUMPTION: 180). An admin deletes older
  payments from the Privacy page. Scoring never deletes data.
- **Right to erasure.** An admin erases one customer's payments (as payer and as receiver) and devices. The log
  records the erasure and the number of rows, never the identifier.

### When no analyst is available

The **Analyst review queue** has an "An analyst is on duty" switch. When nobody is on duty (or a case has
waited more than 10 minutes), the decision agent acts so instant payments are not left waiting, but only within
limits that keep a person in charge:

- it releases a payment alone only up to 50,000 DZD;
- a BLOCK becomes a **hold** of at most 4 hours, never a final block; if no analyst decides in time, the payment
  is cancelled and the money stays with the payer;
- a REVIEW goes to the customer ("was this you?"), and a customer's "not me" always waits for an analyst;
- every action is marked for **re-check**: the next analyst agrees or records a different outcome, and the page
  counts how often analysts agreed.

The bank can turn the agent off with "Let the agent act when no analyst is available"; cases then wait.
The limits are illustrative assumptions (`qtrust/workflow.py`), to be set by the bank.

### Sign-in (off by default)

By default the web app opens straight away, with no sign-in and no accounts to create, and the sidebar
switches between the customer and bank admin views. To require sign-in, start the app with
`QTRUST_SIGNIN=on` (PowerShell: `$env:QTRUST_SIGNIN="on"`). There are then two kinds of account:

- **Customer**: created on the sign-in screen ("Create a customer account"). Sees only the customer pages
  (pay with a QR code, check a merchant sticker, about).
- **Bank admin**: created only from a terminal, never from the web page. Sees every page and can switch to the
  customer view.

Create the first bank admin from the project folder (the password is typed and never shown):

```powershell
.venv\Scripts\python.exe -m qtrust.accounts add-admin <username>
```

Accounts are stored in `data/accounts.sqlite` (ignored by git; set `QTRUST_ACCOUNTS_PATH` to move it). Only a
salted PBKDF2 hash of each password is kept, and five wrong passwords in a row lock the account for five minutes.
Refreshing the browser tab signs you out. This sign-in protects the web app only: the Flask API (`app.py`) is
unchanged and open. For a real bank, replace it with the bank's identity provider (Streamlit `st.login`, OIDC).

## 6. Tests

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Currently **682 passed, 1 skipped** (the skip is the Arabic translation file, which is excluded from the
no-Arabic rule on purpose). The tests cover:

- **Parity:** replaying the first 1,500 time-ordered payments reproduces the 24 training features and the
  xgboost scores (`tests/test_features_parity.py`, fixture `tests/fixtures/qrsim_parity.csv`).
- **Engine rules:** input validation, decisions, no history written on assessment, history written on acceptance.
- **Evaluation report:** thresholds match the model metadata, C1 counts add up, disposition figures labelled SIMULATED.
- **QR layer:** signatures, replay, merchant registry, attack scenarios, the QR layer's rules when the risk model is fixed.
- **Workflow:** dispositions, audit entries without amounts, decision log.
- **API and Streamlit:** contract of each endpoint and every page renders with no exception.

## 7. Reproduce the model and the numbers

```powershell
.venv\Scripts\python.exe training\generate_qrsim_dz.py --out <folder>\qrsim_dz_raw.parquet
.venv\Scripts\python.exe training\evaluate_qrsim.py --raw <folder>\qrsim_dz_raw.parquet
.venv\Scripts\python.exe training\make_parity_fixture.py --raw <folder>\qrsim_dz_raw.parquet
```

The generator is seeded (2026), so the same data appears every time. `evaluate_qrsim.py` checks that the
thresholds it recomputes match `model/qrsim_xgb_meta.json` and that the serving scorer agrees with xgboost.

## 8. Folder structure

```
streamlit_app.py      web app entry point (navigation)
app.py                Flask API (127.0.0.1 only)
run_streamlit.bat     Windows: create .venv, install, start the web app
run_api.bat           Windows: start the Flask API
requirements.txt      runtime packages; requirements-training.txt for training only
app_pages/            one file per screen
ui/                   shared UI code
  common.py           theme, language, cached engine, formatting
  components.py       reusable decision card        theme.py   colours and design tokens
qtrust/               the package
  engine.py           validation, scoring, decisions          features.py   24 features
  history.py          payment history (SQLite, hashed IDs)    policy.py     thresholds and reasons
  xgb.py              pure-Python XGBoost walker              workflow.py   analyst queue and log
  agent.py            decision agent (rules or Claude)        simulation.py model simulation
  costs.py            cost of a decision policy in DZD
  scam.py             scam warning in the payer's language (rules; optional Claude wording)
  stress.py           unseen fraud patterns run through the engine
  mules.py            mule-network watch list (receivers across many payers)
  assistant.py        analyst assistant: similar cases, checks, draft reason
  reference.py        scored synthetic payments shared by the two above
  consortium.py       shared warning list between banks (tokens, alone vs shared study)
  merchant_check.py   merchant sticker self-check
  model_source.py     local model or Hugging Face copy        demo.py       hard-case scenarios
  i18n.py             EN / FR / AR text
  qr/                 signed QR payloads, registry, pipeline, decision combination
model/                qrsim_xgb.json (model), qrsim_xgb_meta.json (features, thresholds, metrics)
reports/qrsim/        evaluation.json and charts (generated)
training/             data generator, features, training, evaluation, metrics script, parity fixture
tools/                QR evaluation script
tests/                pytest suite and fixtures
docs/                 data card and supporting documents
i18n/                 en.json, fr.json, ar.json
registry/             fictional merchant registry (demo)
data/                 local history and decision log (not in git)
```

## 9. Limits

- Synthetic data only. Real fraud, real customers and real merchants are not represented.
- The generator's rules are the model's rules. Good scores on this data do not prove real-world performance.
- No real-time integration with a bank core system; no money movement; no real key management (demo keys only).
- The engine uses the payer's balance and the calendar hour, which the project rules file flags as needing an
  owner decision (see section 10).
- See `docs/LIMITATIONS.md` for the full list.

## 10. Decisions that need an owner

- **BLOCK:** the project rules file (`CLAUDE.md`) says BLOCK stays disabled. The C1 brief asks for BLOCK. This
  prototype treats BLOCK as a recommendation to hold the payment until an analyst decides. It never moves money.
- **Balance and calendar features:** the rules file forbids sender-balance and calendar features. QR-Sim DZ uses
  the payer's balance before the payment and the hour and weekday. These features are kept and documented here.
- **REVIEW band:** 98% false alarms on test data. Decide whether the REVIEW queue is worth its analyst time.

## Data and license note

All merchants (Café Démo Oran, and others in `registry/`) and all people are fictional. Keys in `local_keys/`
are demonstration keys generated on this machine. Do not use them for anything real.
