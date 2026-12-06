import os
import math
from datetime import datetime, date, timedelta
from functools import wraps

import mysql.connector
from mysql.connector import pooling
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-development-secret")

# Set these environment variables in your hosting dashboard.
dbconfig = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "database": os.environ.get("DB_NAME", "parkingdb"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "ssl_disabled": False,
    "ssl_ca": "/etc/ssl/certs/ca-certificates.crt",
    "ssl_verify_cert": True,
    "ssl_verify_identity": True,
    "use_pure": True,
}
pool = None
def get_pool():
    global pool
    if pool is None:
        pool = pooling.MySQLConnectionPool(
            pool_name="parking_pool", pool_size=5, **dbconfig
        )
    return pool

def query(sql, params=(), fetch=None, commit=False):
    conn = get_pool().get_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute(sql, params)
        result = cur.fetchall() if fetch == "all" else cur.fetchone() if fetch == "one" else None
        if commit:
            conn.commit()
        return result
    finally:
        cur.close()
        conn.close()

def init_db():
    # Create the database separately in your MySQL provider if it does not exist.
    statements = [
        """CREATE TABLE IF NOT EXISTS customers (
            customer_id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(80) NOT NULL, phone VARCHAR(20),
            vehicle_no VARCHAR(25) NOT NULL UNIQUE,
            vehicle_type ENUM('BIKE','CAR') NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS parking_slots (
            slot_id INT PRIMARY KEY,
            vehicle_type ENUM('BIKE','CAR','BOTH') DEFAULT 'BOTH',
            status ENUM('AVAILABLE','OCCUPIED') DEFAULT 'AVAILABLE'
        )""",
        """CREATE TABLE IF NOT EXISTS bookings (
            booking_id INT AUTO_INCREMENT PRIMARY KEY,
            customer_id INT NOT NULL,
            slot_id INT NOT NULL,
            entry_time DATETIME NOT NULL,
            exit_time DATETIME NULL,
            charges DECIMAL(10,2) DEFAULT 0,
            status ENUM('ACTIVE','COMPLETED','CANCELLED') DEFAULT 'ACTIVE',
            vehicle_type ENUM('BIKE','CAR') NOT NULL,
            INDEX(customer_id), INDEX(status), INDEX(entry_time)
        )""",
        """CREATE TABLE IF NOT EXISTS memberships (
            membership_id INT AUTO_INCREMENT PRIMARY KEY,
            customer_id INT NOT NULL,
            plan ENUM('WEEKLY','MONTHLY') NOT NULL,
            start_date DATE NOT NULL, end_date DATE NOT NULL,
            amount DECIMAL(10,2) NOT NULL,
            vehicle_type ENUM('BIKE','CAR') NOT NULL,
            INDEX(customer_id), INDEX(end_date)
        )""",
        """CREATE TABLE IF NOT EXISTS payments (
            payment_id INT AUTO_INCREMENT PRIMARY KEY,
            customer_id INT NOT NULL,
            booking_id INT NULL,
            amount DECIMAL(10,2) NOT NULL,
            payment_type ENUM('PARKING','MEMBERSHIP') NOT NULL,
            payment_method ENUM('CASH','UPI','CARD') NOT NULL,
            payment_time DATETIME DEFAULT CURRENT_TIMESTAMP,
            INDEX(payment_time), INDEX(customer_id)
        )"""
    ]
    conn = get_pool().get_connection()
    cur = conn.cursor()
    try:
        for sql in statements:
            cur.execute(sql)
        for slot in range(1, 21):
            cur.execute("INSERT IGNORE INTO parking_slots(slot_id) VALUES (%s)", (slot,))
        conn.commit()
    finally:
        cur.close()
        conn.close()

@app.before_request
def ensure_db():
    # Lazy initialization: the first request creates tables and 20 slots.
    if not app.config.get("DB_READY"):
        init_db()
        app.config["DB_READY"] = True

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            flash("Please log in as an administrator first.", "warning")
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)
    return wrapper

