# TQ2: notes for Claude Code

Hackathon prototype (Algeria, FinTech): pre-transaction fraud-risk scoring for QR payments.
The owner writes in Arabic; answer in Arabic. Code, docs and user-facing files stay English
(Arabic only in `i18n/ar.json`; `tests/test_encoding.py` enforces this).

## Run

```powershell
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8501
.venv\Scripts\python app.py                      # Flask API on 127.0.0.1:5000
```

## Test (both engines, every change)

```powershell
.venv\Scripts\python -m pytest -q
$env:QTRUST_ENGINE="legacy"; .venv\Scripts\python -m pytest -q; Remove-Item Env:QTRUST_ENGINE
```

State at release 1.4.0: 539 passed, 6 skipped in each mode. Do not finish a task with a failing test.

## Architecture (short)

- `qtrust_engine.py` picks the engine: `v3` (default, XGBoost from Kaggle) or `legacy` (Student DZ tree).
- v3: `qtrust_features.py` (22 features) → `qtrust_xgb.py` (pure-Python tree walker, float32) →
  `qtrust_service_v3.py` (validate, assess, APPROVE / VERIFY / REVIEW) + `receiver_history.py` (SQLite, hashed IDs).
- `qtrust_i18n.py` + `i18n/{en,fr,ar}.json`: explanation wording. Language never changes a decision.
- QR layer: `qr_payload.py`, `qr_crypto.py` (Ed25519), `qr_integrity.py` (9 checks), `qr_decision.py`
  (APPROVE < VERIFY < REVIEW < HOLD), `qr_pipeline.py`, `merchant_registry.py`, `qr_api.py`.
- UI: `streamlit_app.py`, `app_pages/`, `ui/` (common, components, theme), workflow in `qtrust/workflow.py`.
- Details: `docs/ENGINE_V3.md`, `docs/RELEASE_NOTES_1.4.0.md`, `docs/ARCHITECTURE.md`.

## Hard rules

1. Never present the data as real Algerian data. It is "PaySim synthetic data localized to the Algerian context (DZD)".
2. Never invent results. Every number must come from a run (Kaggle meta in `model/qtrust_xgb_v3_meta.json`, or a test).
3. Model files `model/qtrust_xgb_v3.json`, `model/golden_cases_v3.json` are Kaggle outputs: never edit them.
   Parity with the golden cases must stay exact (`tests/test_xgb_v3.py`).
4. Thresholds come from validation only; the test window was used once. Never retune on test.
5. Only pre-transaction inputs. No sender balance features (PaySim drain artifact), no calendar features,
   no `newbalance*`, no `isFlaggedFraud`.
6. VERIFY / REVIEW / HOLD are recommendations, never fraud findings. BLOCK stays disabled.
7. API binds to 127.0.0.1 only, debug off. Never commit or ship `local_keys/` or `data/*.sqlite`.
8. No real bank or brand logos (BaridiMob, Algérie Poste, banks) in mock-ups.
9. Keep a working copy before large changes; ship a new zip only after both test runs pass.

## Next tasks (agreed with the owner, in order)

1. **QR security**: signed static merchant QR (`QTRUST1-S`, amount typed by the payer), replay protection
   (single-use `ref` store), sticker-swap scenario in the QR Security Lab. Focus problem: QR code replacement
   and "displayed beneficiary is someone else".
2. **UX**: customer view (confirmation screen showing the verified merchant name before paying) and analyst view;
   full interface in EN / FR / AR with RTL for Arabic.
3. **Browser pages**: `static/index.html` and `standalone_demo.html` still embed the legacy model; port v3 to JS or call the API.
4. **Creative ideas for the Algerian market** and a **6-minute demo story**. The "Sanad" (trusted contact) idea is
   proposed but not yet accepted by the owner: ask before building it.

## Known limits to keep visible

- PaySim has no PAYMENT fraud: the model never flags a merchant QR payment; the signed QR layer covers QR replacement.
- In PaySim, receivers with many past payments look safer (opposite of real mule accounts).
