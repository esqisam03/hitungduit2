import hashlib, os, secrets, sqlite3
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import streamlit as st

DB = os.environ.get("HITUNG_DUIT_DB", "hitung_duit.db")
KAT_KELUAR = ["Makan", "Transport", "Belanja", "Tagihan", "Kesehatan", "Hiburan", "Pendidikan", "Lainnya"]
KAT_MASUK = ["Gaji", "Bonus", "Usaha", "Hadiah", "Lainnya"]
REKENING = ["BCA", "Mandiri", "Seabank", "GoPay", "ShopeePay"]
KE_REKENING = ["BCA", "Mandiri", "Seabank", "GoPay", "ShopeePay"]

st.set_page_config(page_title="Htung Duit", page_icon="💰", layout="centered")


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, salt TEXT, pw TEXT);
        CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, user_id INT, name TEXT, initial INT DEFAULT 0,
            UNIQUE(user_id, name));
        CREATE TABLE IF NOT EXISTS tx(id INTEGER PRIMARY KEY, user_id INT, tgl TEXT, jenis TEXT, acc_id INT,
            to_acc_id INT, kategori TEXT, jumlah INT, catatan TEXT);
        CREATE TABLE IF NOT EXISTS debts(id INTEGER PRIMARY KEY, user_id INT, orang TEXT, jenis TEXT,
            jumlah INT, lunas INT DEFAULT 0, tgl TEXT);
        """)


def rp(n):
    return "Rp " + f"{int(n):,}".replace(",", ".")


def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def q(sql, args=()):
    with db() as c:
        return pd.read_sql_query(sql, c, params=args)


def run(sql, args=()):
    with db() as c:
        c.execute(sql, args)


def akun(uid):
    return q("""SELECT a.id, a.name, a.initial
        + COALESCE((SELECT SUM(CASE WHEN jenis='masuk' THEN jumlah ELSE -jumlah END) FROM tx WHERE acc_id=a.id),0)
        + COALESCE((SELECT SUM(jumlah) FROM tx WHERE to_acc_id=a.id AND jenis='transfer'),0) AS saldo
        FROM accounts a WHERE a.user_id=? ORDER BY a.name""", (uid,))


# ---------- Login ----------
def halaman_login():
    st.title("💰 rasik maul mirip monyet")
    t1, t2 = st.tabs(["Masuk", "Daftar"])
    with t1, st.form("login"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        if st.form_submit_button("Masuk", use_container_width=True):
            with db() as c:
                r = c.execute("SELECT * FROM users WHERE username=?", (u.strip().lower(),)).fetchone()
            if r and secrets.compare_digest(r["pw"], hash_pw(p, r["salt"])):
                # Tambahkan rekening bawaan yang belum ada untuk pengguna lama.
                with db() as c:
                    c.executemany(
                        "INSERT OR IGNORE INTO accounts(user_id,name,initial) VALUES(?,?,0)",
                        [(r["id"], nama) for nama in REKENING + KE_REKENING]
                    )
                st.session_state.uid, st.session_state.user = r["id"], r["username"]
                st.rerun()
            else:
                st.error("Username atau password salah.")
    with t2, st.form("daftar"):
        u = st.text_input("Username baru")
        p = st.text_input("Password (min. 6 karakter)", type="password")
        if st.form_submit_button("Buat akun", use_container_width=True):
            u = u.strip().lower()
            if not u or len(p) < 6:
                st.error("Username wajib diisi dan password minimal 6 karakter.")
            elif not q("SELECT 1 FROM users WHERE username=?", (u,)).empty:
                st.error("Username sudah dipakai.")
            else:
                salt = secrets.token_hex(16)
                with db() as c:
                    uid = c.execute("INSERT INTO users(username,salt,pw) VALUES(?,?,?)",
                                    (u, salt, hash_pw(p, salt))).lastrowid
                    c.executemany(
                        "INSERT OR IGNORE INTO accounts(user_id,name,initial) VALUES(?,?,0)",
                        [(uid, nama) for nama in REKENING + KE_REKENING]
                    )
                st.success("Akun dibuat. Silakan masuk di tab Masuk.")


# ---------- Halaman ----------
def dashboard(uid):
    ak = akun(uid)
    d = q("SELECT jenis, SUM(jumlah) t FROM debts WHERE user_id=? AND lunas=0 GROUP BY jenis", (uid,))
    piutang = int(d.loc[d.jenis == "piutang", "t"].sum())
    utang = int(d.loc[d.jenis == "utang", "t"].sum())
    total = int(ak.saldo.sum())
    st.metric("Kekayaan bersih", rp(total + piutang - utang))
    c1, c2, c3 = st.columns(3)
    c1.metric("Total saldo", rp(total))
    c2.metric("Piutang", rp(piutang))
    c3.metric("Utang", rp(utang))
    st.subheader("Saldo per rekening")
    st.dataframe(ak.rename(columns={"name": "Rekening", "saldo": "Saldo"})[["Rekening", "Saldo"]],
                 hide_index=True, use_container_width=True)
    bln = date.today().strftime("%Y-%m")
    m = q("SELECT jenis, SUM(jumlah) t FROM tx WHERE user_id=? AND tgl LIKE ? GROUP BY jenis", (uid, bln + "%"))
    masuk = int(m.loc[m.jenis == "masuk", "t"].sum())
    keluar = int(m.loc[m.jenis == "keluar", "t"].sum())
    st.subheader("Bulan ini")
    c1, c2 = st.columns(2)
    c1.metric("Pemasukan", rp(masuk))
    c2.metric("Pengeluaran", rp(keluar), delta=rp(masuk - keluar) + " sisa", delta_color="off")


def tambah(uid):
    ak = akun(uid)
    jenis = st.radio("Jenis", ["keluar", "masuk", "transfer"], horizontal=True)
    names = dict(zip(ak.name, ak.id))
    saldo = dict(zip(ak.id, ak.saldo))
    with st.form("tx", clear_on_submit=True):
        tgl = st.date_input("Tanggal", date.today())
        dari = st.selectbox("Dari rekening" if jenis == "transfer" else "Rekening", list(names))
        ke = st.selectbox("Ke rekening", list(names)) if jenis == "transfer" else None
        kat = "Transfer" if jenis == "transfer" else st.selectbox(
            "Kategori", KAT_KELUAR if jenis == "keluar" else KAT_MASUK)
        jml = st.number_input("Jumlah (Rp)", min_value=0, step=1000, format="%d")
        cat = st.text_input("Catatan (opsional)")
        if st.form_submit_button("Simpan", use_container_width=True):
            if jml <= 0:
                st.error("Jumlah harus lebih dari 0.")
            elif jenis != "masuk" and jml > saldo[names[dari]]:
                st.error(f"Saldo {dari} tidak cukup ({rp(saldo[names[dari]])}).")
            elif jenis == "transfer" and dari == ke:
                st.error("Rekening asal dan tujuan harus berbeda.")
            else:
                run("INSERT INTO tx(user_id,tgl,jenis,acc_id,to_acc_id,kategori,jumlah,catatan) VALUES(?,?,?,?,?,?,?,?)",
                    (uid, str(tgl), jenis, names[dari], names[ke] if ke else None, kat, int(jml), cat))
                st.success("Tersimpan ✅")


def riwayat(uid):
    df = q("""SELECT t.id, t.tgl, t.jenis, a.name rekening, b.name tujuan, t.kategori, t.jumlah, t.catatan
        FROM tx t JOIN accounts a ON a.id=t.acc_id LEFT JOIN accounts b ON b.id=t.to_acc_id
        WHERE t.user_id=? ORDER BY t.tgl DESC, t.id DESC LIMIT 500""", (uid,))
    if df.empty:
        st.info("Belum ada transaksi.")
        return
    f = st.multiselect("Filter jenis", ["masuk", "keluar", "transfer"], default=["masuk", "keluar", "transfer"])
    df = df[df.jenis.isin(f)]
    st.dataframe(df, hide_index=True, use_container_width=True)
    st.download_button("⬇️ Unduh CSV", df.to_csv(index=False).encode(), "riwayat.csv", "text/csv")
    with st.expander("Hapus transaksi"):
        tid = st.selectbox("ID transaksi", df.id.tolist())
        if st.button("Hapus"):
            run("DELETE FROM tx WHERE id=? AND user_id=?", (tid, uid))
            st.rerun()


def insight(uid):
    bulan = st.date_input("Pilih bulan", date.today()).strftime("%Y-%m")
    df = q("SELECT tgl, jenis, kategori, jumlah FROM tx WHERE user_id=? AND tgl LIKE ? AND jenis!='transfer'",
           (uid, bulan + "%"))
    if df.empty:
        st.info("Belum ada data di bulan ini.")
    else:
        arus = df.pivot_table(index="tgl", columns="jenis", values="jumlah", aggfunc="sum").fillna(0).reset_index()
        st.subheader("Arus kas harian")
        st.plotly_chart(px.bar(arus, x="tgl", y=[c for c in ["masuk", "keluar"] if c in arus]), use_container_width=True)
        k = df[df.jenis == "keluar"].groupby("kategori", as_index=False).jumlah.sum()
        if not k.empty:
            st.subheader("Porsi belanja per kategori")
            st.plotly_chart(px.pie(k, names="kategori", values="jumlah", hole=0.4), use_container_width=True)
    st.subheader("Tren pengeluaran 7 hari terakhir")
    awal = date.today() - timedelta(days=6)
    t = q("SELECT tgl, SUM(jumlah) jumlah FROM tx WHERE user_id=? AND jenis='keluar' AND tgl>=? GROUP BY tgl",
          (uid, str(awal)))
    hari = pd.DataFrame({"tgl": [str(awal + timedelta(days=i)) for i in range(7)]})
    t = hari.merge(t, on="tgl", how="left").fillna(0)
    st.plotly_chart(px.line(t, x="tgl", y="jumlah", markers=True), use_container_width=True)


def rekening_utang(uid):
    st.subheader("Rekening / dompet")
    st.dataframe(akun(uid).rename(columns={"name": "Rekening", "saldo": "Saldo"})[["Rekening", "Saldo"]],
                 hide_index=True, use_container_width=True)
    with st.form("rek", clear_on_submit=True):
        n = st.text_input("Nama rekening baru (mis. BCA, GoPay)")
        s = st.number_input("Saldo awal (Rp)", min_value=0, step=10000, format="%d")
        if st.form_submit_button("Tambah rekening"):
            if not n.strip():
                st.error("Nama wajib diisi.")
            elif not q("SELECT 1 FROM accounts WHERE user_id=? AND name=?", (uid, n.strip())).empty:
                st.error("Nama rekening sudah ada.")
            else:
                run("INSERT INTO accounts(user_id,name,initial) VALUES(?,?,?)", (uid, n.strip(), int(s)))
                st.rerun()
    st.subheader("Utang & piutang")
    with st.form("debt", clear_on_submit=True):
        o = st.text_input("Nama orang")
        j = st.radio("Jenis", ["piutang", "utang"], horizontal=True,
                     captions=["orang berutang ke saya", "saya berutang ke orang"])
        m = st.number_input("Jumlah (Rp)", min_value=0, step=10000, format="%d")
        if st.form_submit_button("Catat"):
            if o.strip() and m > 0:
                run("INSERT INTO debts(user_id,orang,jenis,jumlah,tgl) VALUES(?,?,?,?,?)",
                    (uid, o.strip(), j, int(m), str(date.today())))
                st.rerun()
            else:
                st.error("Isi nama dan jumlah.")
    for r in q("SELECT * FROM debts WHERE user_id=? AND lunas=0 ORDER BY tgl DESC", (uid,)).itertuples():
        a, b = st.columns([4, 1])
        a.write(f"**{r.orang}** · {r.jenis} · {rp(r.jumlah)} · {r.tgl}")
        if b.button("Lunas", key=f"d{r.id}"):
            run("UPDATE debts SET lunas=1 WHERE id=?", (r.id,))
            st.rerun()


# ---------- Main ----------
init()
if "uid" not in st.session_state:
    halaman_login()
    st.stop()

uid = st.session_state.uid
with st.sidebar:
    st.write(f"👤 **{st.session_state.user}**")
    menu = st.radio("Menu", ["Dashboard", "Tambah", "Riwayat", "Insight", "Rekening & Utang"])
    if os.path.exists(DB):
        with open(DB, "rb") as f:
            st.download_button("💾 Backup database", f.read(), "hitung_duit_backup.db")
    if st.button("Keluar"):
        st.session_state.clear()
        st.rerun()

{"Dashboard": dashboard, "Tambah": tambah, "Riwayat": riwayat, "Insight": insight,
 "Rekening & Utang": rekening_utang}[menu](uid)
