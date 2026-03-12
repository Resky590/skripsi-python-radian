from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
import pandas as pd
import mysql.connector
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler   # ===== TAMBAHAN UNTUK SIDANG =====
import os

app = Flask(__name__)
app.secret_key = 'radian_secret_key_2026'
app.config['UPLOAD_FOLDER'] = 'uploads'

if not os.path.exists('uploads'):
    os.makedirs('uploads')

# ================= DATABASE =================
def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password="",
        database="db_skripsi_radian"
    )

# ================= LOGIN =================
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True, buffered=True)
        cursor.execute(
            "SELECT * FROM users WHERE username=%s AND password=%s",
            (username, password)
        )
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user:
            session['logged_in'] = True
            session['user_id'] = user['id']
            session['username'] = user['username']
            return redirect(url_for('index'))
        else:
            flash("Username atau Password salah", "danger")

    return render_template('login.html')

# ================= DASHBOARD =================
@app.route('/')
def index():
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    cursor.execute("SELECT * FROM produk WHERE user_id=%s", (session['user_id'],))
    data = cursor.fetchall()
    cursor.close()
    conn.close()

    cluster_counts = {}
    centroids = []

    # BAGIAN INI SAYA PERBAIKI AGAR TIDAK ERROR SAAT DATA MASIH 1 ATAU 2
    if len(data) >= 3:
        df = pd.DataFrame(data)

        X = df[['stok_terjual', 'total_penjualan_rp']]

        # ===== TAMBAHAN UNTUK SIDANG (NORMALISASI) =====
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)

        kmeans = KMeans(n_clusters=3, random_state=42)
        df['cluster'] = kmeans.fit_predict(X_scaled)

        # ===== TAMBAHAN UNTUK SIDANG (CENTROID) =====
        centroids = scaler.inverse_transform(kmeans.cluster_centers_)

        cluster_means = df.groupby('cluster')['stok_terjual'].mean().sort_values()
        mapping = {
            cluster_means.index[0]: 'RENDAH',
            cluster_means.index[1]: 'SEDANG',
            cluster_means.index[2]: 'TINGGI'
        }

        df['status'] = df['cluster'].map(mapping)
        df = df.sort_values(by='status', ascending=False)

        # ===== TAMBAHAN UNTUK SIDANG (JUMLAH CLUSTER) =====
        cluster_counts = df['status'].value_counts().to_dict()

        data = df.to_dict(orient='records')
    
    elif len(data) > 0:
        # Jika data kurang dari 3, tampilkan data apa adanya tanpa cluster dulu
        for item in data:
            item['status'] = 'BELUM DIPROSES'
            item['cluster'] = '-'
        
    return render_template(
        'index.html',
        produk=data,
        cluster_counts=cluster_counts,
        centroids=centroids
    )

# ================= TAMBAH DATA =================
@app.route('/add', methods=['POST'])
def add_data():
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    # Kita tambahkan harga_asli dan diskon agar sesuai dengan tabel baru
    cursor.execute("""
        INSERT INTO produk 
        (nama_mitra, nama_produk, harga_asli, diskon, stok_terjual, total_penjualan_rp, user_id) 
        VALUES (%s,%s,%s,%s,%s,%s,%s)
    """, (
        request.form['nama_mitra'],
        request.form['nama_produk'],
        request.form.get('harga_asli', 0), 
        request.form.get('diskon', 0),     
        request.form['stok_terjual'],
        request.form['total_penjualan_rp'],
        session['user_id']
    ))

    conn.commit()
    cursor.close()
    conn.close()

    flash("Data berhasil ditambahkan!", "success")
    return redirect(url_for('index'))