def get_customer(vehicle_no):
    return query("SELECT * FROM customers WHERE vehicle_no=%s", (vehicle_no.upper().strip(),), "one")

def active_membership(customer_id):
    return query(
        """SELECT * FROM memberships
           WHERE customer_id=%s AND start_date<=CURDATE() AND end_date>=CURDATE()
           ORDER BY end_date DESC LIMIT 1""", (customer_id,), "one"
    )

@app.route("/")
def index():
    slots = query("SELECT status, COUNT(*) AS n FROM parking_slots GROUP BY status", fetch="all")
    counts = {r["status"]: r["n"] for r in slots}
    return render_template("index.html", available=counts.get("AVAILABLE", 0),
                           occupied=counts.get("OCCUPIED", 0))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        vehicle_no = request.form.get("vehicle_no", "").strip().upper()
        vehicle_type = request.form.get("vehicle_type", "")
        if not name or not vehicle_no or vehicle_type not in ("BIKE", "CAR"):
            flash("Please enter a name, vehicle number and valid vehicle type.", "danger")
        else:
            try:
                query("""INSERT INTO customers(name,phone,vehicle_no,vehicle_type)
                         VALUES(%s,%s,%s,%s)""",
                      (name, phone, vehicle_no, vehicle_type), commit=True)
                flash("Customer registered successfully.", "success")
                return redirect(url_for("book"))
            except mysql.connector.IntegrityError:
                flash("That vehicle number is already registered.", "danger")
    return render_template("register.html")

@app.route("/book", methods=["GET", "POST"])
def book():
    if request.method == "POST":
        vehicle_no = request.form.get("vehicle_no", "").strip().upper()
        customer = get_customer(vehicle_no)
        if not customer:
            flash("Vehicle not registered. Register the customer first.", "danger")
            return redirect(url_for("register"))
        existing = query("SELECT booking_id FROM bookings WHERE customer_id=%s AND status='ACTIVE'",
                         (customer["customer_id"],), "one")
        if existing:
            flash("This customer already has an active booking.", "warning")
            return redirect(url_for("book"))
        slot_raw = request.form.get("slot_id", "")
        try:
            slot_id = int(slot_raw)
        except ValueError:
            flash("Select a valid parking slot.", "danger")
            return redirect(url_for("book"))
        slot = query("SELECT * FROM parking_slots WHERE slot_id=%s", (slot_id,), "one")
        if not slot or slot["status"] != "AVAILABLE" or slot["vehicle_type"] not in ("BOTH", customer["vehicle_type"]):
            flash("That slot is unavailable or unsuitable for this vehicle.", "danger")
            return redirect(url_for("book"))
        conn = get_pool().get_connection()
        cur = conn.cursor()
        try:
            # Conditional update prevents two users taking the same slot.
            cur.execute("UPDATE parking_slots SET status='OCCUPIED' WHERE slot_id=%s AND status='AVAILABLE'", (slot_id,))
            if cur.rowcount != 1:
                conn.rollback()
                flash("Someone just booked that slot. Please choose another.", "warning")
                return redirect(url_for("book"))
            cur.execute("""INSERT INTO bookings(customer_id,slot_id,entry_time,vehicle_type)
                           VALUES(%s,%s,%s,%s)""",
                        (customer["customer_id"], slot_id, datetime.now(), customer["vehicle_type"]))
            booking_id = cur.lastrowid
            conn.commit()
            flash(f"Parking booked! Your booking ID is #{booking_id}.", "success")
            return redirect(url_for("receipt", booking_id=booking_id))
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()
    slots = query("SELECT * FROM parking_slots ORDER BY slot_id", fetch="all")
    return render_template("book.html", slots=slots)

