from flask import Flask, render_template, redirect, url_for, flash, request, jsonify, abort
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from flask_wtf.csrf import CSRFProtect
from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user,
)
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Length, EqualTo
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'super-secret-key-change-in-prod')
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv(
    'DATABASE_URL', 
    'postgresql://postgres:postgres@postgres:5432/postgres'
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
# The session cookie carries the login, so keep it away from JavaScript and
# from cross-site requests.
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

db = SQLAlchemy(app)

# The task API is written to with fetch(), so CSRF has to be enforced on every
# request rather than only on the forms that call hidden_tag().
csrf = CSRFProtect(app)

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please log in to see your tasks.'


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ==================== it create a table, where a row is a id(everyona has uniqe one)====================
class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    tasks = db.relationship(
        'Task', backref='user', lazy='dynamic', cascade='all, delete-orphan'
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Task(db.Model):
    __tablename__ = 'tasks'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey('users.id'), nullable=False, index=True
    )
    title = db.Column(db.String(255), nullable=False)
    est_pomodoros = db.Column(db.Integer, nullable=False, default=1)
    done = db.Column(db.Boolean, nullable=False, default=False)
    # At most one task per user is active; set_active() clears the others.
    is_active = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'est_pomodoros': self.est_pomodoros,
            'done': self.done,
            'is_active': self.is_active,
            'position': self.position,
        }


# ==================== FORMS ====================
class RegistrationForm(FlaskForm):
    username = StringField('Username', validators=[
        DataRequired(), 
        Length(min=3, max=80)
    ])
    email = StringField('Email', validators=[DataRequired()])
    password = PasswordField('Password', validators=[
        DataRequired(), 
        Length(min=6)
    ])
    submit = SubmitField('Register')

class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Login')


# ==================== HELPERS ====================
def owned_task_or_404(task_id):
    """Look a task up inside the signed-in user's own rows only.

    Everything that reads or writes a task goes through here, so a task id
    belonging to somebody else is indistinguishable from one that does not
    exist.
    """
    task = Task.query.filter_by(id=task_id, user_id=current_user.id).first()
    if task is None:
        abort(404)
    return task


def next_position():
    highest = (
        db.session.query(db.func.max(Task.position))
        .filter(Task.user_id == current_user.id)
        .scalar()
    )
    return 0 if highest is None else highest + 1


# ==================== ROUTES ====================
@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = RegistrationForm()
    if form.validate_on_submit():
        if User.query.filter_by(username=form.username.data).first():
            flash('Username already exists')
            return redirect(url_for('register'))

        if User.query.filter_by(email=form.email.data).first():
            flash('Email already registered')
            return redirect(url_for('register'))

        user = User(username=form.username.data, email=form.email.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        
        flash('Registration successful! Please log in.')
        return redirect(url_for('login'))
    return render_template('register.html', form=form)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid username or password')
    return render_template('login.html', form=form)

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    flash('Logged out.')
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html', username=current_user.username)


# ==================== TASK API ====================
@app.route('/api/tasks', methods=['GET'])
@login_required
def list_tasks():
    tasks = (
        Task.query.filter_by(user_id=current_user.id)
        .order_by(Task.position.asc(), Task.id.asc())
        .all()
    )
    return jsonify([task.to_dict() for task in tasks])


@app.route('/api/tasks', methods=['POST'])
@login_required
def create_task():
    payload = request.get_json(silent=True) or {}
    title = (payload.get('title') or '').strip()
    if not title:
        return jsonify({'error': 'Title is required'}), 400
    if len(title) > 255:
        return jsonify({'error': 'Title is too long'}), 400

    try:
        est = int(payload.get('est_pomodoros', 1))
    except (TypeError, ValueError):
        return jsonify({'error': 'Estimated pomodoros must be a number'}), 400
    if not 1 <= est <= 99:
        return jsonify({'error': 'Estimated pomodoros must be between 1 and 99'}), 400

    task = Task(
        user_id=current_user.id,
        title=title,
        est_pomodoros=est,
        position=next_position(),
    )
    db.session.add(task)
    db.session.commit()
    return jsonify(task.to_dict()), 201


@app.route('/api/tasks/<int:task_id>', methods=['PATCH'])
@login_required
def update_task(task_id):
    task = owned_task_or_404(task_id)
    payload = request.get_json(silent=True) or {}

    if 'title' in payload:
        title = (payload.get('title') or '').strip()
        if not title:
            return jsonify({'error': 'Title is required'}), 400
        if len(title) > 255:
            return jsonify({'error': 'Title is too long'}), 400
        task.title = title

    if 'est_pomodoros' in payload:
        try:
            est = int(payload['est_pomodoros'])
        except (TypeError, ValueError):
            return jsonify({'error': 'Estimated pomodoros must be a number'}), 400
        if not 1 <= est <= 99:
            return jsonify({'error': 'Estimated pomodoros must be between 1 and 99'}), 400
        task.est_pomodoros = est

    if 'done' in payload:
        task.done = bool(payload['done'])
        if task.done:
            # A finished task should not stay the one you are working on.
            task.is_active = False

    if 'is_active' in payload:
        if bool(payload['is_active']):
            Task.query.filter_by(user_id=current_user.id).update(
                {'is_active': False}
            )
            task.is_active = True
            task.done = False
        else:
            task.is_active = False

    db.session.commit()
    return jsonify(task.to_dict())


@app.route('/api/tasks/<int:task_id>', methods=['DELETE'])
@login_required
def delete_task(task_id):
    task = owned_task_or_404(task_id)
    db.session.delete(task)
    db.session.commit()
    return '', 204


@app.route('/api/tasks/reorder', methods=['POST'])
@login_required
def reorder_tasks():
    payload = request.get_json(silent=True) or {}
    order = payload.get('order')
    if not isinstance(order, list):
        return jsonify({'error': 'order must be a list of task ids'}), 400

    owned = {
        task.id: task
        for task in Task.query.filter_by(user_id=current_user.id).all()
    }
    # Ids that are not the caller's own are rejected outright rather than
    # skipped, so a mixed-in id can never shuffle somebody else's list.
    if set(order) != set(owned):
        return jsonify({'error': 'order must list exactly your own tasks'}), 400

    for position, task_id in enumerate(order):
        owned[task_id].position = position
    db.session.commit()
    return jsonify({'ok': True})


@app.route('/api/tasks/finished', methods=['DELETE'])
@login_required
def clear_finished_tasks():
    Task.query.filter_by(user_id=current_user.id, done=True).delete()
    db.session.commit()
    return '', 204


if __name__ == '__main__':
    with app.app_context():
        db.create_all()  # Creates tables automatically on first run
    app.run(host='0.0.0.0', port=5000, debug=True)
