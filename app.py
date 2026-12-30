from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
from functools import wraps
import os

from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from apscheduler.schedulers.background import BackgroundScheduler

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-demo-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///automated_orders.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
TZ = ZoneInfo("Africa/Addis_Ababa")


def now_local():
    return datetime.now(TZ).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="customer", nullable=False)
    frequency = db.Column(db.String(20), default="daily")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(255), default="")
    price = db.Column(db.Float, nullable=False, default=0)
    stock = db.Column(db.Integer, nullable=False, default=0)
    active = db.Column(db.Boolean, default=True)


class Schedule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    frequency = db.Column(db.String(20), nullable=False)
    meal = db.Column(db.String(30), default="General")
    run_time = db.Column(db.String(5), nullable=False, default="07:00")
    weekday = db.Column(db.Integer, nullable=True)  # Monday=0
    month_day = db.Column(db.Integer, nullable=True)
    status = db.Column(db.String(20), default="pending")  # pending, active, rejected, paused
    next_run_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    customer = db.relationship("User", backref="schedules")
    product = db.relationship("Product")


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    schedule_id = db.Column(db.Integer, db.ForeignKey("schedule.id"), nullable=True)
    product_id = db.Column(db.Integer, db.ForeignKey("product.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    total = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(30), default="Confirmed")
    source = db.Column(db.String(30), default="Automatic")
    scheduled_for = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    customer = db.relationship("User")
    product = db.relationship("Product")


def next_occurrence(schedule, after):
    hh, mm = map(int, schedule.run_time.split(":"))
    candidate = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if schedule.frequency == "daily":
        if candidate <= after:
            candidate += timedelta(days=1)
        return candidate
    if schedule.frequency == "weekly":
        target = schedule.weekday if schedule.weekday is not None else after.weekday()
        days = (target - after.weekday()) % 7
        candidate = (after + timedelta(days=days)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if candidate <= after:
            candidate += timedelta(days=7)
        return candidate
    # Monthly: use selected day, clamped to the last day of each month.
    year, month = after.year, after.month
    day_num = schedule.month_day or after.day
    import calendar
    day_num = min(day_num, calendar.monthrange(year, month)[1])
    candidate = datetime(year, month, day_num, hh, mm)
    if candidate <= after:
        month += 1
        if month > 12:
            month, year = 1, year + 1
        day_num = min(schedule.month_day or after.day, calendar.monthrange(year, month)[1])
        candidate = datetime(year, month, day_num, hh, mm)
    return candidate


def make_order(schedule, source="Automatic", when=None):
    product = schedule.product
    if product.stock < schedule.quantity:
        order = Order(customer_id=schedule.customer_id, schedule_id=schedule.id,
                      product_id=product.id, quantity=schedule.quantity,
                      total=round(product.price * schedule.quantity, 2),
                      status="Out of stock", source=source, scheduled_for=when)
        db.session.add(order)
        return False
    product.stock -= schedule.quantity
    order = Order(customer_id=schedule.customer_id, schedule_id=schedule.id,
                  product_id=product.id, quantity=schedule.quantity,
                  total=round(product.price * schedule.quantity, 2),
                  status="Confirmed", source=source, scheduled_for=when)
    db.session.add(order)
    return True


def process_due_schedules():
    with app.app_context():
        current = now_local()
        due = Schedule.query.filter_by(status="active").filter(
            Schedule.next_run_at.is_not(None), Schedule.next_run_at <= current
        ).all()
        for schedule in due:
            run_at = schedule.next_run_at
            make_order(schedule, "Automatic", run_at)
            schedule.next_run_at = next_occurrence(schedule, run_at + timedelta(seconds=1))
        db.session.commit()


def login_required(role=None):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.", "warning")
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("You do not have permission to open that page.", "danger")
                return redirect(url_for("home"))
            return fn(*args, **kwargs)
        return wrapped
    return decorator


@app.context_processor
def inject_user():
    user = User.query.get(session.get("user_id")) if session.get("user_id") else None
    return {"current_user": user}


@app.route("/")
def home():
    products = Product.query.filter_by(active=True).all()
    return render_template("home.html", products=products)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        frequency = request.form.get("frequency", "daily")
        if not name or not email or len(password) < 6:
            flash("Enter your name, email, and a password with at least 6 characters.", "danger")
        elif User.query.filter_by(email=email).first():
            flash("This email is already registered.", "danger")
        else:
            user = User(name=name, email=email, password_hash=generate_password_hash(password),
                        role="customer", frequency=frequency)
            db.session.add(user)
            db.session.commit()
            flash("Account created. Please log in.", "success")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password_hash, password):
            session["user_id"] = user.id
            session["role"] = user.role
            return redirect(url_for("admin_dashboard" if user.role == "admin" else "customer_dashboard"))
        flash("Incorrect email or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have logged out.", "success")
    return redirect(url_for("home"))


@app.route("/customer")
@login_required("customer")
def customer_dashboard():
    user = User.query.get(session["user_id"])
    schedules = Schedule.query.filter_by(customer_id=user.id).order_by(Schedule.created_at.desc()).all()
    orders = Order.query.filter_by(customer_id=user.id).order_by(Order.created_at.desc()).limit(20).all()
    products = Product.query.filter_by(active=True).all()
    return render_template("customer.html", user=user, schedules=schedules, orders=orders, products=products)


@app.route("/schedule", methods=["POST"])
@login_required("customer")
def create_schedule():
    try:
        product_id = int(request.form["product_id"])
        quantity = int(request.form["quantity"])
        frequency = request.form["frequency"]
        meal = request.form.get("meal", "General")
        run_time = request.form["run_time"]
        weekday = int(request.form["weekday"]) if frequency == "weekly" else None
        month_day = int(request.form["month_day"]) if frequency == "monthly" else None
        product = Product.query.filter_by(id=product_id, active=True).first()
        if not product or quantity < 1 or frequency not in ("daily", "weekly", "monthly"):
            raise ValueError()
        schedule = Schedule(customer_id=session["user_id"], product_id=product.id, quantity=quantity,
                            frequency=frequency, meal=meal, run_time=run_time,
                            weekday=weekday, month_day=month_day, status="pending")
        db.session.add(schedule)
        db.session.commit()
        flash("Your first order request was sent to Admin for approval. Automation starts after approval.", "success")
    except (ValueError, KeyError):
        flash("Please check the schedule details and try again.", "danger")
    return redirect(url_for("customer_dashboard"))


@app.route("/admin")
@login_required("admin")
def admin_dashboard():
    pending = Schedule.query.filter_by(status="pending").order_by(Schedule.created_at.asc()).all()
    schedules = Schedule.query.order_by(Schedule.created_at.desc()).all()
    orders = Order.query.order_by(Order.created_at.desc()).limit(50).all()
    products = Product.query.order_by(Product.name).all()
    customers = User.query.filter_by(role="customer").order_by(User.name).all()
    return render_template("admin.html", pending=pending, schedules=schedules,
                           orders=orders, products=products, customers=customers)


@app.route("/admin/schedule/<int:schedule_id>/<action>", methods=["POST"])
@login_required("admin")
def review_schedule(schedule_id, action):
    schedule = Schedule.query.get_or_404(schedule_id)
    if schedule.status != "pending":
        flash("This request has already been reviewed.", "warning")
    elif action == "approve":
        # The initial order is created when Admin approves. Later orders are automatic.
        make_order(schedule, "Initial approved order", now_local())
        schedule.status = "active"
        schedule.next_run_at = next_occurrence(schedule, now_local())
        db.session.commit()
        flash("Approved. Initial order processed and recurring automation activated.", "success")
    elif action == "reject":
        schedule.status = "rejected"
        db.session.commit()
        flash("Request rejected.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/product", methods=["POST"])
@login_required("admin")
def add_product():
    try:
        name = request.form["name"].strip()
        price = float(request.form["price"])
        stock = int(request.form["stock"])
        if not name or price < 0 or stock < 0:
            raise ValueError()
        db.session.add(Product(name=name, description=request.form.get("description", ""),
                               price=price, stock=stock))
        db.session.commit()
        flash("Product added.", "success")
    except (ValueError, KeyError):
        flash("Enter valid product details.", "danger")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/product/<int:product_id>/update", methods=["POST"])
@login_required("admin")
def update_product(product_id):
    product = Product.query.get_or_404(product_id)
    try:
        product.price = float(request.form["price"])
        product.stock = int(request.form["stock"])
        product.active = request.form.get("active") == "on"
        if product.price < 0 or product.stock < 0:
            raise ValueError()
        db.session.commit()
        flash("Product updated.", "success")
    except (ValueError, KeyError):
        db.session.rollback()
        flash("Invalid price or stock.", "danger")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/schedule/<int:schedule_id>/pause", methods=["POST"])
@login_required("admin")
def pause_schedule(schedule_id):
    schedule = Schedule.query.get_or_404(schedule_id)
    schedule.status = "paused" if schedule.status == "active" else "active"
    if schedule.status == "active" and not schedule.next_run_at:
        schedule.next_run_at = next_occurrence(schedule, now_local())
    db.session.commit()
    flash("Schedule status updated.", "success")
    return redirect(url_for("admin_dashboard"))


def seed_data():
    db.create_all()
    if not User.query.filter_by(email="admin@aops.local").first():
        db.session.add(User(name="System Admin", email="admin@aops.local",
                            password_hash=generate_password_hash("admin123"), role="admin"))
    if Product.query.count() == 0:
        db.session.add_all([
            Product(name="Bread", description="Fresh bread", price=25, stock=100),
            Product(name="Milk", description="One litre milk", price=60, stock=80),
            Product(name="Eggs", description="Eggs (one unit)", price=12, stock=200),
            Product(name="Water", description="Bottled water", price=20, stock=100),
        ])
    db.session.commit()


if __name__ == "__main__":
    with app.app_context():
        seed_data()
    scheduler = BackgroundScheduler(timezone="Africa/Addis_Ababa")
    scheduler.add_job(process_due_schedules, "interval", seconds=30, id="recurring_orders", replace_existing=True)
    scheduler.start()
    # Disable the reloader so the background scheduler is not started twice.
    app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