@app.route("/exit", methods=["GET", "POST"])
def exit_parking():
    if request.method == "POST":
        vehicle_no = request.form.get("vehicle_no", "").strip().upper()
        customer = get_customer(vehicle_no)
        if not customer:
            flash("Customer or vehicle not found.", "danger")
            return redirect(url_for("exit_parking"))
        booking = query("""SELECT * FROM bookings WHERE customer_id=%s AND status='ACTIVE'
                           ORDER BY booking_id DESC LIMIT 1""",
                        (customer["customer_id"],), "one")
        if not booking:
            flash("No active parking booking was found.", "warning")
            return redirect(url_for("exit_parking"))
        exit_time = datetime.now()
        entry = booking["entry_time"]
        hours = max(1, math.ceil((exit_time - entry).total_seconds() / 3600))
        if active_membership(customer["customer_id"]):
            charges = 0
        else:
            first, extra = (15, 10) if booking["vehicle_type"] == "BIKE" else (30, 20)
            charges = first + (hours - 1) * extra
        method = request.form.get("payment_method", "CASH")
        if charges > 0 and method not in ("CASH", "UPI", "CARD"):
            flash("Choose a valid payment method.", "danger")
            return redirect(url_for("exit_parking"))
        conn = get_pool().get_connection()
        cur = conn.cursor()
        try:
            cur.execute("""UPDATE bookings SET exit_time=%s,charges=%s,status='COMPLETED'
                           WHERE booking_id=%s AND status='ACTIVE'""",
                        (exit_time, charges, booking["booking_id"]))
            if cur.rowcount != 1:
                conn.rollback()
                flash("Booking has already been closed.", "warning")
                return redirect(url_for("exit_parking"))
            cur.execute("UPDATE parking_slots SET status='AVAILABLE' WHERE slot_id=%s", (booking["slot_id"],))
            if charges > 0:
                cur.execute("""INSERT INTO payments(customer_id,booking_id,amount,payment_type,payment_method)
                               VALUES(%s,%s,%s,'PARKING',%s)""",
                            (customer["customer_id"], booking["booking_id"], charges, method))
            conn.commit()
            return redirect(url_for("receipt", booking_id=booking["booking_id"]))
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()
    return render_template("exit.html")

@app.route("/receipt/<int:booking_id>")
def receipt(booking_id):
    booking = query("""SELECT b.*, c.name,c.phone,c.vehicle_no,
                       (SELECT payment_method FROM payments p WHERE p.booking_id=b.booking_id
                        ORDER BY payment_id DESC LIMIT 1) AS payment_method
                       FROM bookings b JOIN customers c ON b.customer_id=c.customer_id
                       WHERE b.booking_id=%s""", (booking_id,), "one")
    if not booking:
        abort(404)
    member = active_membership(booking["customer_id"]) if booking["status"] == "ACTIVE" else None
    return render_template("receipt.html", booking=booking, member=bool(member))

@app.route("/membership", methods=["GET", "POST"])
def membership():
    if request.method == "POST":
        vehicle_no = request.form.get("vehicle_no", "").strip().upper()
        customer = get_customer(vehicle_no)
        if not customer:
            flash("Register this vehicle first.", "danger")
            return redirect(url_for("register"))
        plan = request.form.get("plan")
        method = request.form.get("payment_method")
        if plan not in ("WEEKLY", "MONTHLY") or method not in ("CASH", "UPI", "CARD"):
            flash("Select a valid plan and payment method.", "danger")
            return redirect(url_for("membership"))
        bike = customer["vehicle_type"] == "BIKE"
        amount = (300 if bike else 700) if plan == "WEEKLY" else (900 if bike else 2000)
        days = 7 if plan == "WEEKLY" else 30
        today = date.today()
        latest = query("SELECT MAX(end_date) AS last_end FROM memberships WHERE customer_id=%s",
                       (customer["customer_id"],), "one")
        last_end = latest["last_end"]
        start = last_end + timedelta(days=1) if last_end and last_end >= today else today
        end = start + timedelta(days=days - 1)
        conn = get_pool().get_connection()
        cur = conn.cursor()
        try:
            cur.execute("""INSERT INTO memberships(customer_id,plan,start_date,end_date,amount,vehicle_type)
                           VALUES(%s,%s,%s,%s,%s,%s)""",
                        (customer["customer_id"], plan, start, end, amount, customer["vehicle_type"]))
            membership_id = cur.lastrowid
            cur.execute("""INSERT INTO payments(customer_id,amount,payment_type,payment_method)
                           VALUES(%s,%s,'MEMBERSHIP',%s)""",
                        (customer["customer_id"], amount, method))
            conn.commit()
            flash(f"Membership #{membership_id} paid. Valid from {start} to {end}.", "success")
            return redirect(url_for("payments", vehicle_no=vehicle_no))
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()
    return render_template("membership.html")

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        expected_user = os.environ.get("ADMIN_USERNAME", "admin")
        expected_password = os.environ.get("ADMIN_PASSWORD", "change-me-now")
        if username == expected_user and password == expected_password:
            session["admin"] = True
            flash("Welcome to the admin dashboard.", "success")
            return redirect(url_for("admin"))
        flash("Incorrect admin username or password.", "danger")
    return render_template("admin_login.html")

