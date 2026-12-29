import os, re, io, csv, json, sqlite3, hashlib, secrets
from pathlib import Path
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, g, session, request, redirect, url_for, render_template, flash, send_file, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv
from flask_wtf.csrf import CSRFProtect
from config import Config

load_dotenv()
app = Flask(__name__)
app.config.from_object(Config)
CSRFProtect(app)
Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)
CATEGORIES = ["Food","Transportation","Education","Shopping","Entertainment","Mobile Recharge","Hostel/Rent","Electricity","Medical","Other"]
INCOME_SOURCES = ["Pocket Money","Scholarship","Part-time Job","Freelancing","Family Support","Other Income"]
ALLOWED = {"jpg","jpeg","png","pdf"}

def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(error):
    con = g.pop("db", None)
    if con is not None: con.close()

def init_db():
    con = sqlite3.connect(app.config["DATABASE"])
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS expense_categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
    CREATE TABLE IF NOT EXISTS income(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, source TEXT NOT NULL, amount REAL NOT NULL CHECK(amount>0), date TEXT NOT NULL, description TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, category TEXT NOT NULL, amount REAL NOT NULL CHECK(amount>0), date TEXT NOT NULL, description TEXT DEFAULT '', receipt_id INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS budgets(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, month TEXT NOT NULL, category TEXT NOT NULL, amount REAL NOT NULL CHECK(amount>0), UNIQUE(user_id,month,category));
    CREATE TABLE IF NOT EXISTS savings_goals(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL, target_amount REAL NOT NULL, saved_amount REAL NOT NULL DEFAULT 0, target_date TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS receipts(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, filename TEXT NOT NULL, original_name TEXT NOT NULL, extracted_json TEXT NOT NULL, file_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS ai_chat_history(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, question TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS reset_tokens(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, token_hash TEXT NOT NULL, expires_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_expenses_user_date ON expenses(user_id,date);
    CREATE INDEX IF NOT EXISTS idx_income_user_date ON income(user_id,date);
    """)
    con.executemany("INSERT OR IGNORE INTO expense_categories(name) VALUES(?)", [(c,) for c in CATEGORIES])
    con.commit(); con.close()

@app.before_request
def load_user():
    g.user = None
    if session.get("user_id"):
        g.user = db().execute("SELECT id,name,email FROM users WHERE id=?", (session["user_id"],)).fetchone()

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not g.user:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped

def owned(table, record_id):
    row = db().execute(f"SELECT * FROM {table} WHERE id=? AND user_id=?", (record_id, g.user["id"])).fetchone()
    if row is None: abort(404)
    return row

def current_month(): return date.today().strftime("%Y-%m")

def dashboard_stats():
    uid, month = g.user["id"], current_month()
    def total(sql, args): return float(db().execute(sql, args).fetchone()[0] or 0)
    income_month = total("SELECT SUM(amount) FROM income WHERE user_id=? AND substr(date,1,7)=?", (uid,month))
    expense_month = total("SELECT SUM(amount) FROM expenses WHERE user_id=? AND substr(date,1,7)=?", (uid,month))
    income_all = total("SELECT SUM(amount) FROM income WHERE user_id=?", (uid,))
    expense_all = total("SELECT SUM(amount) FROM expenses WHERE user_id=?", (uid,))
    budget = total("SELECT SUM(amount) FROM budgets WHERE user_id=? AND month=? AND category='Overall'", (uid,month))
    savings = total("SELECT SUM(saved_amount) FROM savings_goals WHERE user_id=?", (uid,))
    return {"balance":income_all-expense_all,"income_month":income_month,"expense_month":expense_month,
            "income_all":income_all,"expense_all":expense_all,"budget":budget,
            "remaining":budget-expense_month,"savings":savings}

@app.route("/")
def index(): return redirect(url_for("dashboard") if g.user else url_for("login"))

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower(); password=request.form.get("password","")
        if not name or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$",email) or len(password)<8:
            flash("Enter a valid name/email and a password of at least 8 characters.","danger")
        else:
            try:
                cur=db().execute("INSERT INTO users(name,email,password_hash) VALUES(?,?,?)",(name,email,generate_password_hash(password)))
                db().commit(); session.clear(); session["user_id"]=cur.lastrowid
                flash("Account created. Welcome to StudentWise!","success"); return redirect(url_for("dashboard"))
            except sqlite3.IntegrityError: flash("That email is already registered.","danger")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        user=db().execute("SELECT * FROM users WHERE email=?",(request.form.get("email","").strip().lower(),)).fetchone()
        if user and check_password_hash(user["password_hash"],request.form.get("password","")):
            session.clear(); session["user_id"]=user["id"]; flash("Welcome back!","success"); return redirect(url_for("dashboard"))
        flash("Invalid email or password.","danger")
    return render_template("auth.html", mode="login")

@app.route("/logout", methods=["POST"])
@login_required
def logout(): session.clear(); flash("You are logged out.","info"); return redirect(url_for("login"))

@app.route("/forgot-password", methods=["GET","POST"])
def forgot_password():
    if request.method=="POST":
        user=db().execute("SELECT id FROM users WHERE email=?",(request.form.get("email","").strip().lower(),)).fetchone()
        if user:
            token=secrets.token_urlsafe(24)
            db().execute("INSERT OR REPLACE INTO reset_tokens VALUES(?,?,?)",(user["id"],hashlib.sha256(token.encode()).hexdigest(),(datetime.utcnow()+timedelta(minutes=30)).isoformat()))
            db().commit()
            flash("Local development reset link: "+url_for("reset_password",token=token,_external=True),"info")
        else: flash("If that account exists, reset instructions are ready.","info")
    return render_template("simple_form.html", title="Forgot password", fields=[("email","Email","email")], action=url_for("forgot_password"), note="Local mode displays the reset link here. Add an email provider before public deployment.")

@app.route("/reset-password/<token>", methods=["GET","POST"])
def reset_password(token):
    digest=hashlib.sha256(token.encode()).hexdigest()
    row=db().execute("SELECT * FROM reset_tokens WHERE token_hash=? AND expires_at>?",(digest,datetime.utcnow().isoformat())).fetchone()
    if not row: flash("Reset link is invalid or expired.","danger"); return redirect(url_for("forgot_password"))
    if request.method=="POST":
        password=request.form.get("password","")
        if len(password)<8: flash("Password must contain at least 8 characters.","danger")
        else:
            db().execute("UPDATE users SET password_hash=? WHERE id=?",(generate_password_hash(password),row["user_id"]))
            db().execute("DELETE FROM reset_tokens WHERE user_id=?",(row["user_id"],)); db().commit()
            flash("Password updated. Please log in.","success"); return redirect(url_for("login"))
    return render_template("simple_form.html",title="Set a new password",fields=[("password","New password","password")],action=url_for("reset_password",token=token))

@app.route("/dashboard")
@login_required
def dashboard():
    uid=g.user["id"]; stats=dashboard_stats()
    recent=db().execute("SELECT * FROM expenses WHERE user_id=? ORDER BY date DESC,id DESC LIMIT 8",(uid,)).fetchall()
    cats=db().execute("SELECT category,SUM(amount) amount FROM expenses WHERE user_id=? AND substr(date,1,7)=? GROUP BY category ORDER BY amount DESC",(uid,current_month())).fetchall()
    months=db().execute("SELECT substr(date,1,7) period,SUM(amount) amount FROM expenses WHERE user_id=? GROUP BY period ORDER BY period DESC LIMIT 6",(uid,)).fetchall()
    return render_template("dashboard.html",stats=stats,recent=recent,cats=cats,months=list(reversed(months)))

@app.route("/income",methods=["GET","POST"])
@login_required
def income_page():
    if request.method=="POST":
        try:
            amount=float(request.form["amount"]); source=request.form["source"]; dt=request.form.get("date") or date.today().isoformat()
            if amount<=0 or source not in INCOME_SOURCES: raise ValueError()
            db().execute("INSERT INTO income(user_id,source,amount,date,description) VALUES(?,?,?,?,?)",(g.user["id"],source,amount,dt,request.form.get("description","").strip()));db().commit();flash("Income added.","success")
        except (ValueError,KeyError): flash("Enter valid income details.","danger")
        return redirect(url_for("income_page"))
    rows=db().execute("SELECT * FROM income WHERE user_id=? ORDER BY date DESC,id DESC",(g.user["id"],)).fetchall()
    return render_template("income.html",rows=rows,sources=INCOME_SOURCES)

@app.route("/income/<int:item_id>/delete",methods=["POST"])
@login_required
def delete_income(item_id):
    owned("income",item_id);db().execute("DELETE FROM income WHERE id=? AND user_id=?",(item_id,g.user["id"]));db().commit();flash("Income deleted.","success");return redirect(url_for("income_page"))

@app.route("/expenses",methods=["GET","POST"])
@login_required
def expenses_page():
    if request.method=="POST":
        try:
            amount=float(request.form["amount"]); category=request.form["category"]; dt=request.form.get("date") or date.today().isoformat()
            if amount<=0 or category not in CATEGORIES: raise ValueError()
            db().execute("INSERT INTO expenses(user_id,category,amount,date,description) VALUES(?,?,?,?,?)",(g.user["id"],category,amount,dt,request.form.get("description","").strip()));db().commit();flash("Expense saved.","success")
        except (ValueError,KeyError):flash("Enter a valid amount and category.","danger")
        return redirect(url_for("expenses_page"))
    sql="SELECT * FROM expenses WHERE user_id=?"; args=[g.user["id"]]
    cat=request.args.get("category",""); start=request.args.get("start",""); end=request.args.get("end",""); q=request.args.get("q","").strip()
    if cat in CATEGORIES:sql+=" AND category=?";args.append(cat)
    if start:sql+=" AND date>=?";args.append(start)
    if end:sql+=" AND date<=?";args.append(end)
    if q:sql+=" AND description LIKE ?";args.append("%"+q+"%")
    rows=db().execute(sql+" ORDER BY date DESC,id DESC",args).fetchall()
    return render_template("expenses.html",rows=rows,categories=CATEGORIES,filters=request.args)

@app.route("/expenses/<int:item_id>/edit",methods=["GET","POST"])
@login_required
def edit_expense(item_id):
    row=owned("expenses",item_id)
    if request.method=="POST":
        try:
            amount=float(request.form["amount"]);category=request.form["category"]
            if amount<=0 or category not in CATEGORIES:raise ValueError()
            db().execute("UPDATE expenses SET category=?,amount=?,date=?,description=? WHERE id=? AND user_id=?",(category,amount,request.form["date"],request.form.get("description",""),item_id,g.user["id"]));db().commit();flash("Expense updated.","success");return redirect(url_for("expenses_page"))
        except (ValueError,KeyError):flash("Please enter valid details.","danger")
    return render_template("edit_expense.html",row=row,categories=CATEGORIES)

@app.route("/expenses/<int:item_id>/delete",methods=["POST"])
@login_required
def delete_expense(item_id):
    row=owned("expenses",item_id)
    if row["receipt_id"]:
        rec=db().execute("SELECT filename FROM receipts WHERE id=? AND user_id=?",(row["receipt_id"],g.user["id"])).fetchone()
        if rec:
            try:os.remove(os.path.join(app.config["UPLOAD_FOLDER"],rec["filename"]))
            except OSError:pass
            db().execute("DELETE FROM receipts WHERE id=? AND user_id=?",(row["receipt_id"],g.user["id"]))
    db().execute("DELETE FROM expenses WHERE id=? AND user_id=?",(item_id,g.user["id"]));db().commit();flash("Expense deleted.","success");return redirect(url_for("expenses_page"))

@app.route("/budgets",methods=["GET","POST"])
@login_required
def budgets():
    uid=g.user["id"]
    if request.method=="POST":
        try:
            month=request.form["month"];category=request.form["category"];amount=float(request.form["amount"])
            if amount<=0 or (category!="Overall" and category not in CATEGORIES):raise ValueError()
            db().execute("INSERT INTO budgets(user_id,month,category,amount) VALUES(?,?,?,?) ON CONFLICT(user_id,month,category) DO UPDATE SET amount=excluded.amount",(uid,month,category,amount));db().commit();flash("Budget saved.","success")
        except (ValueError,KeyError):flash("Enter a valid budget.","danger")
        return redirect(url_for("budgets"))
    rows=db().execute("SELECT * FROM budgets WHERE user_id=? ORDER BY month DESC,category",(uid,)).fetchall()
    spend=db().execute("SELECT category,SUM(amount) amount FROM expenses WHERE user_id=? AND substr(date,1,7)=? GROUP BY category",(uid,current_month())).fetchall()
    return render_template("budgets.html",rows=rows,categories=CATEGORIES,spend={r["category"]:r["amount"] for r in spend},month=current_month())

@app.route("/budgets/<int:item_id>/delete",methods=["POST"])
@login_required
def delete_budget(item_id):
    owned("budgets",item_id);db().execute("DELETE FROM budgets WHERE id=? AND user_id=?",(item_id,g.user["id"]));db().commit();flash("Budget deleted.","success");return redirect(url_for("budgets"))

@app.route("/savings",methods=["GET","POST"])
@login_required
def savings():
    uid=g.user["id"]
    if request.method=="POST":
        try:
            if request.form.get("action")=="add":
                gid=int(request.form["goal_id"]);amount=float(request.form["amount"]);owned("savings_goals",gid)
                if amount<=0:raise ValueError()
                db().execute("UPDATE savings_goals SET saved_amount=saved_amount+? WHERE id=? AND user_id=?",(amount,gid,uid))
            else:
                name=request.form["name"].strip();target=float(request.form["target_amount"])
                if not name or target<=0:raise ValueError()
                db().execute("INSERT INTO savings_goals(user_id,name,target_amount,target_date) VALUES(?,?,?,?)",(uid,name,target,request.form.get("target_date","")))
            db().commit();flash("Savings goal updated.","success")
        except (ValueError,KeyError):flash("Enter valid goal details.","danger")
        return redirect(url_for("savings"))
    rows=db().execute("SELECT * FROM savings_goals WHERE user_id=? ORDER BY id DESC",(uid,)).fetchall()
    return render_template("savings.html",rows=rows)

@app.route("/savings/<int:item_id>/delete",methods=["POST"])
@login_required
def delete_goal(item_id):
    owned("savings_goals",item_id);db().execute("DELETE FROM savings_goals WHERE id=? AND user_id=?",(item_id,g.user["id"]));db().commit();flash("Goal deleted.","success");return redirect(url_for("savings"))

def extract_receipt_text(path,ext):
    if ext=="pdf":
        import fitz
        doc=fitz.open(path); text="\n".join(p.get_text() for p in doc)
        if len(text.strip())<25:
            import pytesseract
            from PIL import Image
            pages=[]
            for page in doc:
                pix=page.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
                pages.append(pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png")))))
            text="\n".join(pages)
        return text
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(path))

def heuristic_receipt(text):
    lines=[x.strip() for x in text.splitlines() if x.strip()]
    data={"shop_name":lines[0][:100] if lines else "","date":date.today().isoformat(),"items":[],"subtotal":0.0,"tax":0.0,"total":0.0}
    for line in lines:
        d=re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b",line)
        if d:
            try:data["date"]=date(int(d.group(1)),int(d.group(2)),int(d.group(3))).isoformat()
            except ValueError:pass
        m=re.search(r"(?i)\b(sub\s*total|subtotal|gst|tax|grand\s*total|total|amount\s*paid|net\s*amount)\b.*?([0-9]+(?:\.[0-9]{1,2})?)\s*$",line)
        if m:
            label=m.group(1).lower();value=float(m.group(2))
            if "gst" in label or "tax" in label:data["tax"]=value
            elif "sub" in label:data["subtotal"]=value
            else:data["total"]=value
        else:
            m=re.match(r"(.{2,45}?)\s+(\d+(?:\.\d+)?)?\s*[xX]?\s*₹?\s*(\d{1,6}(?:\.\d{1,2})?)$",line)
            if m and not re.search(r"(?i)total|tax|gst",line):
                data["items"].append({"name":m.group(1).strip(),"quantity":float(m.group(2) or 1),"price":float(m.group(3))})
    if not data["subtotal"] and data["items"]:data["subtotal"]=round(sum(x["quantity"]*x["price"] for x in data["items"]),2)
    if not data["total"]:data["total"]=round(data["subtotal"]+data["tax"],2)
    return data

def gemini_receipt(text):
    key=os.getenv("GEMINI_API_KEY")
    if not key:return None
    try:
        import google.generativeai as genai
        genai.configure(api_key=key)
        model=genai.GenerativeModel(os.getenv("GEMINI_MODEL","gemini-1.5-flash"))
        prompt='Extract bill/receipt/payment screenshot information. Return ONLY JSON: {"shop_name":"","date":"YYYY-MM-DD","items":[{"name":"","quantity":1,"price":0}],"subtotal":0,"tax":0,"total":0}. Do not invent missing values. If unclear use empty/zero. Text:\\n'+text[:14000]
        raw=model.generate_content(prompt).text.strip()
        raw=re.sub(r"^```(?:json)?|```$","",raw,flags=re.I|re.M).strip()
        data=json.loads(raw)
        if isinstance(data,dict) and isinstance(data.get("items",[]),list):return data
    except Exception:pass
    return None

@app.route("/scanner",methods=["GET","POST"])
@login_required
def scanner():
    if request.method=="POST":
        f=request.files.get("receipt")
        if not f or not f.filename:flash("Choose a bill, receipt or payment screenshot.","danger");return redirect(url_for("scanner"))
        original=secure_filename(f.filename);ext=original.rsplit(".",1)[-1].lower() if "." in original else ""
        if ext not in ALLOWED:flash("Supported formats: JPG, JPEG, PNG, PDF.","danger");return redirect(url_for("scanner"))
        raw=f.read()
        if not raw or len(raw)>app.config["MAX_CONTENT_LENGTH"]:flash("File is empty or larger than 10 MB.","danger");return redirect(url_for("scanner"))
        digest=hashlib.sha256(raw).hexdigest()
        dup=db().execute("SELECT id FROM receipts WHERE user_id=? AND file_hash=?",(g.user["id"],digest)).fetchone()
        if dup:flash("This exact file was already uploaded.","warning");return redirect(url_for("scanner"))
        filename=secrets.token_hex(16)+"."+ext;path=os.path.join(app.config["UPLOAD_FOLDER"],filename)
        with open(path,"wb") as out:out.write(raw)
        try:
            # Images are OCR-processed in the browser with Tesseract.js, so Android
            # does not need a separately installed Tesseract executable.
            text=request.form.get("ocr_text", "").strip() if ext in {"jpg", "jpeg", "png"} else ""
            if not text:
                try:
                    text=extract_receipt_text(path,ext)
                except (ImportError, OSError) as ocr_error:
                    if ext == "pdf":
                        raise ValueError("This PDF has no selectable text. For scanned PDFs, please upload a clear JPG/PNG screenshot instead.") from ocr_error
                    raise ValueError("Could not read this image. Please try a clear JPG/PNG screenshot.") from ocr_error
            if not text.strip():raise ValueError("No readable text detected. Try a sharper screenshot or enter the transaction manually.")
            data=gemini_receipt(text) or heuristic_receipt(text)
            cur=db().execute("INSERT INTO receipts(user_id,filename,original_name,extracted_json,file_hash) VALUES(?,?,?,?,?)",(g.user["id"],filename,original,json.dumps(data),digest));db().commit()
            return render_template("receipt_review.html",rid=cur.lastrowid,data=data)
        except Exception as e:
            try:os.remove(path)
            except OSError:pass
            flash("Could not process this file: "+str(e),"danger");return redirect(url_for("scanner"))
    return render_template("scanner.html")

@app.route("/receipt/<int:rid>/file")
@login_required
def receipt_file(rid):
    r=owned("receipts",rid)
    return send_file(os.path.join(app.config["UPLOAD_FOLDER"],r["filename"]),as_attachment=False,download_name=r["original_name"])

@app.route("/scanner/confirm/<int:rid>",methods=["POST"])
@login_required
def confirm_receipt(rid):
    owned("receipts",rid)
    try:
        amount=float(request.form["total"]);category=request.form["category"];dt=request.form["date"]
        if amount<=0 or category not in CATEGORIES:raise ValueError()
        desc=("Bill/payment: "+request.form.get("shop_name","").strip())[:250]
        db().execute("INSERT INTO expenses(user_id,category,amount,date,description,receipt_id) VALUES(?,?,?,?,?,?)",(g.user["id"],category,amount,dt,desc,rid));db().commit()
        flash("Verified upload saved as an expense.","success");return redirect(url_for("expenses_page"))
    except (ValueError,KeyError):flash("Check amount, date and category, then confirm again.","danger");return redirect(url_for("scanner"))

@app.route("/reports")
@login_required
def reports():
    uid=g.user["id"]
    exp=db().execute("SELECT substr(date,1,7) period,SUM(amount) amount FROM expenses WHERE user_id=? GROUP BY period ORDER BY period DESC LIMIT 12",(uid,)).fetchall()
    inc=db().execute("SELECT substr(date,1,7) period,SUM(amount) amount FROM income WHERE user_id=? GROUP BY period ORDER BY period DESC LIMIT 12",(uid,)).fetchall()
    cats=db().execute("SELECT category,SUM(amount) amount FROM expenses WHERE user_id=? GROUP BY category ORDER BY amount DESC",(uid,)).fetchall()
    return render_template("reports.html",exp=list(reversed(exp)),inc=list(reversed(inc)),cats=cats)

@app.route("/reports/export.csv")
@login_required
def export_csv():
    s=io.StringIO();w=csv.writer(s);w.writerow(["Type","Date","Category/Source","Amount INR","Description"])
    for r in db().execute("SELECT date,category,amount,description FROM expenses WHERE user_id=?",(g.user["id"],)):w.writerow(["Expense",r["date"],r["category"],r["amount"],r["description"]])
    for r in db().execute("SELECT date,source,amount,description FROM income WHERE user_id=?",(g.user["id"],)):w.writerow(["Income",r["date"],r["source"],r["amount"],r["description"]])
    return send_file(io.BytesIO(s.getvalue().encode("utf-8-sig")),mimetype="text/csv",as_attachment=True,download_name="studentwise-report.csv")

@app.route("/reports/export.pdf")
@login_required
def export_pdf():
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    buf=io.BytesIO();c=canvas.Canvas(buf,pagesize=A4);y=800
    c.setFont("Helvetica-Bold",16);c.drawString(40,y,"StudentWise Financial Report");y-=30
    c.setFont("Helvetica",10);c.drawString(40,y,"Account: "+g.user["email"]);y-=25
    for r in db().execute("SELECT date,category,amount,description FROM expenses WHERE user_id=? ORDER BY date DESC LIMIT 50",(g.user["id"],)):
        c.drawString(40,y,f'{r["date"]} | {r["category"]} | INR {r["amount"]:.2f} | {r["description"][:40]}');y-=15
        if y<45:c.showPage();y=800
    c.save();buf.seek(0)
    return send_file(buf,mimetype="application/pdf",as_attachment=True,download_name="studentwise-report.pdf")

def local_answer(q):
    s=dashboard_stats();uid=g.user["id"]
    cats=db().execute("SELECT category,SUM(amount) amount FROM expenses WHERE user_id=? AND substr(date,1,7)=? GROUP BY category ORDER BY amount DESC",(uid,current_month())).fetchall()
    if "most" in q.lower() or "category" in q.lower():
        return f'Your top category this month is {cats[0]["category"]} at ₹{cats[0]["amount"]:.2f}.' if cats else "No expenses recorded this month yet."
    if "daily" in q.lower():
        tomorrow=date.today()+timedelta(days=1); next_month=(date.today().replace(day=28)+timedelta(days=4)).replace(day=1)
        days=max(1,(next_month-date.today()).days)
        return f'Based on your remaining overall budget, a daily guide is ₹{max(0,s["remaining"])/days:.2f} for {days} days.'
    return f'This month: income ₹{s["income_month"]:.2f}, expenses ₹{s["expense_month"]:.2f}. Overall recorded balance: ₹{s["balance"]:.2f}. Remaining overall budget: ₹{s["remaining"]:.2f}.'

@app.route("/assistant",methods=["GET","POST"])
@login_required
def assistant():
    answer=None
    if request.method=="POST":
        q=request.form.get("question","").strip()
        if q:
            answer=local_answer(q)
            if os.getenv("GEMINI_API_KEY"):
                try:
                    import google.generativeai as genai
                    genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
                    context={"summary":dashboard_stats(),"question":q}
                    answer=genai.GenerativeModel(os.getenv("GEMINI_MODEL","gemini-1.5-flash")).generate_content("Answer as a student finance helper. Use only this user's data. INR. "+json.dumps(context)).text
                except Exception:pass
            db().execute("INSERT INTO ai_chat_history(user_id,question,answer) VALUES(?,?,?)",(g.user["id"],q,answer));db().commit()
    history=db().execute("SELECT question,answer FROM ai_chat_history WHERE user_id=? ORDER BY id DESC LIMIT 8",(g.user["id"],)).fetchall()
    return render_template("assistant.html",answer=answer,history=history)

@app.route("/profile",methods=["GET","POST"])
@login_required
def profile():
    if request.method=="POST":
        name=request.form.get("name","").strip();old=request.form.get("old_password","");new=request.form.get("new_password","")
        user=db().execute("SELECT * FROM users WHERE id=?",(g.user["id"],)).fetchone()
        if not name:flash("Name is required.","danger")
        elif new and (len(new)<8 or not check_password_hash(user["password_hash"],old)):flash("Current password incorrect or new password too short.","danger")
        else:
            if new:db().execute("UPDATE users SET name=?,password_hash=? WHERE id=?",(name,generate_password_hash(new),g.user["id"]))
            else:db().execute("UPDATE users SET name=? WHERE id=?",(name,g.user["id"]))
            db().commit();flash("Profile updated.","success");return redirect(url_for("profile"))
    return render_template("profile.html")

@app.errorhandler(413)
def too_large(e):return "Upload exceeds 10 MB. Please choose a smaller file.",413
@app.errorhandler(404)
def not_found(e):return render_template("404.html"),404

with app.app_context():init_db()
if __name__=="__main__":app.run(debug=os.getenv("FLASK_DEBUG","0")=="1")
