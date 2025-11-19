from flask import Flask, render_template, request, redirect, url_for, flash, session
import sqlite3
import os
from functools import wraps
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "books.db")

app = Flask(__name__)
app.secret_key = "change_this_to_a_secure_value"  # change in production

# -------------------------
# DB utils
# -------------------------
def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# -------------------------
# Initialize / reset DB (runs on each start)
# -------------------------
def init_db():
    # Remove DB so it's recreated on every run
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = get_db_connection()

    # books table
    conn.execute("""
        CREATE TABLE books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_id TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('Available', 'Borrowed'))
        );
    """)

    sample_books = [
        ('AB001', 'The Little Prince', 'Antoine de Saint-Exupéry', 'Available'),
        ('AB002', 'To Kill a Mockingbird', 'Harper Lee', 'Borrowed'),
        ('AB003', '1984', 'George Orwell', 'Available'),
    ]
    conn.executemany(
        'INSERT INTO books (book_id, title, author, status) VALUES (?, ?, ?, ?)',
        sample_books
    )

    # users table
    conn.execute("""
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin', 'student'))
        );
    """)
    # default admin + student
    admin_pw = generate_password_hash("admin123")
    student_pw = generate_password_hash("student123")
    conn.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                 ("admin", admin_pw, "admin"))
    conn.execute("INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                 ("student1", student_pw, "student"))

    # borrowed_books table
    conn.execute("""
        CREATE TABLE borrowed_books (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            book_id INTEGER NOT NULL,
            borrow_date TEXT NOT NULL,
            return_date TEXT NOT NULL,
            returned INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id),
            FOREIGN KEY (book_id) REFERENCES books(id)
        );
    """)

    conn.commit()
    conn.close()

# -------------------------
# Role-based decorator
# -------------------------
def login_required(role=None):
    def wrapper(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if "user_id" not in session:
                flash("Please login first.")
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                flash("Access denied.")
                if session.get("role") == "student":
                    return redirect(url_for("student_home"))
                return redirect(url_for("login"))
            return f(*args, **kwargs)
        return decorated
    return wrapper

# -------------------------
# Login / Logout
# -------------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db_connection()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["role"] = user["role"]
            session["username"] = user["username"]
            flash("Logged in successfully.")
            if user["role"] == "admin":
                return redirect(url_for("index"))
            else:
                return redirect(url_for("student_home"))
        else:
            flash("Invalid username or password.")

    return render_template("login.html")

@app.route('/logout')
def logout():
    session.clear()
    flash("Logged out.")
    return redirect(url_for('login'))

# -------------------------
# Student registration
# -------------------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        if not username or not password or not confirm:
            flash("All fields are required.")
            return redirect(url_for("register"))

        if password != confirm:
            flash("Passwords do not match.")
            return redirect(url_for("register"))

        conn = get_db_connection()
        try:
            hashed_pw = generate_password_hash(password)
            conn.execute(
                "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                (username, hashed_pw, "student")
            )
            conn.commit()
            flash("Registration successful! You can now log in.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Username already exists. Choose another.")
        finally:
            conn.close()

    return render_template("register.html")

# -------------------------
# Admin: Index
# -------------------------
@app.route('/')
@login_required(role='admin')
def index():
    q = request.args.get('q', '').strip()
    conn = get_db_connection()

    if q:
        sql = "SELECT * FROM books WHERE book_id LIKE ? OR title LIKE ? OR author LIKE ? ORDER BY id DESC"
        likeq = f"%{q}%"
        rows = conn.execute(sql, (likeq, likeq, likeq)).fetchall()
    else:
        rows = conn.execute('SELECT * FROM books ORDER BY id DESC').fetchall()

    books = [dict(r) for r in rows]
    conn.close()
    return render_template('index.html', books=books, q=q)

# -------------------------
# Admin: Add / Edit / Delete Books
# -------------------------
@app.route('/add', methods=('GET', 'POST'))
@login_required(role='admin')
def add_book():
    if request.method == 'POST':
        book_id = request.form['book_id'].strip()
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        status = request.form.get('status', 'Available')

        if not (book_id and title and author):
            flash('Book ID, Title and Author are required.')
            return redirect(url_for('add_book'))

        conn = get_db_connection()
        try:
            conn.execute(
                'INSERT INTO books (book_id, title, author, status) VALUES (?, ?, ?, ?)',
                (book_id, title, author, status)
            )
            conn.commit()
            flash('Book added successfully.')
        except sqlite3.IntegrityError:
            flash('Book ID must be unique.')
        finally:
            conn.close()

        return redirect(url_for('index'))

    return render_template('add.html')

@app.route('/edit/<int:id>', methods=('GET', 'POST'))
@login_required(role='admin')
def edit_book(id):
    conn = get_db_connection()
    book = conn.execute('SELECT * FROM books WHERE id = ?', (id,)).fetchone()

    if book is None:
        conn.close()
        flash('Book not found.')
        return redirect(url_for('index'))

    if request.method == 'POST':
        book_id = request.form['book_id'].strip()
        title = request.form['title'].strip()
        author = request.form['author'].strip()
        status = request.form.get('status', 'Available')

        if not (book_id and title and author):
            flash('Book ID, Title and Author are required.')
            return redirect(url_for('edit_book', id=id))

        try:
            conn.execute(
                'UPDATE books SET book_id = ?, title = ?, author = ?, status = ? WHERE id = ?',
                (book_id, title, author, status, id)
            )
            conn.commit()
            flash('Book updated successfully.')
        except sqlite3.IntegrityError:
            flash('Book ID must be unique.')
        finally:
            conn.close()

        return redirect(url_for('index'))

    conn.close()
    return render_template('edit.html', book=book)

@app.route('/delete/<int:id>', methods=('POST',))
@login_required(role='admin')
def delete_book(id):
    conn = get_db_connection()
    conn.execute('DELETE FROM books WHERE id = ?', (id,))
    conn.commit()
    conn.close()
    flash('Book deleted successfully.')
    return redirect(url_for('index'))

# -------------------------
# Student Dashboard
# -------------------------
@app.route('/student')
@login_required(role='student')
def student_home():
    user_id = session['user_id']
    conn = get_db_connection()

    available_rows = conn.execute("SELECT * FROM books WHERE status = 'Available' ORDER BY id DESC").fetchall()
    available_books = [dict(r) for r in available_rows]

    borrowed_rows = conn.execute("""
        SELECT bb.id AS borrow_id, b.id AS book_id, b.title, b.author, b.book_id as book_code, bb.borrow_date, bb.return_date, bb.returned
        FROM borrowed_books bb
        JOIN books b ON bb.book_id = b.id
        WHERE bb.user_id = ?
        ORDER BY bb.borrow_date DESC
    """, (user_id,)).fetchall()

    borrowed_books = []
    today = datetime.now().date()
    for r in borrowed_rows:
        row = dict(r)
        try:
            ret_date = datetime.strptime(row['return_date'], "%Y-%m-%d").date()
        except Exception:
            ret_date = today
        row['is_overdue'] = (row['returned'] == 0) and (ret_date < today)
        borrowed_books.append(row)

    conn.close()
    return render_template('student_home.html', available_books=available_books, borrowed_books=borrowed_books)

@app.route('/borrow/<int:id>', methods=['POST'])
@login_required(role='student')
def borrow_book(id):
    user_id = session['user_id']
    today = datetime.now()
    return_date = today + timedelta(days=7)

    conn = get_db_connection()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (id,)).fetchone()
    if not book:
        conn.close()
        flash("Book not found.")
        return redirect(url_for('student_home'))

    if book["status"] == "Borrowed":
        conn.close()
        flash("Book already borrowed.")
        return redirect(url_for('student_home'))

    conn.execute("""
        INSERT INTO borrowed_books (user_id, book_id, borrow_date, return_date)
        VALUES (?, ?, ?, ?)
    """, (user_id, id, today.strftime("%Y-%m-%d"), return_date.strftime("%Y-%m-%d")))

    conn.execute("UPDATE books SET status = 'Borrowed' WHERE id = ?", (id,))
    conn.commit()
    conn.close()

    flash("Book borrowed successfully. Return by: " + return_date.strftime("%Y-%m-%d"))
    return redirect(url_for('student_home'))

@app.route('/return/<int:borrow_id>', methods=['POST'])
@login_required(role='student')
def return_book(borrow_id):
    user_id = session['user_id']
    conn = get_db_connection()
    record = conn.execute("SELECT * FROM borrowed_books WHERE id = ? AND user_id = ?", (borrow_id, user_id)).fetchone()
    if not record:
        conn.close()
        flash("Borrow record not found.")
        return redirect(url_for('student_home'))

    conn.execute("UPDATE borrowed_books SET returned = 1 WHERE id = ?", (borrow_id,))
    conn.execute("UPDATE books SET status = 'Available' WHERE id = ?", (record['book_id'],))
    conn.commit()
    conn.close()

    flash("Book returned. Thank you!")
    return redirect(url_for('student_home'))

# -------------------------
# Inject year for footer
# -------------------------
@app.context_processor
def inject_year():
    return {'year': datetime.now().year}

# -------------------------
# Run app
# -------------------------
if __name__ == '__main__':
    init_db()
    app.run(debug=True)