# ================= UPLOAD EXCEL =================
@app.route('/upload', methods=['POST'])
def upload_file():
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    file = request.files.get('file')

    if file:
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
        file.save(filepath)

        # 1. Baca file excel
        df = pd.read_excel(filepath)

        # 2. Bersihkan nama kolom agar pas dengan kodingan
        df.columns = df.columns.str.strip().str.lower()

        # 3. PROSES TOTALIN OTOMATIS (GROUPBY)
        # SAYA TAMBAHKAN 'nama mitra' DI SINI
        df_grouped = df.groupby(['nama mitra', 'nama barang', 'harga'], as_index=False).agg({
            'qty': 'sum',
            'diskon': 'sum',
            'total': 'sum'
        })

        conn = get_db_connection()
        cursor = conn.cursor()

        # 4. Masukkan ke database
        for index, row in df_grouped.iterrows():
            nama_produk = str(row['nama barang']).upper().strip()
            nama_mitra = str(row['nama mitra']).upper().strip() # Mengambil nama mitra dari excel
            
            if "TOTAL" in nama_produk or nama_produk == "NAN" or nama_produk == "":
                continue

            cursor.execute("""
                INSERT INTO produk 
                (nama_mitra, nama_produk, harga_asli, diskon, stok_terjual, total_penjualan_rp, user_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                nama_mitra,  # SEKARANG SUDAH DINAMIS (BISA WATSONS/GUARDIAN)
                nama_produk, 
                row['harga'], 
                row['diskon'],
                row['qty'], 
                row['total'], 
                session['user_id']
            ))

        conn.commit()
        cursor.close()
        conn.close()

        flash("Data Berhasil Digabungkan dan Diupload!", "success")

    return redirect(url_for('index'))

# ================= DOWNLOAD =================
@app.route('/download')
def download_file():
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    # 1. Mengambil data (termasuk kolom harga dan diskon agar lengkap)
    query = "SELECT id, nama_mitra, nama_produk, harga_asli, diskon, stok_terjual, total_penjualan_rp FROM produk WHERE user_id=%s"
    df = pd.read_sql(query, conn, params=(session['user_id'],))
    conn.close()

    if len(df) >= 3:
        X = df[['stok_terjual', 'total_penjualan_rp']]
        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)
        kmeans = KMeans(n_clusters=3, random_state=42)
        df['cluster'] = kmeans.fit_predict(X_scaled)
        
        cluster_means = df.groupby('cluster')['stok_terjual'].mean().sort_values()
        mapping = {
            cluster_means.index[0]: 'RENDAH',
            cluster_means.index[1]: 'SEDANG',
            cluster_means.index[2]: 'TINGGI'
        }
        df['Status Cluster'] = df['cluster'].map(mapping)
        df = df.sort_values(by='Status Cluster', ascending=False)
        df = df.drop(columns=['cluster'])

    # 2. Buang kolom 'id' agar tidak muncul di Excel
    kolom_pilihan = [c for c in df.columns if c not in ['id', 'user_id']]
    df_export = df[kolom_pilihan]

    # 3. Simpan ke Excel dengan Engine XlsxWriter
    path = "hasil_kmeans_radian.xlsx"
    writer = pd.ExcelWriter(path, engine='xlsxwriter')
    df_export.to_excel(writer, index=False, sheet_name='Hasil Cluster')

    # --- BAGIAN MENGATUR TAMPILAN (WARNA & LEBAR) ---
    workbook  = writer.book
    worksheet = writer.sheets['Hasil Cluster']

    # Definisi Format Warna
    fmt_tinggi = workbook.add_format({'bg_color': "#17D910", 'font_color': "#009C51", 'border': 1}) # hijau
    fmt_sedang = workbook.add_format({'bg_color': '#FFEB9C', 'font_color': '#9C6500', 'border': 1}) # Kuning
    fmt_rendah = workbook.add_format({'bg_color': "#F80909", 'font_color': "#B41E0E", 'border': 1}) # merah

    # A. Atur Lebar Kolom Otomatis (Supaya tidak berdempetan)
    for i, col in enumerate(df_export.columns):
        # Cari teks paling panjang di setiap kolom
        max_len = max(df_export[col].astype(str).map(len).max(), len(col)) + 4
        worksheet.set_column(i, i, max_len)

    # B. Warnai baris berdasarkan Status Cluster
    for row_num in range(1, len(df_export) + 1):
        status = df_export.iloc[row_num-1]['Status Cluster']
        
        if status == 'TINGGI':
            current_fmt = fmt_tinggi
        elif status == 'SEDANG':
            current_fmt = fmt_sedang
        else:
            current_fmt = fmt_rendah
            
        # Terapkan warna ke baris tersebut
        worksheet.set_row(row_num, None, current_fmt)

    writer.close()
    
    return send_file(path, as_attachment=True)

# ================= TAMBAHAN EDIT =================
@app.route('/edit/<int:id>')
def edit_data(id):
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True, buffered=True)
    cursor.execute("SELECT * FROM produk WHERE id=%s AND user_id=%s", (id, session['user_id']))
    data = cursor.fetchone()
    cursor.close()
    conn.close()

    return render_template('edit.html', data=data)

@app.route('/update/<int:id>', methods=['POST'])
def update_data(id):
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE produk 
        SET nama_mitra=%s,
            nama_produk=%s,
            stok_terjual=%s,
            total_penjualan_rp=%s
        WHERE id=%s AND user_id=%s
    """, (
        request.form['nama_mitra'],
        request.form['nama_produk'],
        request.form['stok_terjual'],
        request.form['total_penjualan_rp'],
        id,
        session['user_id']
    ))

    conn.commit()
    cursor.close()
    conn.close()

    flash("Data berhasil diupdate!", "info")
    return redirect(url_for('index'))

# ================= DELETE =================
@app.route('/delete/<int:id>')
def delete_data(id):
    if not session.get('logged_in'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        "DELETE FROM produk WHERE id=%s AND user_id=%s",
        (id, session['user_id'])
    )

    conn.commit()
    cursor.close()
    conn.close()

    flash("Data berhasil dihapus!", "danger")
    return redirect(url_for('index'))

# ================= LOGOUT (DIBERSIHKAN) =================
@app.route('/logout')
def logout():
    # Cek siapa yang logout
    user_id = session.get('user_id')
    
    if user_id:
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            
            # Hapus semua data di tabel produk yang punya user_id tersebut
            cursor.execute("DELETE FROM produk WHERE user_id = %s", (user_id,))
            
            conn.commit()
            print(f"DEBUG: Data untuk user {user_id} berhasil dihapus dari database.")
            
            cursor.close()
            conn.close()
        except Exception as e:
            print(f"ERROR saat hapus data: {e}")

    # Bersihkan semua session (biar benar-benar keluar)
    session.clear()
    flash("Sesi berakhir dan data sementara telah dibersihkan.", "info")
    return redirect(url_for('login'))

# ================= RUN =================
if __name__ == '__main__':
    app.run(debug=True)