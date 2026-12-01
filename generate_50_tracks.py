import os
import shutil
import random
from app import app, db, User, Track, Like, Album
from werkzeug.security import generate_password_hash
from ml_genre import predict_genre

def restore_everything():
    print("Начинаем генерацию тестовой базы данных (с анализом жанров)...")
    
    with app.app_context():
        db.create_all()

        # 1. Создаем тестовых пользователей
        for u in ['user1', 'user2', 'user3', 'user4']:
            if not User.query.filter_by(username=u).first():
                db.session.add(User(
                    username=u, 
                    password=generate_password_hash('123'),
                    secret_question="Город, где вы родились?",
                    secret_answer=generate_password_hash('саранск')
                ))
        db.session.commit()
        print("Пользователи готовы.")

        # 2. Копируем аудиофайлы и создаем записи в БД
        source_folder = 'static/music_50'
        dest_folder = 'static/uploads'
        os.makedirs(dest_folder, exist_ok=True)

        files = [f for f in os.listdir(source_folder) if f.endswith('.mp3') or f.endswith('.wav')]
        users = User.query.all()

        # Очищаем базу перед заполнением
        Track.query.delete()
        Like.query.delete()
        Album.query.delete()
        db.session.commit()

        tracks_added = []
        print("Начинаем анализ треков (пожалуйста, подождите)...")
        
        for i, filename in enumerate(files[:50]):
            src_path = os.path.join(source_folder, filename)
            unique_name = f"track_{i+1}_{filename}" 
            dest_path = os.path.join(dest_folder, unique_name)
            
            shutil.copy2(src_path, dest_path)

            # Запускаем ML-модель для определения жанра
            try:
                detected_genre = predict_genre(dest_path)
                print(f"[{i+1}/50] {filename} -> Жанр: {detected_genre}")
            except Exception as e:
                detected_genre = "Не указан"
                print(f"[{i+1}/50] {filename} -> Ошибка анализа")

            # Пытаемся распарсить имя файла (обычно формат "Исполнитель - Название")
            clean_name = os.path.splitext(filename)[0]
            if ' - ' in clean_name:
                title, artist = clean_name.split(' - ', 1)
            else:
                title, artist = clean_name, "Неизвестный"

            user = random.choice(users)
            
            new_track = Track(
                artist_name=artist.strip(),
                track_title=title.strip(),
                file_path=dest_path,
                cover_path='static/covers/default.png',
                genre=detected_genre,
                user_id=user.id
            )
            db.session.add(new_track)
            db.session.flush()
            tracks_added.append(new_track)

        db.session.commit()
        print(f"\nУспешно загружено {len(tracks_added)} треков.")

        # 3. Формируем искусственный Топ (3, 2, 1 лайк)
        # Это нужно, чтобы при первом запуске страница "Каталог" не была пустой
        print("Формируем изначальный Топ...")
        
        if len(tracks_added) >= 3:
            top_1 = tracks_added[0]
            top_2 = tracks_added[1]
            top_3 = tracks_added[2]
            
            # 1-е место: 3 лайка от разных пользователей
            count = 0
            for u in users:
                if u.id != top_1.user_id and count < 3:
                    db.session.add(Like(user_id=u.id, track_id=top_1.id))
                    count += 1
                    
            # 2-е место: 2 лайка
            count = 0
            for u in users:
                if u.id != top_2.user_id and count < 2:
                    db.session.add(Like(user_id=u.id, track_id=top_2.id))
                    count += 1
                    
            # 3-е место: 1 лайк
            count = 0
            for u in users:
                if u.id != top_3.user_id and count < 1:
                    db.session.add(Like(user_id=u.id, track_id=top_3.id))
                    count += 1

        db.session.commit()
        print("Готово! База заполнена, жанры определены, топ сформирован.")

if __name__ == '__main__':
    restore_everything()