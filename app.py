import os
import uuid
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from ml_genre import predict_genre

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-secret-key'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['COVER_FOLDER'] = 'static/covers'

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = None

# Отключаем кэширование, чтобы браузер всегда показывал актуальные данные
@app.after_request
def add_header(response):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, public, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# Модель пользователя
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(300), nullable=False)
    secret_question = db.Column(db.String(200), nullable=True)
    secret_answer = db.Column(db.String(300), nullable=True)
    albums = db.relationship('Album', backref='author', lazy=True)

# Модель альбома
class Album(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    artist_name = db.Column(db.String(100), nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    tracks = db.relationship('Track', backref='album', lazy=True)

# Модель трека
class Track(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    artist_name = db.Column(db.String(100), nullable=False)
    track_title = db.Column(db.String(100), nullable=False)
    file_path = db.Column(db.String(200), nullable=False)
    cover_path = db.Column(db.String(200), nullable=True)
    genre = db.Column(db.String(50), nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    album_id = db.Column(db.Integer, db.ForeignKey('album.id'), nullable=True)

    # Свойство для получения чистого пути к аудио
    @property
    def audio_file(self):
        if not self.file_path: return ''
        clean = self.file_path.replace('\\', '/')
        return clean.split('static/')[-1] if 'static/' in clean else clean

    # Свойство для получения чистого пути к обложке
    @property
    def cover_file(self):
        if not self.cover_path or 'default' in self.cover_path:
            return 'covers/default.png'
        clean = self.cover_path.replace('\\', '/')
        return clean.split('static/')[-1] if 'static/' in clean else clean

# Модель лайка
class Like(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    track_id = db.Column(db.Integer, db.ForeignKey('track.id'), nullable=False)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.route('/')
def landing():
    if current_user.is_authenticated:
        return redirect(url_for('catalog'))
    return render_template('landing.html')

@app.route('/check_auth')
def check_auth():
    return jsonify({'authenticated': current_user.is_authenticated})

@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html')

@app.route('/my_releases')
@login_required
def my_releases():
    tab = request.args.get('tab', 'singles')
    user_albums = Album.query.filter_by(user_id=current_user.id).order_by(Album.id.desc()).all()
    user_singles = Track.query.filter_by(user_id=current_user.id, album_id=None).order_by(Track.id.desc()).all()
    return render_template('my_releases.html', albums=user_albums, singles=user_singles, current_tab=tab)

@app.route('/catalog')
@login_required
def catalog():
    all_tracks = Track.query.order_by(Track.id.desc()).all()
    user_likes = {like.track_id for like in Like.query.filter_by(user_id=current_user.id).all()}

    # Формируем топ-3 трека по лайкам
    top_tracks = sorted(all_tracks, key=lambda t: Like.query.filter_by(track_id=t.id).count(), reverse=True)[:3]
    top_tracks = [t for t in top_tracks if Like.query.filter_by(track_id=t.id).count() > 0]

    # Простой алгоритм рекомендаций: ищем треки, которые лайкали люди с похожими вкусами
    recommended_tracks = []
    other_users_likes = Like.query.filter(Like.user_id != current_user.id).all()

    user_likes_dict = {}
    for like in other_users_likes:
        if like.user_id not in user_likes_dict:
            user_likes_dict[like.user_id] = set()
        user_likes_dict[like.user_id].add(like.track_id)

    similar_users_tracks = set()
    for other_id, tracks in user_likes_dict.items():
        if user_likes.intersection(tracks):
            similar_users_tracks.update(tracks)

    for track_id in similar_users_tracks:
        if track_id not in user_likes:
            track = db.session.get(Track, track_id)
            if track and track.user_id != current_user.id:
                recommended_tracks.append(track)

    recommended_tracks = recommended_tracks[:3]

    likes_count = {}
    for track in all_tracks:
        likes_count[track.id] = Like.query.filter_by(track_id=track.id).count()

    return render_template('catalog.html',
                           all_tracks=all_tracks,
                           liked_ids=user_likes,
                           likes_count=likes_count,
                           top_tracks=top_tracks,
                           recommended=recommended_tracks)

@app.route('/analyze', methods=['POST'])
@login_required
def analyze_track():
    file = request.files.get('track_file')
    if not file or file.filename == '':
        return jsonify({'genre': None})

    try:
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        temp_name = f"temp_{uuid.uuid4().hex}.mp3"
        temp_path = os.path.join(app.config['UPLOAD_FOLDER'], temp_name)
        file.save(temp_path)

        # Вызываем ML-модель для предсказания жанра
        detected_genre = predict_genre(temp_path)

        if os.path.exists(temp_path):
            os.remove(temp_path)

        return jsonify({'genre': detected_genre})
    except Exception as e:
        return jsonify({'genre': None, 'error': str(e)})

@app.route('/upload', methods=['POST'])
@login_required
def upload_track():
    release_type = request.form.get('release_type', 'single')
    artist_name = request.form.get('artist_name', '').strip()

    if release_type == 'single':
        album_name = None
        track_titles = [request.form.get('single_track_title', '').strip()]
        files = [request.files.get('single_track_file')]
        genres = [request.form.get('single_genre', '').strip()]
        cover = request.files.get('track_cover')
    else:
        album_name = request.form.get('album_name', '').strip()
        track_titles = request.form.getlist('track_title[]')
        track_artists = request.form.getlist('track_artist[]')
        files = request.files.getlist('track_file[]')
        genres = request.form.getlist('genre[]')
        cover = request.files.get('album_track_cover')

    if not artist_name or not files or not files[0] or files[0].filename == '':
        flash('Заполните имя артиста и загрузите хотя бы один трек!', 'error')
        return redirect(url_for('dashboard'))

    # Проверяем форматы аудиофайлов на сервере
    allowed_audio_extensions = {'.mp3', '.wav'}
    for file in files:
        if file and file.filename != '':
            ext = os.path.splitext(file.filename)[1].lower()
            if ext not in allowed_audio_extensions:
                flash(f'Неверный формат файла: {file.filename}. Загрузите MP3 или WAV.', 'error')
                return redirect(url_for('dashboard'))

    if release_type == 'single':
        if not genres or not genres[0]:
            flash('Ошибка: выберите жанр трека!', 'error')
            return redirect(url_for('dashboard'))
    else:
        for g in genres:
            if not g:
                flash('Ошибка: выберите жанр для всех треков!', 'error')
                return redirect(url_for('dashboard'))

    if release_type == 'album':
        if not album_name:
            flash('Для альбома нужно указать название.', 'error')
            return redirect(url_for('dashboard'))
        if len(files) < 2:
            flash('В альбоме должно быть минимум 2 трека.', 'error')
            return redirect(url_for('dashboard'))
        if len(files) > 10:
            flash('В альбоме может быть максимум 10 треков.', 'error')
            return redirect(url_for('dashboard'))

    duplicate_releases = []
    duplicates_in_album = []
    seen_tracks = set()

    if release_type == 'album':
        existing_album = Album.query.filter(
            db.func.lower(Album.title) == album_name.lower(),
            db.func.lower(Album.artist_name) == artist_name.lower()
        ).first()
        existing_single = Track.query.filter(
            db.func.lower(Track.track_title) == album_name.lower(),
            db.func.lower(Track.artist_name) == artist_name.lower(),
            Track.album_id == None
        ).first()
        
        if existing_album or existing_single:
            duplicate_releases.append(f'«{artist_name} - {album_name}»')

    for i, file in enumerate(files):
        if not file or file.filename == '':
            continue
        current_title = track_titles[i] if i < len(track_titles) and track_titles[i] else os.path.splitext(secure_filename(file.filename))[0]
        
        if release_type == 'album' and i < len(track_artists) and track_artists[i]:
            current_artist = track_artists[i].strip()
        else:
            current_artist = artist_name
        
        track_key = f"{current_artist.lower()} - {current_title.lower()}"

        if track_key in seen_tracks:
            duplicates_in_album.append(f'«{current_artist} - {current_title}»')
        else:
            seen_tracks.add(track_key)
            
        existing_track = Track.query.filter(
            db.func.lower(Track.track_title) == current_title.lower(),
            db.func.lower(Track.artist_name) == current_artist.lower()
        ).first()
        
        if existing_track and not (release_type == 'album' and current_artist.lower() == artist_name.lower() and current_title.lower() == album_name.lower()):
            duplicate_releases.append(f'«{current_artist} - {current_title}»')

    if duplicates_in_album:
        dup_str = ", ".join(set(duplicates_in_album))
        flash(f'Альбом не должен содержать одинаковых треков: {dup_str}', 'error')
        return redirect(url_for('dashboard'))

    if duplicate_releases:
        unique_dups = list(set(duplicate_releases))
        if len(unique_dups) == 1:
            flash(f'Такой релиз уже существует в системе: {unique_dups[0]}', 'error')
        else:
            dup_str = ", ".join(unique_dups)
            flash(f'Такие релизы уже существуют в системе: {dup_str}', 'error')
        return redirect(url_for('dashboard'))

    try:
        cover_path = 'static/covers/default.png'
        if cover and cover.filename != '':
            os.makedirs(app.config['COVER_FOLDER'], exist_ok=True)
            cover_name = f"{uuid.uuid4().hex}_cover.jpg"
            cover_full_path = os.path.join(app.config['COVER_FOLDER'], cover_name)
            cover.save(cover_full_path)
            cover_path = cover_full_path.replace('\\', '/')

        album_id = None
        if release_type == 'album' and album_name:
            new_album = Album(title=album_name, artist_name=artist_name, user_id=current_user.id)
            db.session.add(new_album)
            db.session.flush()
            album_id = new_album.id

        saved_tracks = []
        for i, file in enumerate(files):
            if not file or file.filename == '':
                continue

            original_name = secure_filename(file.filename)
            unique_name = f"{uuid.uuid4().hex}_{original_name}"
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
            file.save(file_path)

            current_title = track_titles[i] if i < len(track_titles) and track_titles[i] else os.path.splitext(original_name)[0]
            current_genre = genres[i] if i < len(genres) and genres[i] else "Не указан"

            if release_type == 'album' and i < len(track_artists) and track_artists[i]:
                current_artist = track_artists[i].strip()
            else:
                current_artist = artist_name

            new_track = Track(
                artist_name=current_artist,
                track_title=current_title.strip(),
                file_path=file_path,
                cover_path=cover_path,
                user_id=current_user.id,
                genre=current_genre,
                album_id=album_id
            )
            db.session.add(new_track)
            saved_tracks.append(new_track)

        db.session.commit()

        # Формируем уведомление об успешной загрузке
        if release_type == 'single' and len(saved_tracks) == 1:
            flash(f'Релиз «{artist_name} - {saved_tracks[0].track_title}» успешно загружен!', 'success')
        else:
            flash(f'Релиз «{artist_name} - {album_name}» успешно загружен!', 'success')

    except Exception as e:
        db.session.rollback()
        flash(f'Ошибка при сохранении: {e}', 'error')

    return redirect(url_for('dashboard'))

@app.route('/delete/<int:track_id>', methods=['POST'])
@login_required
def delete_track(track_id):
    track = Track.query.get_or_404(track_id)
    if track.user_id != current_user.id:
        flash('У вас нет прав на удаление!', 'error')
        return redirect(url_for('my_releases'))
    try:
        album_id = track.album_id
        Like.query.filter_by(track_id=track.id).delete()
        
        # Удаляем физические файлы с диска
        if os.path.exists(track.file_path):
            os.remove(track.file_path)
        if track.cover_path and 'default.png' not in track.cover_path:
            clean_cover_path = track.cover_path.replace('/', '\\')
            if os.path.exists(clean_cover_path):
                os.remove(clean_cover_path)
                
        db.session.delete(track)
        db.session.commit()

        flash(f'Релиз «{track.artist_name} - {track.track_title}» успешно удален!', 'success')

        # Если удалили трек из альбома и там остался 1 трек, распускаем альбом
        if album_id:
            album = db.session.get(Album, album_id)
            if album:
                remaining_tracks = Track.query.filter_by(album_id=album_id).all()
                if len(remaining_tracks) <= 1:
                    for rt in remaining_tracks:
                        rt.album_id = None
                    db.session.delete(album)
                    db.session.commit()

    except Exception as e:
        db.session.rollback()
        flash(f'Ошибка: {e}', 'error')
    return redirect(url_for('my_releases'))

@app.route('/delete_album/<int:album_id>', methods=['POST'])
@login_required
def delete_album(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id != current_user.id:
        flash('Нет прав!', 'error')
        return redirect(url_for('my_releases'))
    try:
        album_title = album.title
        artist_name = album.artist_name if album.artist_name else "Неизвестный"

        tracks = Track.query.filter_by(album_id=album_id).all()
        for track in tracks:
            Like.query.filter_by(track_id=track.id).delete()
            if os.path.exists(track.file_path):
                os.remove(track.file_path)
            if track.cover_path and 'default.png' not in track.cover_path:
                clean_path = track.cover_path.replace('/', '\\')
                if os.path.exists(clean_path): os.remove(clean_path)
            db.session.delete(track)
        db.session.delete(album)
        db.session.commit()

        flash(f'Релиз «{artist_name} - {album_title}» успешно удален!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Ошибка: {e}', 'error')
    return redirect(url_for('my_releases', tab='albums'))

@app.route('/edit/<int:track_id>', methods=['POST'])
@login_required
def edit_track(track_id):
    track = Track.query.get_or_404(track_id)
    if track.user_id != current_user.id:
        flash('Нет прав!', 'error')
        return redirect(url_for('my_releases'))

    new_artist = request.form.get('artist_name', '').strip()
    new_title = request.form.get('track_title', '').strip()
    new_genre = request.form.get('genre', '').strip()
    new_cover = request.files.get('edit_cover')
    delete_cover_flag = request.form.get('delete_cover')

    try:
        track.artist_name = new_artist
        track.track_title = new_title
        if new_genre:
            track.genre = new_genre

        if delete_cover_flag == '1':
            if track.cover_path and 'default.png' not in track.cover_path:
                old_path = track.cover_path.replace('/', '\\')
                if os.path.exists(old_path):
                    try: os.remove(old_path)
                    except: pass
            track.cover_path = 'static/covers/default.png'

        if new_cover and new_cover.filename != '':
            os.makedirs(app.config['COVER_FOLDER'], exist_ok=True)
            cover_name = f"{uuid.uuid4().hex}_cover.jpg"
            cover_full_path = os.path.join(app.config['COVER_FOLDER'], cover_name)
            new_cover.save(cover_full_path)

            if track.cover_path:
                old_path = track.cover_path.replace('/', '\\')
                if os.path.exists(old_path) and 'default.png' not in old_path:
                    os.remove(old_path)

            track.cover_path = cover_full_path.replace('\\', '/')

        db.session.commit()
        flash('Обновлено!', 'success')
    except Exception as e:
        db.session.rollback()
        if 'cover_full_path' in locals() and os.path.exists(cover_full_path):
            os.remove(cover_full_path)
        flash(f'Ошибка: {e}', 'error')
    return redirect(url_for('my_releases'))

@app.route('/edit_album_cover/<int:album_id>', methods=['POST'])
@login_required
def edit_album_cover(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id != current_user.id:
        return jsonify({'status': 'error', 'message': 'Нет прав'})

    if 'album_cover' not in request.files:
        return jsonify({'status': 'error', 'message': 'Нет файла'})

    file = request.files['album_cover']
    if file.filename == '':
        return jsonify({'status': 'error', 'message': 'Пустой файл'})

    try:
        os.makedirs(app.config['COVER_FOLDER'], exist_ok=True)
        cover_name = f"album_{uuid.uuid4().hex}_cover.jpg"
        cover_full_path = os.path.join(app.config['COVER_FOLDER'], cover_name)
        file.save(cover_full_path)

        clean_path = cover_full_path.replace('\\', '/')

        tracks = Track.query.filter_by(album_id=album_id).all()
        old_covers = set()

        for track in tracks:
            if track.cover_path and 'default.png' not in track.cover_path:
                old_covers.add(track.cover_path)
            track.cover_path = clean_path

        db.session.commit()

        for old_path in old_covers:
            clean_old = old_path.replace('/', '\\')
            if os.path.exists(clean_old):
                try: os.remove(clean_old)
                except: pass

        return jsonify({'status': 'success', 'new_path': clean_path})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/delete_album_cover/<int:album_id>', methods=['POST'])
@login_required
def delete_album_cover(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id != current_user.id:
        return jsonify({'status': 'error'})

    try:
        tracks = Track.query.filter_by(album_id=album_id).all()
        for track in tracks:
            if track.cover_path and 'default.png' not in track.cover_path:
                clean_path = track.cover_path.replace('/', '\\')
                if os.path.exists(clean_path):
                    try: os.remove(clean_path)
                    except: pass
            track.cover_path = 'static/covers/default.png'

        db.session.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error'})

@app.route('/edit_album_meta/<int:album_id>', methods=['POST'])
@login_required
def edit_album_meta(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id != current_user.id:
        return jsonify({'status': 'error', 'message': 'Нет прав'})
    
    new_title = request.form.get('title', '').strip()
    new_artist = request.form.get('artist_name', '').strip()
    
    try:
        album.title = new_title
        album.artist_name = new_artist
        db.session.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/edit_album_track/<int:track_id>', methods=['POST'])
@login_required
def edit_album_track(track_id):
    track = Track.query.get_or_404(track_id)
    if track.user_id != current_user.id:
        return jsonify({'status': 'error', 'message': 'Нет прав'})

    new_artist = request.form.get('artist_name', '').strip()
    new_title = request.form.get('track_title', '').strip()
    new_genre = request.form.get('genre', '').strip()

    try:
        track.artist_name = new_artist
        track.track_title = new_title
        if new_genre:
            track.genre = new_genre
        db.session.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/get_album_tracks/<int:album_id>')
@login_required
def get_album_tracks(album_id):
    album = Album.query.get_or_404(album_id)
    if album.user_id != current_user.id:
        return jsonify({'status': 'error'})
    tracks = Track.query.filter_by(album_id=album_id).all()
    result = []
    for t in tracks:
        result.append({
            'id': t.id,
            'title': t.track_title,
            'artist': t.artist_name,
            'genre': t.genre,
            'audio': url_for('static', filename=t.audio_file)
        })
    return jsonify({'tracks': result, 'title': album.title, 'artist': album.artist_name})

@app.route('/delete_cover/<int:track_id>', methods=['POST'])
@login_required
def delete_cover(track_id):
    track = Track.query.get_or_404(track_id)
    if track.user_id != current_user.id:
        return jsonify({'status': 'error'})

    if track.cover_path and 'default.png' not in track.cover_path:
        clean_cover_path = track.cover_path.replace('/', '\\')
        if os.path.exists(clean_cover_path):
            os.remove(clean_cover_path)

    track.cover_path = 'static/covers/default.png'
    db.session.commit()
    return jsonify({'status': 'success'})

@app.route('/like/<int:track_id>', methods=['POST'])
@login_required
def like_track(track_id):
    existing = Like.query.filter_by(user_id=current_user.id, track_id=track_id).first()
    if not existing:
        db.session.add(Like(user_id=current_user.id, track_id=track_id))
        db.session.commit()
    return jsonify({'status': 'liked', 'count': Like.query.filter_by(track_id=track_id).count()})

@app.route('/unlike/<int:track_id>', methods=['POST'])
@login_required
def unlike_track(track_id):
    like = Like.query.filter_by(user_id=current_user.id, track_id=track_id).first()
    if like:
        db.session.delete(like)
        db.session.commit()
    return jsonify({'status': 'unliked', 'count': Like.query.filter_by(track_id=track_id).count()})

@app.route('/delete_account', methods=['POST'])
@login_required
def delete_account():
    try:
        Like.query.filter_by(user_id=current_user.id).delete()
        user_tracks = Track.query.filter_by(user_id=current_user.id).all()
        for track in user_tracks:
            Like.query.filter_by(track_id=track.id).delete()
            if os.path.exists(track.file_path):
                os.remove(track.file_path)
            if track.cover_path and 'default.png' not in track.cover_path:
                clean_cover_path = track.cover_path.replace('/', '\\')
                if os.path.exists(clean_cover_path):
                    os.remove(clean_cover_path)
            db.session.delete(track)

        Album.query.filter_by(user_id=current_user.id).delete()

        user = db.session.get(User, current_user.id)
        logout_user()
        db.session.delete(user)
        db.session.commit()
        flash('Аккаунт удалён.', 'success')
        return redirect(url_for('login'))
    except Exception as e:
        db.session.rollback()
        flash(f'Ошибка: {e}', 'error')
        return redirect(url_for('dashboard'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('catalog'))
        flash('Неверный логин или пароль', 'error')
        return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password')
        secret_question = request.form.get('secret_question', '').strip()
        secret_answer = request.form.get('secret_answer', '').strip()

        if not username or not password or not secret_question or not secret_answer:
            flash('Заполните все поля!', 'error')
            return redirect(url_for('register'))

        if User.query.filter_by(username=username).first():
            flash('Пользователь уже существует', 'error')
            return redirect(url_for('register'))

        try:
            new_user = User(username=username, password=generate_password_hash(password),
                            secret_question=secret_question, secret_answer=generate_password_hash(secret_answer.lower()))
            db.session.add(new_user)
            db.session.commit()
            flash('Регистрация успешна! Войдите.', 'success')
            return redirect(url_for('login'))
        except Exception as e:
            db.session.rollback()
            flash(f"Ошибка: {e}", 'error')
            return redirect(url_for('register'))
    return render_template('register.html')

@app.route('/forgot', methods=['GET', 'POST'])
def forgot():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        user = User.query.filter_by(username=username).first()
        
        if not user:
            flash('Пользователь не найден', 'error')
            return redirect(url_for('forgot'))
            
        session['reset_user_id'] = user.id
        return redirect(url_for('reset_password'))
        
    return render_template('forgot.html')

@app.route('/reset_password', methods=['GET', 'POST'])
def reset_password():
    user_id = session.get('reset_user_id')
    if not user_id:
        return redirect(url_for('forgot'))
    user = db.session.get(User, user_id)
    if request.method == 'POST':
        answer = request.form.get('secret_answer', '').strip().lower()
        new_password = request.form.get('new_password')
        if check_password_hash(user.secret_answer, answer):
            user.password = generate_password_hash(new_password)
            db.session.commit()
            session.pop('reset_user_id', None)
            flash('Пароль изменён!', 'success')
            return redirect(url_for('login'))
        flash('Неверный ответ.', 'error')
    return render_template('reset_password.html', question=user.secret_question)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('landing'))

@app.route('/check_duplicates', methods=['POST'])
@login_required
def check_duplicates():
    data = request.get_json()
    tracks_to_check = data.get('tracks', [])
    album_to_check = data.get('album')
    exclude_track_id = data.get('exclude_track_id')
    exclude_album_id = data.get('exclude_album_id')
    
    duplicates = []
    seen_tracks = set()
    duplicates_in_album = []

    if album_to_check:
        a_artist = album_to_check.get('artist', '').strip()
        a_title = album_to_check.get('title', '').strip()
        if a_artist and a_title:
            query_album = Album.query.filter(
                db.func.lower(Album.title) == a_title.lower(),
                db.func.lower(Album.artist_name) == a_artist.lower()
            )
            if exclude_album_id:
                query_album = query_album.filter(Album.id != exclude_album_id)
            
            query_single = Track.query.filter(
                db.func.lower(Track.track_title) == a_title.lower(),
                db.func.lower(Track.artist_name) == a_artist.lower(),
                Track.album_id == None
            )
            
            if query_album.first():
                duplicates.append(f'«{a_artist} - {a_title}»')
            elif not exclude_track_id and query_single.first():
                duplicates.append(f'«{a_artist} - {a_title}»')

    for t in tracks_to_check:
        artist = t.get('artist', '').strip()
        title = t.get('title', '').strip()
        if not artist or not title:
            continue
            
        track_key = f"{artist.lower()} - {title.lower()}"
        
        if track_key in seen_tracks:
            duplicates_in_album.append(f'«{artist} - {title}»')
        else:
            seen_tracks.add(track_key)

        query_track = Track.query.filter(
            db.func.lower(Track.track_title) == title.lower(),
            db.func.lower(Track.artist_name) == artist.lower()
        )
        if exclude_track_id:
            query_track = query_track.filter(Track.id != exclude_track_id)
            
        query_album = Album.query.filter(
            db.func.lower(Album.title) == title.lower(),
            db.func.lower(Album.artist_name) == artist.lower()
        )
        if exclude_album_id:
            query_album = query_album.filter(Album.id != exclude_album_id)

        if query_track.first() or query_album.first():
            if album_to_check and album_to_check.get('artist').lower() == artist.lower() and album_to_check.get('title').lower() == title.lower():
                pass
            else:
                duplicates.append(f'«{artist} - {title}»')

    return jsonify({
        'duplicates': list(set(duplicates)),
        'duplicates_in_album': list(set(duplicates_in_album))
    })

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        os.makedirs(app.config['COVER_FOLDER'], exist_ok=True)
        
    app.run(host='127.0.0.1', port=5000, debug=True)