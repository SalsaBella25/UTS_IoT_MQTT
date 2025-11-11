import json
import os
from datetime import datetime
from flask import Flask, jsonify, request, render_template
from flask_mqtt import Mqtt
from flask_cors import CORS 
import mysql.connector
from collections import defaultdict # Import yang dibutuhkan

# --- KONFIGURASI APLIKASI ---
app = Flask(__name__)
CORS(app)

# Konfigurasi MySQL (Ganti dengan kredensial Anda)
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root', # Ganti
    'password': '', # Ganti
    'database': 'iot_db' # Ganti
}

# Konfigurasi MQTT (Sesuai dengan kode Arduino)
app.config['MQTT_BROKER_URL'] = 'broker.hivemq.com'
app.config['MQTT_BROKER_PORT'] = 1883
app.config['MQTT_USERNAME'] = ''
app.config['MQTT_PASSWORD'] = ''
app.config['MQTT_KEEPALIVE'] = 5
app.config['MQTT_TLS_ENABLED'] = False

TOPIC_SENSOR = "sensor_data"
TOPIC_RELAY = "relay_data"

mqtt = Mqtt(app)

# Fungsi untuk mendapatkan koneksi database
def get_db_connection():
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        return conn
    except mysql.connector.Error as err:
        print(f"Error connecting to MySQL: {err}")
        return None

# ----------------------------------------
# LOGIKA MQTT
# ----------------------------------------

@mqtt.on_connect()
def handle_connect(client, userdata, flags, rc):
    if rc == 0:
        print("✅ Terhubung ke MQTT Broker dengan Flask.")
        mqtt.subscribe(TOPIC_SENSOR)
        print(f"📡 Berhasil subscribe ke topik: {TOPIC_SENSOR}")
    else:
        print(f"❌ Gagal terhubung ke MQTT Broker: {rc}")

@mqtt.on_message()
def handle_mqtt_message(client, userdata, message):
    topic = message.topic
    payload = message.payload.decode()
    
    if topic == TOPIC_SENSOR:
        try:
            data = json.loads(payload)
            print(f"📥 Data diterima dari ESP32: {data}")
            
            # Ekstrak data
            temperature = data.get('temperature')
            humidity = data.get('humidity')
            ldr_value = data.get('ldr')
            relay_status = data.get('relay')

            if all([temperature, humidity, ldr_value, relay_status]) is not None:
                conn = get_db_connection()
                if conn:
                    cursor = conn.cursor()
                    
                    # 1. Simpan data sensor ke tabel sensor_data
                    insert_query = """
                    INSERT INTO sensor_data (temperature, humidity, ldr_value, relay_status) 
                    VALUES (%s, %s, %s, %s)
                    """
                    cursor.execute(insert_query, (temperature, humidity, ldr_value, relay_status))
                    
                    # 2. Update status relay terakhir di tabel relay_state
                    update_query = """
                    INSERT INTO relay_state (id, status) 
                    VALUES (1, %s)
                    ON DUPLICATE KEY UPDATE status = %s
                    """
                    status_for_db = str(relay_status)
                    cursor.execute(update_query, (status_for_db, status_for_db))
                    
                    conn.commit()
                    cursor.close()
                    conn.close()
                    print("💾 Data sensor dan status relay berhasil disimpan/diperbarui.")
            
        except json.JSONDecodeError:
            print(f"❌ Error decoding JSON: {payload}")
        except Exception as e:
            print(f"❌ Error memproses pesan MQTT dan menyimpan ke DB: {e}")

# ----------------------------------------
# ENDPOINTS API (Flask Routes)
# ----------------------------------------

# Endpoint untuk melayani file index.html sebagai dashboard utama
@app.route('/', methods=['GET'])
def index():
    # Catatan: flask akan mencari 'index.html' di dalam folder 'templates'
    return render_template('index.html')

