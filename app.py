import os
import sqlite3
from functools import wraps
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")
DB_PATH = os.environ.get("DATABASE_PATH", "sportx.db")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user'
        );
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL, sport TEXT NOT NULL, venue TEXT NOT NULL,
            event_date TEXT NOT NULL, event_time TEXT NOT NULL,
            price REAL NOT NULL, seats INTEGER NOT NULL,
            description TEXT DEFAULT '', image TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS bookings(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, event_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL, total REAL NOT NULL,
            booking_date TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(event_id) REFERENCES events(id)
        );
        CREATE TABLE IF NOT EXISTS notifications(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER, message TEXT NOT NULL,
            created_at TEXT NOT NULL, is_read INTEGER DEFAULT 0
        );
        """)
        admin = con.execute("SELECT id FROM users WHERE email=?", ("admin@sportx.com",)).fetchone()
        if not admin:
            con.execute("INSERT INTO users(name,email,password,role) VALUES(?,?,?,?)",
                        ("SportX Admin", "admin@sportx.com",
                         generate_password_hash("Admin@123"), "admin"))
        count = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        if count == 0:
            demo = [
                ("Champions League Final", "Football", "City Sports Arena", "2027-02-14", "18:30", 499, 800,
                 "A thrilling night of top-level football. Book your seat and be part of the action.", ""),
                ("National Badminton Open", "Badminton", "Indoor Stadium", "2027-02-20", "10:00", 199, 300,
                 "Watch talented players compete for the national title.", ""),
                ("Basketball Showdown", "Basketball", "Victory Courts", "2027-03-02", "17:00", 299, 500,
                 "Fast breaks, big shots and an electric match-day atmosphere.", ""),
            ]
            con.executemany("""INSERT INTO events(title,sport,venue,event_date,event_time,price,seats,description,image)
                               VALUES(?,?,?,?,?,?,?,?,?)""", demo)

init_db()


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Administrator access required.", "warning")
            return redirect(url_for("index"))
        return fn(*args, **kwargs)
    return wrapper

@app.route("/")
def index():
    with db() as con:
        events = con.execute("SELECT * FROM events ORDER BY event_date").fetchall()
    return render_template("index.html", events=events)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name, email, password = (request.form.get(k, "").strip() for k in ("name", "email", "password"))
        if not name or not email or len(password) < 6:
            flash("Enter all details. Password must contain at least 6 characters.", "warning")
        else:
            try:
                with db() as con:
                    con.execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",
                                (name, email.lower(), generate_password_hash(password)))
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("An account with that email already exists.", "warning")
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email, password = request.form.get("email", "").lower().strip(), request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password"], password):
            session.update(user_id=user["id"], name=user["name"], role=user["role"])
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("admin") if user["role"] == "admin" else url_for("index"))
        flash("Invalid email or password.", "warning")
    return render_template("auth.html", mode="login")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))

@app.route("/book/<int:event_id>", methods=["POST"])
@login_required
def book(event_id):
    try:
        quantity = max(1, min(10, int(request.form.get("quantity", 1))))
    except ValueError:
        quantity = 1
    with db() as con:
        event = con.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if not event:
            flash("Event not found.", "warning")
        elif event["seats"] < quantity:
            flash("Not enough seats are available.", "warning")
        else:
            total = event["price"] * quantity
            con.execute("UPDATE events SET seats=seats-? WHERE id=?", (quantity, event_id))
            con.execute("INSERT INTO bookings(user_id,event_id,quantity,total,booking_date) VALUES(?,?,?,?,?)",
                        (session["user_id"], event_id, quantity, total, datetime.now().isoformat(timespec="seconds")))
            con.execute("INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)",
                        (session["user_id"], f"Your booking for {event['title']} is confirmed. Total: ₹{total:.2f}.",
                         datetime.now().isoformat(timespec="seconds")))
            flash("Booking confirmed! View it in My Bookings.", "success")
    return redirect(url_for("index"))

@app.route("/my-bookings")
@login_required
def my_bookings():
    with db() as con:
        bookings = con.execute("""SELECT b.*, e.title, e.sport, e.venue, e.event_date, e.event_time
                                  FROM bookings b JOIN events e ON e.id=b.event_id
                                  WHERE b.user_id=? ORDER BY b.id DESC""", (session["user_id"],)).fetchall()
    return render_template("bookings.html", bookings=bookings)

@app.route("/notifications")
@login_required
def notifications():
    with db() as con:
        notes = con.execute("SELECT * FROM notifications WHERE user_id=? OR user_id IS NULL ORDER BY id DESC",
                            (session["user_id"],)).fetchall()
        con.execute("UPDATE notifications SET is_read=1 WHERE user_id=?", (session["user_id"],))
    return render_template("notifications.html", notes=notes)

@app.route("/admin")
@login_required
@admin_required
def admin():
    with db() as con:
        events = con.execute("SELECT * FROM events ORDER BY event_date").fetchall()
        bookings = con.execute("""SELECT b.*,u.name,u.email,e.title FROM bookings b
                                  JOIN users u ON u.id=b.user_id JOIN events e ON e.id=b.event_id
                                  ORDER BY b.id DESC""").fetchall()
        stats = {
            "events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "bookings": con.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
            "users": con.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0],
            "revenue": con.execute("SELECT COALESCE(SUM(total),0) FROM bookings").fetchone()[0]
        }
    return render_template("admin.html", events=events, bookings=bookings, stats=stats)

@app.route("/admin/events", methods=["POST"])
@login_required
@admin_required
def create_event():
    data = [request.form.get(k, "").strip() for k in
            ("title","sport","venue","event_date","event_time","price","seats","description")]
    try:
        if not all(data[:5]) or float(data[5]) < 0 or int(data[6]) < 0:
            raise ValueError()
        with db() as con:
            con.execute("""INSERT INTO events(title,sport,venue,event_date,event_time,price,seats,description)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (data[0],data[1],data[2],data[3],data[4],float(data[5]),int(data[6]),data[7]))
            con.execute("INSERT INTO notifications(user_id,message,created_at) VALUES(NULL,?,?)",
                        (f"New event added: {data[0]}", datetime.now().isoformat(timespec="seconds")))
        flash("Event created successfully.", "success")
    except (ValueError, TypeError):
        flash("Please enter valid event details.", "warning")
    return redirect(url_for("admin"))

@app.route("/admin/events/<int:event_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_event(event_id):
    with db() as con:
        exists = con.execute("SELECT id FROM bookings WHERE event_id=?", (event_id,)).fetchone()
        if exists:
            flash("Cannot delete an event that already has bookings.", "warning")
        else:
            con.execute("DELETE FROM events WHERE id=?", (event_id,))
            flash("Event deleted.", "success")
    return redirect(url_for("admin"))

@app.route("/health")
def health():
    return jsonify(status="ok", service="SportX Flask API")

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")
