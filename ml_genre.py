import librosa
import numpy as np

# База эталонных треков для сравнения (по 3 трека на каждый жанр).
# Алгоритм извлекает фичи из загруженного трека и ищет ближайший эталон.
ETALONS = [
    # Рок
    {"genre": "Рок", "path": "static/etallons/rock_1.mp3"},
    {"genre": "Рок", "path": "static/etallons/rock_2.mp3"},
    {"genre": "Рок", "path": "static/etallons/rock_0.mp3"}, # Кино
    # Поп
    {"genre": "Поп", "path": "static/etallons/pop_1.mp3"},
    {"genre": "Поп", "path": "static/etallons/pop_2.mp3"},
    {"genre": "Поп", "path": "static/etallons/pop_0.mp3"}, # Zivert
    # Рэп
    {"genre": "Рэп / Хип-хоп", "path": "static/etallons/rap_hiphop_1.mp3"},
    {"genre": "Рэп / Хип-хоп", "path": "static/etallons/rap_hiphop_2.mp3"},
    {"genre": "Рэп / Хип-хоп", "path": "static/etallons/rap_hiphop_0.mp3"}, # Markul
    # Джаз
    {"genre": "Джаз", "path": "static/etallons/jazz_1.mp3"},
    {"genre": "Джаз", "path": "static/etallons/jazz_2.mp3"},
    {"genre": "Джаз", "path": "static/etallons/jazz_0.mp3"}, # Igor Butman
    # Электронная
    {"genre": "Электронная", "path": "static/etallons/electronic_1.mp3"},
    {"genre": "Электронная", "path": "static/etallons/electronic_2.mp3"},
    {"genre": "Электронная", "path": "static/etallons/electronic_0.mp3"}, # Smash
    # R&B / Соул
    {"genre": "R&B / Соул", "path": "static/etallons/soul_1.mp3"},
    {"genre": "R&B / Соул", "path": "static/etallons/soul_2.mp3"},
    {"genre": "R&B / Соул", "path": "static/etallons/soul_0.mp3"} # Ёлка
]

def extract_features(file_path):
    """
    Извлекает аудио-признаки из файла с помощью librosa.
    Темп (BPM), спектральный центроид (яркость звука), 
    частоту пересечения нуля (шумность) и долю басов.
    """
    try:
        # Загружаем первые 30 секунд трека для анализа
        y, sr = librosa.load(file_path, duration=30)
        
        tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
        centroid = np.mean(librosa.feature.spectral_centroid(y=y, sr=sr))
        zcr = np.mean(librosa.feature.zero_crossing_rate(y))
        
        # Вычисляем долю низких частот (басов) в общем спектре
        stft = np.abs(librosa.stft(y))
        freqs = librosa.fft_frequencies(sr=sr)
        bass_indices = np.where(freqs < 200)[0]
        bass_ratio = np.sum(stft[bass_indices, :]) / (np.sum(stft) + 1e-6)
        
        return [tempo, centroid, zcr, bass_ratio]
    except Exception as e:
        print(f"Ошибка чтения {file_path}: {e}")
        return None

def calculate_distance(f1, f2):
    """
    Считает евклидово расстояние между признаками.
    Данные нормализуются (делятся на примерные максимумы), 
    чтобы разные масштабы (например, темп 120 и центроид 3000) не искажали результат.
    """
    n1 = [f1[0]/200.0, f1[1]/5000.0, f1[2]*5.0, f1[3]*2.0]
    n2 = [f2[0]/200.0, f2[1]/5000.0, f2[2]*5.0, f2[3]*2.0]
    
    return np.sqrt((n1[0]-n2[0])**2 + (n1[1]-n2[1])**2 + (n1[2]-n2[2])**2 + (n1[3]-n2[3])**2)

def predict_genre(file_path):
    """
    Основная функция предсказания жанра. 
    Сравнивает фичи нового трека со всеми эталонами и возвращает самый близкий по жанру.
    """
    new_features = extract_features(file_path)
    if not new_features:
        return "Неизвестно"
    
    closest_genre = "Неизвестно"
    min_distance = float('inf')
    
    for etalon in ETALONS:
        etalon_features = extract_features(etalon["path"])
        if etalon_features:
            dist = calculate_distance(new_features, etalon_features)
            if dist < min_distance:
                min_distance = dist
                closest_genre = etalon["genre"]
                
    return closest_genre