# Endpoint untuk mendapatkan data sensor terbaru
@app.route('/api/latest-data', methods=['GET'])
def get_latest_data():
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Gagal terhubung ke database"}), 500

    cursor = conn.cursor(dictionary=True)
    # Pastikan mengambil status relay
    query = "SELECT id, temperature, humidity, ldr_value, relay_status, timestamp FROM sensor_data ORDER BY id DESC LIMIT 1"
    cursor.execute(query)
    
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    
    if row:
        if 'timestamp' in row and isinstance(row['timestamp'], datetime):
            row['timestamp'] = row['timestamp'].strftime('%Y-%m-%d %H:%M:%S')
        # Tambahkan status relay ke response jika belum ada (misal dari SELECT *)
        return jsonify(row)
    else:
        return jsonify({"message": "Tidak ada data sensor ditemukan."}), 404

# NEW: Endpoint khusus untuk tabel riwayat data (50 data terakhir)
@app.route('/api/history-data', methods=['GET'])
def get_history_data():
    """Mengambil 50 data sensor terakhir untuk mengisi tabel riwayat."""
    conn = get_db_connection()
    if not conn:
        print("❗ Gagal terhubung ke database saat mengambil data riwayat (Error 500 dikirim)")
        return jsonify({"error": "Gagal terhubung ke database"}), 500

    cursor = conn.cursor(dictionary=True)
    # MENGUBAH: Mengambil nama kolom asli (temperature, humidity, ldr_value, relay_status) 
    # untuk konsistensi dengan frontend, karena timestamp sudah terbaca dengan baik.
    query = """
    SELECT 
        id, 
        timestamp, 
        temperature, 
        humidity, 
        ldr_value, 
        relay_status
    FROM sensor_data 
    ORDER BY id DESC 
    LIMIT 50
    """
    
    try:
        cursor.execute(query)
        rows = cursor.fetchall()

        if not rows:
            return jsonify([]), 200 # Kembalikan array kosong jika tidak ada data

        # Konversi objek datetime ke string
        for row in rows:
            if 'timestamp' in row and isinstance(row['timestamp'], datetime):
                row['timestamp'] = row['timestamp'].strftime('%Y-%m-%d %H:%M:%S')

        # Kembalikan array data
        return jsonify(rows), 200

    except mysql.connector.Error as err:
        print(f"❌ Error saat menjalankan query history: {err}")
        return jsonify({"error": "Gagal mengambil data riwayat dari database"}), 500
    finally:
        cursor.close()
        conn.close()