@app.route("/admin/logout")
def admin_logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))

@app.route("/admin")
@admin_required
def admin():
    stats = query("""SELECT
        (SELECT COUNT(*) FROM parking_slots WHERE status='AVAILABLE') AS available,
        (SELECT COUNT(*) FROM parking_slots WHERE status='OCCUPIED') AS occupied,
        (SELECT COUNT(*) FROM bookings WHERE status='ACTIVE') AS active,
        (SELECT COALESCE(SUM(amount),0) FROM payments WHERE DATE(payment_time)=CURDATE()) AS today_revenue""", fetch="one")
    recent = query("""SELECT b.booking_id,c.name,c.vehicle_no,b.vehicle_type,b.slot_id,
                      b.entry_time,b.status,b.charges
                      FROM bookings b JOIN customers c ON c.customer_id=b.customer_id
                      ORDER BY b.booking_id DESC LIMIT 8""", fetch="all")
    return render_template("admin.html", stats=stats, recent=recent)

@app.route("/admin/search", methods=["GET", "POST"])
@admin_required
def search_booking():
    booking = None
    if request.method == "POST":
        try:
            bid = int(request.form.get("booking_id", ""))
            booking = query("""SELECT b.*,c.name,c.phone,c.vehicle_no
                               FROM bookings b JOIN customers c ON c.customer_id=b.customer_id
                               WHERE b.booking_id=%s""", (bid,), "one")
            if not booking:
                flash("No booking found with that ID.", "warning")
        except ValueError:
            flash("Enter a numeric booking ID.", "danger")
    return render_template("search.html", booking=booking)

@app.route("/admin/payments", methods=["GET", "POST"])
@admin_required
def payments():
    vehicle_no = request.values.get("vehicle_no", "").strip().upper()
    records = []
    customer = None
    if vehicle_no:
        customer = get_customer(vehicle_no)
        if customer:
            records = query("""SELECT * FROM payments WHERE customer_id=%s
                               ORDER BY payment_time DESC""", (customer["customer_id"],), "all")
        else:
            flash("Customer not found.", "warning")
    return render_template("payments.html", records=records, customer=customer, vehicle_no=vehicle_no)

@app.route("/admin/revenue")
@admin_required
def revenue():
    selected = request.args.get("date", date.today().isoformat())
    try:
        selected_date = datetime.strptime(selected, "%Y-%m-%d").date()
    except ValueError:
        selected_date = date.today()
    totals = query("""SELECT payment_type,COALESCE(SUM(amount),0) AS total,COUNT(*) AS transactions
                      FROM payments WHERE DATE(payment_time)=%s GROUP BY payment_type""",
                   (selected_date,), "all")
    return render_template("revenue.html", selected_date=selected_date, totals=totals)

@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404

if __name__ == "__main__":
    # Local development only. Use the hosting provider's start command in production.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
