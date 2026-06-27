from flask import Flask, render_template, request, redirect, url_for, flash, session
from pathlib import Path
from datetime import datetime, date
import sqlite3

from config import WEB_HOST, WEB_PORT
from hardware.gpio_driver import open_locker, setup_gpio
from hardware.nextion_driver import NextionDriver

app = Flask(__name__)
app.secret_key = "weinxpress-v1-1-4-raspberry"
DB = Path(__file__).parent / "data" / "weinxpress.db"
nextion = None


def conn():
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    c = conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT UNIQUE NOT NULL,
      password TEXT NOT NULL,
      role TEXT NOT NULL,
      active INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS modules(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      module_index INTEGER UNIQUE NOT NULL,
      name TEXT NOT NULL,
      used_slots INTEGER NOT NULL DEFAULT 0,
      hardware_type TEXT NOT NULL DEFAULT 'rs485_prepared',
      enabled INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS lockers(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      module_id INTEGER NOT NULL,
      slot_number INTEGER NOT NULL,
      locker_number INTEGER UNIQUE NOT NULL,
      enabled INTEGER NOT NULL DEFAULT 0,
      product_name TEXT DEFAULT '',
      price_cents INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'UNUSED',
      requires_age_check INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS sales(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      locker_number INTEGER NOT NULL,
      product_name TEXT,
      price_cents INTEGER NOT NULL,
      created_at TEXT NOT NULL,
      note TEXT DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS notification_settings(
      id INTEGER PRIMARY KEY CHECK(id = 1),
      smtp_host TEXT DEFAULT '',
      smtp_port TEXT DEFAULT '587',
      smtp_security TEXT DEFAULT 'TLS',
      smtp_sender_name TEXT DEFAULT 'WeinXpress',
      smtp_sender_email TEXT DEFAULT '',
      smtp_username TEXT DEFAULT '',
      smtp_password TEXT DEFAULT '',
      sale_enabled INTEGER DEFAULT 0,
      sale_recipient TEXT DEFAULT '',
      error_enabled INTEGER DEFAULT 0,
      error_recipient TEXT DEFAULT '',
      refill_enabled INTEGER DEFAULT 0,
      refill_recipient TEXT DEFAULT ''
    );
    """)

    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        c.execute("INSERT INTO users(username,password,role,active) VALUES('admin','admin123','admin',1)")
        c.execute("INSERT INTO users(username,password,role,active) VALUES('benutzer','test123','user',1)")

    if c.execute("SELECT COUNT(*) FROM modules").fetchone()[0] == 0:
        c.execute("INSERT INTO modules(module_index,name,used_slots,hardware_type,enabled) VALUES(1,'Modul 1 - Raspberry Test',2,'gpio_test',1)")
        c.execute("INSERT INTO modules(module_index,name,used_slots,hardware_type,enabled) VALUES(2,'Modul 2 - vorbereitet',0,'rs485_prepared',1)")

    if c.execute("SELECT COUNT(*) FROM lockers").fetchone()[0] == 0:
        mods = c.execute("SELECT * FROM modules ORDER BY module_index").fetchall()
        for m in mods:
            for slot in range(1, 17):
                no = (m["module_index"] - 1) * 16 + slot
                if m["module_index"] == 1 and slot == 1:
                    vals = (m["id"], slot, no, 1, "Riesling trocken", 1290, "AVAILABLE", 1)
                elif m["module_index"] == 1 and slot == 2:
                    vals = (m["id"], slot, no, 1, "Rotwein trocken", 1490, "AVAILABLE", 1)
                else:
                    vals = (m["id"], slot, no, 0, "", 0, "UNUSED", 0)
                c.execute("""INSERT INTO lockers(module_id,slot_number,locker_number,enabled,product_name,price_cents,status,requires_age_check)
                             VALUES(?,?,?,?,?,?,?,?)""", vals)

    if c.execute("SELECT COUNT(*) FROM notification_settings").fetchone()[0] == 0:
        c.execute("INSERT INTO notification_settings(id) VALUES(1)")

    c.commit()
    c.close()


def current_user():
    return session.get("user")


def is_admin():
    u = current_user()
    return bool(u and u.get("role") == "admin")


def require_login():
    if not current_user():
        return redirect(url_for("login"))
    return None


def require_admin():
    block = require_login()
    if block:
        return block
    if not is_admin():
        flash("Keine Berechtigung für diesen Bereich.", "danger")
        return redirect(url_for("dashboard"))
    return None


@app.context_processor
def inject_auth():
    return {"current_user": current_user(), "is_admin": is_admin()}


def all_lockers():
    c = conn()
    rows = c.execute("""SELECT l.*, m.module_index, m.name AS module_name, m.hardware_type
                        FROM lockers l JOIN modules m ON m.id=l.module_id
                        ORDER BY l.locker_number""").fetchall()
    c.close()
    return rows


def handle_locker_selection(locker_number: int, source: str = "nextion"):
    c = conn()
    l = c.execute("SELECT * FROM lockers WHERE locker_number=?", (locker_number,)).fetchone()

    if not l:
        msg = f"Fach {locker_number} nicht gefunden."
        c.close()
        send_nextion_status(msg)
        return False, msg

    if l["status"] in ["UNUSED", "EMPTY"]:
        msg = f"Fach {locker_number} ist leer."
        c.close()
        send_nextion_status(msg)
        return False, msg

    if l["status"] == "SOLD_LOCKED":
        msg = f"Fach {locker_number} ist gesperrt."
        c.close()
        send_nextion_status(msg)
        return False, msg

    if l["status"] == "DISABLED" or not l["enabled"]:
        msg = f"Fach {locker_number} ist deaktiviert."
        c.close()
        send_nextion_status(msg)
        return False, msg

    if l["status"] != "AVAILABLE":
        msg = f"Fach {locker_number} ist nicht verfügbar."
        c.close()
        send_nextion_status(msg)
        return False, msg

    # V1.1.4: Zahlung nur simuliert. Später SumUp/Mollie.
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO sales(locker_number,product_name,price_cents,created_at,note) VALUES(?,?,?,?,?)",
              (l["locker_number"], l["product_name"], l["price_cents"], now, f"Ausgelöst über {source}, Zahlung simuliert"))
    c.execute("UPDATE lockers SET enabled=0,status='SOLD_LOCKED' WHERE id=?", (l["id"],))
    c.commit()
    c.close()

    opened = open_locker(locker_number)
    if opened:
        msg = f"Fach {locker_number} öffnet."
    else:
        msg = f"Fach {locker_number}: Verkauf gespeichert, kein Relais konfiguriert."

    send_nextion_status(msg)
    return True, msg


def send_nextion_status(text):
    global nextion
    if nextion:
        nextion.send_text("status", text)


@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","").strip()
        c = conn()
        u = c.execute("SELECT * FROM users WHERE username=? AND password=? AND active=1", (username, password)).fetchone()
        c.close()
        if u:
            session["user"] = {"id": u["id"], "username": u["username"], "role": u["role"]}
            return redirect(url_for("dashboard"))
        flash("Login fehlgeschlagen.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Abgemeldet.", "success")
    return redirect(url_for("login"))


@app.route("/")
def dashboard():
    block = require_login()
    if block:
        return block
    ls = all_lockers()
    return render_template("dashboard.html",
        lockers=ls,
        available=sum(1 for l in ls if l["status"] == "AVAILABLE" and l["enabled"]),
        locked=sum(1 for l in ls if l["status"] == "SOLD_LOCKED"),
        unused=sum(1 for l in ls if l["status"] == "UNUSED")
    )


@app.route("/sale", methods=["GET","POST"])
def sale():
    block = require_login()
    if block:
        return block
    if request.method == "POST":
        no = request.form.get("locker_number", type=int)
        ok, msg = handle_locker_selection(no, source="web-test")
        flash(msg, "success" if ok else "danger")
        return redirect(url_for("sale"))
    return render_template("sale.html")


@app.route("/settings")
def settings():
    block = require_admin()
    if block:
        return block
    return render_template("settings.html")


@app.route("/modules", methods=["GET","POST"])
def modules():
    block = require_admin()
    if block:
        return block
    c = conn()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "update":
            mid = request.form.get("id", type=int)
            name = request.form.get("name","").strip()
            used = max(0, min(16, request.form.get("used_slots", type=int) or 0))
            hw = request.form.get("hardware_type", "rs485_prepared")
            en = 1 if request.form.get("enabled") == "on" else 0
            c.execute("UPDATE modules SET name=?,used_slots=?,hardware_type=?,enabled=? WHERE id=?", (name, used, hw, en, mid))
            rows = c.execute("SELECT * FROM lockers WHERE module_id=?", (mid,)).fetchall()
            for l in rows:
                if l["slot_number"] > used:
                    c.execute("UPDATE lockers SET enabled=0,status='UNUSED',product_name='',price_cents=0 WHERE id=?", (l["id"],))
                elif l["status"] == "UNUSED":
                    c.execute("UPDATE lockers SET status='EMPTY' WHERE id=?", (l["id"],))
            c.commit()
            flash("Modul gespeichert.", "success")
            c.close()
            return redirect(url_for("modules", module_id=mid))

        if action == "create":
            next_index = (c.execute("SELECT COALESCE(MAX(module_index),0)+1 FROM modules").fetchone()[0])
            name = request.form.get("new_name", f"Modul {next_index}").strip() or f"Modul {next_index}"
            used = max(0, min(16, request.form.get("new_used_slots", type=int) or 0))
            hw = request.form.get("new_hardware_type", "rs485_prepared")
            en = 1 if request.form.get("new_enabled") == "on" else 0
            cur = c.execute("INSERT INTO modules(module_index,name,used_slots,hardware_type,enabled) VALUES(?,?,?,?,?)", (next_index, name, used, hw, en))
            mid = cur.lastrowid
            module = c.execute("SELECT * FROM modules WHERE id=?", (mid,)).fetchone()
            for slot in range(1, 17):
                no = (module["module_index"] - 1) * 16 + slot
                status = "EMPTY" if slot <= module["used_slots"] else "UNUSED"
                c.execute("""INSERT INTO lockers(module_id,slot_number,locker_number,enabled,product_name,price_cents,status,requires_age_check)
                             VALUES(?,?,?,?,?,?,?,0)""", (module["id"], slot, no, 0, "", 0, status))
            c.commit()
            flash(f"Modul {next_index} wurde angelegt.", "success")
            c.close()
            return redirect(url_for("modules", module_id=mid))

    mods = c.execute("SELECT * FROM modules ORDER BY module_index").fetchall()
    selected_id = request.args.get("module_id", type=int)
    mod = c.execute("SELECT * FROM modules WHERE id=?", (selected_id,)).fetchone() if selected_id else (mods[0] if mods else None)
    c.close()
    return render_template("modules.html", modules=mods, module=mod)


@app.route("/lockers")
def locker_list():
    block = require_login()
    if block:
        return block
    return render_template("lockers.html", lockers=all_lockers())


@app.route("/lockers/<int:id>", methods=["GET","POST"])
def locker_edit(id):
    block = require_login()
    if block:
        return block
    c = conn()
    l = c.execute("SELECT * FROM lockers WHERE id=?", (id,)).fetchone()
    if request.method == "POST":
        enabled = 1 if request.form.get("enabled") == "on" else 0
        product = request.form.get("product_name","").strip()
        try:
            price = int(round(float(request.form.get("price_eur","0").replace(",","."))*100))
        except:
            price = 0
        status = request.form.get("status","EMPTY")
        age = 1 if request.form.get("requires_age_check") == "on" else 0
        c.execute("UPDATE lockers SET enabled=?,product_name=?,price_cents=?,status=?,requires_age_check=? WHERE id=?",
                  (enabled, product, price, status, age, id))
        c.commit()
        c.close()
        flash("Fach gespeichert.", "success")
        return redirect(url_for("locker_list"))
    c.close()
    return render_template("locker_edit.html", locker=l)


@app.route("/lockers/<int:id>/refill", methods=["POST"])
def refill(id):
    block = require_login()
    if block:
        return block
    c = conn()
    c.execute("UPDATE lockers SET enabled=1,status='AVAILABLE' WHERE id=?", (id,))
    c.commit()
    c.close()
    flash("Fach wurde befüllt und freigegeben.", "success")
    return redirect(url_for("locker_list"))


@app.route("/sales")
def sales():
    block = require_login()
    if block:
        return block
    c = conn()
    rows = c.execute("SELECT * FROM sales ORDER BY id DESC").fetchall()
    today = date.today().strftime("%Y-%m-%d")
    month = date.today().strftime("%Y-%m")
    day_total = c.execute("SELECT COALESCE(SUM(price_cents),0) FROM sales WHERE substr(created_at,1,10)=?", (today,)).fetchone()[0]
    month_total = c.execute("SELECT COALESCE(SUM(price_cents),0) FROM sales WHERE substr(created_at,1,7)=?", (month,)).fetchone()[0]
    daily_rows = c.execute("SELECT substr(created_at,9,2) AS day, SUM(price_cents) AS total FROM sales WHERE substr(created_at,1,7)=? GROUP BY day ORDER BY day", (month,)).fetchall()
    c.close()
    chart_values = [int(r["total"] or 0) for r in daily_rows] or [0, 1290, 2780, 1490, 4270, 2780, 5760]
    return render_template("sales.html", sales=rows, day_total=day_total, month_total=month_total, chart_values=chart_values)


@app.route("/users", methods=["GET","POST"])
def users():
    block = require_admin()
    if block:
        return block
    c = conn()
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","").strip()
        role = request.form.get("role","user")
        if username and password:
            try:
                c.execute("INSERT INTO users(username,password,role,active) VALUES(?,?,?,1)", (username,password,role))
                c.commit()
                flash("Benutzer angelegt.", "success")
            except Exception:
                flash("Benutzer konnte nicht angelegt werden.", "danger")
        c.close()
        return redirect(url_for("users"))
    rows = c.execute("SELECT * FROM users ORDER BY id").fetchall()
    c.close()
    return render_template("users.html", users=rows)


@app.route("/notifications", methods=["GET","POST"])
def notifications():
    block = require_admin()
    if block:
        return block
    c = conn()
    if request.method == "POST":
        c.execute("""
        UPDATE notification_settings SET
          smtp_host=?, smtp_port=?, smtp_security=?, smtp_sender_name=?, smtp_sender_email=?,
          smtp_username=?, smtp_password=?, sale_enabled=?, sale_recipient=?,
          error_enabled=?, error_recipient=?, refill_enabled=?, refill_recipient=?
        WHERE id=1
        """, (
            request.form.get("smtp_host",""), request.form.get("smtp_port","587"),
            request.form.get("smtp_security","TLS"), request.form.get("smtp_sender_name","WeinXpress"),
            request.form.get("smtp_sender_email",""), request.form.get("smtp_username",""),
            request.form.get("smtp_password",""),
            1 if request.form.get("sale_enabled") == "on" else 0, request.form.get("sale_recipient",""),
            1 if request.form.get("error_enabled") == "on" else 0, request.form.get("error_recipient",""),
            1 if request.form.get("refill_enabled") == "on" else 0, request.form.get("refill_recipient","")
        ))
        c.commit()
        flash("Benachrichtigungseinstellungen gespeichert.", "success")
        c.close()
        return redirect(url_for("notifications"))
    settings = c.execute("SELECT * FROM notification_settings WHERE id=1").fetchone()
    c.close()
    return render_template("notifications.html", settings=settings)


def start_nextion():
    global nextion
    nextion = NextionDriver(lambda locker_no: handle_locker_selection(locker_no, source="nextion"))
    nextion.start()


if __name__ == "__main__":
    init_db()
    setup_gpio()
    start_nextion()
    app.run(host=WEB_HOST, port=WEB_PORT, debug=False)