# Endpoint untuk mendapatkan ringkasan data (suhu min/max/rata-rata)
# Catatan: Endpoint ini terlalu kompleks dan lambat jika data DB besar, pertimbangkan caching atau query yang lebih terbatas.
@app.route('/api/summary-data', methods=['GET'])
def get_dashboard_summary():
    conn = get_db_connection()
    if not conn:
        print("❗ Gagal terhubung ke database saat mengambil ringkasan data (Error 500 dikirim)")
        return jsonify({"error": "Gagal terhubung ke database"}), 500

    cursor = conn.cursor(dictionary=True)
    # Query ini tetap mengambil SEMUA data untuk perhitungan global
    query = "SELECT id, temperature, humidity, ldr_value, timestamp FROM sensor_data ORDER BY id ASC"
    
    try:
        cursor.execute(query)
        rows = cursor.fetchall()
        if not rows:
            return jsonify({"message": "Tidak ada data sensor ditemukan."}), 404

        # Import sudah di atas, tidak perlu di sini
        temperatures, humidities, ldr_values = [], [], []
        max_temp_items, max_humid_items = {}, {}
        temp_per_month_year = defaultdict(lambda: {'max_temp': -float('inf'), 'count': 0})

        for row in rows:
            try:
                # Menggunakan nama kolom asli dari DB
                temp = float(row['temperature'])
                hum = float(row['humidity'])
                ldr = int(row['ldr_value'])
            except (ValueError, TypeError):
                continue

            temperatures.append(temp)
            humidities.append(hum)
            ldr_values.append(ldr)
            
            timestamp_dt = row['timestamp']
            timestamp_str = timestamp_dt.strftime('%Y-%m-%d %H:%M:%S') if isinstance(timestamp_dt, datetime) else str(timestamp_dt)

            item = {
                "humid": round(hum, 2),
                "idx": row["id"],
                "kecerahan": ldr,
                "suhun": round(temp, 2),
                "timestamp": timestamp_str
            }

            # Suhu max global
            if not max_temp_items or temp > list(max_temp_items.values())[0]['suhun']:
                max_temp_items = {row['id']: item}
            elif temp == list(max_temp_items.values())[0]['suhun']:
                max_temp_items[row['id']] = item

            # Humid max global
            if not max_humid_items or hum > list(max_humid_items.values())[0]['humid']:
                max_humid_items = {row['id']: item}
            elif hum == list(max_humid_items.values())[0]['humid']:
                max_humid_items[row['id']] = item

            # Max suhu per month-year
            if isinstance(timestamp_dt, datetime):
                month_year = timestamp_dt.strftime('%m-%Y')
                if temp > temp_per_month_year[month_year]['max_temp']:
                    temp_per_month_year[month_year]['max_temp'] = temp
                temp_per_month_year[month_year]['count'] += 1

        # Kalkulasi suhu global
        suhu_max = max(temperatures) if temperatures else 0
        suhu_min = min(temperatures) if temperatures else 0
        suhu_rata = sum(temperatures) / len(temperatures) if temperatures else 0

        # Gabungan nilai suhu dan humid maksimum
        combined_data = {}
        for d in list(max_temp_items.values()) + list(max_humid_items.values()):
            combined_data[d["idx"]] = d
        nilai_suhu_max_humid_max = list(combined_data.values())[:2]

        # Ambil bulan-tahun dengan suhu tertinggi
        sorted_month_year = sorted(
            temp_per_month_year.items(),
            key=lambda item: item[1]["max_temp"],
            reverse=True
        )
        month_year_max = []
        for month_year_str, data in sorted_month_year[:2]:
            month, year = month_year_str.split("-")
            month_year_max.append({"month_year": f"{int(month)}-{year}"})

        # Final JSON
        final_json = {
            "suhumax": round(suhu_max, 2),
            "suhumin": round(suhu_min, 2),
            "suhurata": round(suhu_rata, 2),
            "month_year_max": month_year_max,
            "nilai_suhu_max_humid_max": nilai_suhu_max_humid_max
        }

        return jsonify(final_json), 200

    except mysql.connector.Error as err:
        print(f"❌ Error saat menjalankan query summary: {err}")
        return jsonify({"error": "Gagal mengambil data dari database"}), 500
    finally:
        cursor.close()
        conn.close()


# Endpoint untuk mengontrol Relay
@app.route('/api/control-relay', methods=['POST'])
def control_relay():
    data = request.get_json()
    action = data.get('action', '').upper()
    
    payload = None
    if action == 'ON':
        payload = '1'
    elif action == 'OFF':
        payload = '0'
    else:
        return jsonify({"error": "Aksi tidak valid. Gunakan 'ON' atau 'OFF'."}), 400

    mqtt.publish(TOPIC_RELAY, payload)
    print(f"📤 Perintah kontrol terkirim ke {TOPIC_RELAY}: {payload}")

    return jsonify({
        "message": f"Perintah '{action}' terkirim ke perangkat. Status akan diperbarui setelah konfirmasi dari perangkat."
    })

# Endpoint untuk mendapatkan status relay saat ini (dari DB untuk sinkronisasi UI)
@app.route('/api/relay-status', methods=['GET'])
def get_relay_status():
    conn = get_db_connection()
    if not conn:
        return jsonify({"error": "Gagal terhubung ke database"}), 500

    cursor = conn.cursor(dictionary=True)
    query = "SELECT status FROM relay_state WHERE id = 1"
    cursor.execute(query)
    
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    
    if row:
        return jsonify({"status": row['status']})
    else:
        return jsonify({"status": "OFF", "message": "Status default."}), 200

if __name__ == '__main__':
    print("Memastikan koneksi database...")
    if get_db_connection():
        print("Koneksi DB OK. Memulai server Flask.")
        # Jalankan Flask pada host 0.0.0.0 agar dapat diakses oleh IP LAN (192.168.138.60)
        app.run(host='0.0.0.0', port=5000, debug=True) 
    else:
        print("❗ Gagal menyambung ke database. Harap periksa kredensial DB Anda.")