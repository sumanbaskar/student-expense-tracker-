# StudentWise — Student Expense Tracker (Final project)

A Flask + SQLite web app for Indian college students. It provides per-account finances, income/expense management, bill and payment screenshot uploads, OCR/PDF extraction, optional Gemini structuring, review-before-save, budgets, savings goals, reports, and a finance assistant.

## Requirements
- Python 3.10+
- Internet connection in the browser for the built-in image OCR library (JPG/PNG). Digital PDFs are read locally; scanned PDFs should be uploaded as JPG/PNG screenshots on Android.
- Optional Gemini API key.

### Setup
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```
Copy `.env.example` to `.env`, set a strong `SECRET_KEY`, and optionally set `GEMINI_API_KEY`. Database and upload folders are created automatically.

## Run
```bash
python app.py
```
Open http://127.0.0.1:5000 and register a new account.

## Bill / payment screenshot flow
1. Open **Upload bills**.
2. Upload a JPG, JPEG, PNG or PDF (up to 10 MB).
3. JPG/PNG images are read in the browser using Tesseract.js; PyMuPDF reads digital PDF text. On Android, upload scanned PDFs as JPG/PNG screenshots.
4. If `GEMINI_API_KEY` is configured, Gemini can organize the OCR text into structured merchant/date/items/subtotal/tax/total JSON. Otherwise a basic text parser attempts extraction.
5. Review merchant, date, category and final amount. Correct mistakes.
6. Press **Confirm & save expense**. No unverified result is automatically added to expenses.
7. Exact duplicate files are detected per user using SHA-256.

Payment screenshots vary by bank/UPI app. The scanner extracts only what is legible; some payment images may need manual correction. The uploaded original stays linked to the expense record and is served only after ownership verification.

## Included features
- Registration, login/logout, password hashing, sessions, reset-token flow.
- User-scoped database queries and ownership checks.
- Dashboard totals and Chart.js charts.
- Income CRUD (add/delete), expense CRUD (add/edit/delete), category/date/search filters.
- Overall/category monthly budgets with progress and alerts.
- Savings goals and contributions.
- Receipt image/PDF scanner and manual confirmation.
- CSV and PDF report exports.
- Finance assistant grounded in the current user's records; optional Gemini response.
- Profile and password update; responsive layout and theme toggle.
- CSRF protection via Flask-WTF.

## Security / production checklist
This is a runnable local project, not a formally audited financial product. Before public hosting:
- Set a strong random `SECRET_KEY`, use HTTPS and `FLASK_HTTPS=1`.
- Configure real email delivery for password resets. Current reset link is displayed only for local development; disable that behavior before production.
- Add rate limiting, security headers, malware scanning, backups and database migrations.
- Restrict access to uploads at the web-server level and consider encrypted storage.
- Validate OCR output against original receipts; OCR and AI can misread values.
- Gemini API key stays on the server in `.env`; never put it in browser JavaScript.
