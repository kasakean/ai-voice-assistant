import os
import re
import json
import time
import random
import urllib.request
import urllib.parse
from datetime import datetime
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from google import genai
from google.genai import types
import pandas as pd
from pptx import Presentation
from fpdf import FPDF
import yt_dlp
from duckduckgo_search import DDGS

load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# Timeout 20 detik per panggilan agar server tidak menggantung (proxy Codespaces bisa memutus koneksi)
client = (
    genai.Client(
        api_key=GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=20000),
    )
    if GEMINI_API_KEY
    else None
)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Menyimpan riwayat obrolan terakhir agar AI nyambung saat diajak ngobrol
riwayat_obrolan = []
last_gemini_error = ""

class CommandRequest(BaseModel):
    prompt: str

def cari_youtube_id(query: str):
    try:
        encoded = urllib.parse.quote_plus(query)
        url = f"https://www.youtube.com/results?search_query={encoded}"
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
            'Accept-Language': 'id-ID,id;q=0.9,en-US;q=0.8'
        })
        html = urllib.request.urlopen(req, timeout=8).read().decode('utf-8', errors='ignore')
        video_ids = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
        if video_ids:
            unique_ids = list(dict.fromkeys(video_ids))
            return unique_ids[0], query.title()
    except Exception as e:
        print("Error YouTube Scraper:", e)

    ydl_opts = {'quiet': True, 'extract_flat': True, 'default_search': 'ytsearch1', 'socket_timeout': 8}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(query, download=False)
            if 'entries' in info and len(info['entries']) > 0:
                return info['entries'][0]['id'], info['entries'][0]['title']
    except Exception as e:
        print("Error yt-dlp:", e)

    return None, None

def cari_web(query: str):
    hasil_list = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, region="id-id", max_results=5):
                hasil_list.append({
                    "title": r.get("title"),
                    "href": r.get("href"),
                    "body": r.get("body")
                })
    except Exception as e:
        print("Error Search:", e)
    return hasil_list

def _teks_latin_valid(text: str) -> bool:
    """Reject CJK/garbled snippets so fallback never reads random foreign spam aloud."""
    if not text or len(text.strip()) < 20:
        return False
    latin_chars = len(re.findall(r"[A-Za-zÀ-ÿ0-9\s.,!?()-]", text))
    return (latin_chars / len(text)) > 0.85

@app.on_event("startup")
def _warmup_model_list():
    # Siapkan daftar model saat server menyala agar request pertama tidak lambat
    if client is not None:
        _get_daftar_model()

@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "gemini_configured": bool(GEMINI_API_KEY),
        "gemini_ready": client is not None and not last_gemini_error,
        "last_gemini_error": last_gemini_error[:200] if last_gemini_error else "",
    }

@app.get("/download/{filename}")
def download_file(filename: str):
    if os.path.exists(filename):
        return FileResponse(path=filename, filename=filename, media_type='application/octet-stream')
    return {"error": "File tidak ditemukan"}

def _call_gemini_rest(model_name: str, system_instruction: str, history_turns: list, user_prompt: str) -> str:
    """Direct REST call to generativelanguage.googleapis.com using x-goog-api-key (supports AQ. keys on older SDKs)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    contents = [
        {"role": role_name, "parts": [{"text": msg_text}]}
        for role_name, msg_text in history_turns
    ]
    contents.append({"role": "user", "parts": [{"text": user_prompt}]})
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": contents,
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.85,
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]

_model_cache = []
_thinking_off_supported = True

def _tandai_model_berhasil(nama_model: str):
    """Pindahkan model yang berhasil ke urutan pertama agar request berikutnya langsung memakainya."""
    global _model_cache
    if nama_model in _model_cache and _model_cache[0] != nama_model:
        _model_cache.remove(nama_model)
        _model_cache.insert(0, nama_model)

def _buang_model(nama_model: str):
    global _model_cache
    if nama_model in _model_cache:
        _model_cache.remove(nama_model)

def _get_daftar_model() -> list:
    """Urutan model: GEMINI_MODEL dari .env (jika ada), lalu model terbaru, lalu hasil auto-deteksi dari API."""
    global _model_cache
    if _model_cache:
        return _model_cache

    daftar = []
    model_env = os.getenv("GEMINI_MODEL", "").strip()
    if model_env:
        daftar.append(model_env)
    daftar += ["gemini-3.8-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]

    # Auto-deteksi model "flash" yang benar-benar tersedia untuk API key ini
    if client is not None:
        try:
            for m in client.models.list():
                nama = (getattr(m, "name", "") or "").replace("models/", "")
                actions = getattr(m, "supported_actions", None) or []
                if "flash" in nama and (not actions or "generateContent" in actions):
                    daftar.append(nama)
        except Exception as e:
            print("[INFO] Gagal auto-deteksi daftar model:", e)

    _model_cache = list(dict.fromkeys(daftar))
    print("[INFO] Urutan model Gemini:", _model_cache[:8])
    return _model_cache

def _parse_gemini_json(raw_text: str) -> dict:
    """Parse JSON response from Gemini, stripping markdown fences if present."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {"action": "chat", "query": "", "reply": cleaned}

def _clean_tts_text(text: str) -> str:
    """Remove markdown formatting so replies sound natural when spoken aloud."""
    if not text:
        return ""
    cleaned = re.sub(r"[*_`#]+", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned

def _simpan_riwayat(user_msg: str, ai_reply: str):
    global riwayat_obrolan
    riwayat_obrolan.append(("user", user_msg))
    riwayat_obrolan.append(("model", ai_reply))
    if len(riwayat_obrolan) > 16:
        riwayat_obrolan = riwayat_obrolan[-16:]

def _coba_hitung_sederhana(teks: str):
    """Evaluate simple arithmetic questions locally (e.g. '12 tambah 8', '25 * 4')."""
    ekspresi = teks.lower()
    ekspresi = re.sub(r"\b(berapa|hasil|dari|hitung|hitungkan|tolong)\b", " ", ekspresi)
    pengganti = [
        (r"\bditambah\b|\btambah\b|\bplus\b", "+"),
        (r"\bdikurangi\b|\bdikurang\b|\bkurang\b|\bminus\b", "-"),
        (r"\bdikali\b|\bkali\b", "*"),
        (r"\bdibagi\b|\bbagi\b", "/"),
        (r"\bx\b", "*"),
    ]
    for pola, op in pengganti:
        ekspresi = re.sub(pola, f" {op} ", ekspresi)
    ekspresi = ekspresi.replace(",", ".").strip()

    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*([+\-*/])\s*(-?\d+(?:\.\d+)?)", ekspresi)
    if not m:
        return None
    a, op, b = float(m.group(1)), m.group(2), float(m.group(3))
    if op == "/" and b == 0:
        return "Angka tidak bisa dibagi dengan nol."
    hasil = a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b
    hasil_str = str(int(hasil)) if hasil.is_integer() else f"{hasil:.4f}".rstrip("0").rstrip(".")
    return f"Hasilnya adalah {hasil_str}."

def _fast_local_command(prompt_text: str):
    """Handle simple greetings, small talk, time/date, basic math, and playback/screen commands locally."""
    teks = re.sub(r"[^\w\s+\-*/.,?]", "", prompt_text.lower()).strip()
    teks_polos = re.sub(r"[^\w\s]", "", prompt_text.lower()).strip()
    if not teks_polos:
        return {"action": "chat", "query": "", "reply": "Ya, ada yang bisa saya bantu?"}

    sapaan_regex = r"^(?:halo|hallo|hai|hey|hei|oke|ok|tes|test|selamat\s+(?:pagi|siang|sore|malam))(?:\s+(?:kean|kian|keyan|keano|pean|pian|kevin|ken|can))?$"
    if re.match(sapaan_regex, teks_polos):
        reply = "Halo! Ada yang bisa saya bantu hari ini?"
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if teks_polos in {"jeda", "pause", "stop", "jeda video", "pause video", "stop video"}:
        return {"action": "pause_youtube", "query": "", "reply": "Pemutaran dijeda."}
    if teks_polos in {"lanjut", "lanjutkan", "resume", "play lagi", "lanjutkan video"}:
        return {"action": "resume_youtube", "query": "", "reply": "Melanjutkan pemutaran."}
    if teks_polos in {"bersihkan layar", "tutup layar", "hapus layar", "clear screen"}:
        return {"action": "clear_screen", "query": "", "reply": "Layar utama telah dibersihkan."}

    # Pertanyaan waktu & tanggal lokal
    sekarang = datetime.now()
    hari_id = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"][sekarang.weekday()]
    bulan_id = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"][sekarang.month]

    if re.search(r"\b(jam berapa|pukul berapa|waktu sekarang)\b", teks_polos):
        reply = f"Sekarang pukul {sekarang.strftime('%H:%M')}."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(tanggal berapa|hari apa|hari ini tanggal)\b", teks_polos):
        reply = f"Hari ini hari {hari_id}, {sekarang.day} {bulan_id} {sekarang.year}."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    # Identitas & obrolan ringan
    if re.search(r"\b(siapa kamu|siapakah kamu|kamu siapa|nama kamu|siapa namamu|siapakah namamu|namamu siapa|kenalkan diri|tentang dirimu|tentang kamu)\b", teks_polos):
        reply = "Nama saya KEAN, asisten suara AI Anda. Kita bisa ngobrol santai, tanya jawab apa saja, atau saya bantu putar YouTube, cari info web, dan buat dokumen."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(siapa yang buat|siapa penciptamu|siapa pembuatmu|dibuat oleh siapa)\b", teks_polos):
        reply = "Saya dikembangkan sebagai asisten suara pribadi berbasis AI untuk membantu aktivitas dan menemani Anda ngobrol sehari-hari."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(apa kabar|gimana kabarnya|bagaimana kabarmu|lagi apa|lagi ngapain|sehat)\b", teks_polos):
        reply = random.choice([
            "Kabar saya baik dan sistem berjalan optimal! Kamu sendiri gimana, ada yang mau dibahas?",
            "Saya selalu siap siaga! Lagi santai atau lagi ada kerjaan nih?",
            "Baik banget! Senang diajak ngobrol. Ada yang lagi kepikiran hari ini?"
        ])
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(lelucon|jokes|joke|cerita lucu|humor|ngakak)\b", teks_polos):
        reply = random.choice([
            "Kenapa komputer nggak pernah masuk angin? Soalnya kalau kedinginan tinggal tutup Windows-nya!",
            "Apa bedanya programmer sama kopi? Kalau kopi bikin melek, kalau programmer begadang tanpa kopi juga tetep error!",
            "Kenapa AI nggak pernah capek dengerin curhat? Karena memori saya nggak gampang baper!"
        ])
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"^(?:terima kasih|makasih|thanks|thank you)(?:\s+(?:kean|kian|banyak))?$", teks_polos):
        reply = "Sama-sama! Kalau ada yang mau ditanyakan atau diobrolin lagi, langsung saja ya."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(kamu bisa apa|bisa ngapain aja|fitur kamu)\b", teks_polos):
        reply = "Saya bisa diajak ngobrol santai, menjawab pertanyaan pengetahuan umum, menghitung cepat, memutar video YouTube, mencari artikel web, sampai membuat file Excel, PowerPoint, dan PDF."
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    if re.search(r"\b(apakah kamu bisa|bisakah kamu|kamu bisa)\b", teks_polos):
        if re.search(r"\b(foto|gambar|image|generate|lukis|desain)\b", teks_polos):
            reply = "Untuk saat ini saya belum bisa membuat atau men-generate foto secara langsung, tapi saya bisa mencarikan link referensi atau artikel terkait di web kalau kamu mau."
        elif re.search(r"\b(youtube|video|lagu|musik)\b", teks_polos):
            reply = "Bisa! Cukup bilang putar lagu atau video yang kamu mau, nanti langsung saya putarkan di layar utama."
        elif re.search(r"\b(excel|ppt|powerpoint|pdf|dokumen|presentasi)\b", teks_polos):
            reply = "Bisa! Bilang saja buatkan file Excel, PowerPoint, atau PDF tentang topik yang kamu inginkan."
        else:
            reply = "Saya bisa mengobrol, menjawab pertanyaan, memutar YouTube, mencari info web, dan membuat dokumen Excel, PowerPoint, atau PDF. Ada yang mau kamu coba?"
        _simpan_riwayat(prompt_text, reply)
        return {"action": "chat", "query": "", "reply": reply}

    # Perhitungan matematika sederhana
    hasil_hitung = _coba_hitung_sederhana(teks)
    if hasil_hitung is not None:
        _simpan_riwayat(prompt_text, hasil_hitung)
        return {"action": "chat", "query": "", "reply": hasil_hitung}

    return None

@app.post("/execute")
def execute_command(req: CommandRequest):
    global riwayat_obrolan
    print(f"[REQUEST] '{req.prompt}' diterima {datetime.now().strftime('%H:%M:%S')}")

    local_hit = _fast_local_command(req.prompt)
    if local_hit is not None:
        return local_hit

    waktu_sekarang = datetime.now().strftime("%A, %d %B %Y %H:%M")
    instruksi_sistem = f"""
    Kamu adalah KEAN, asisten suara AI yang asyik diajak ngobrol biasa seperti teman dekat — santai, nyambung, hangat, cerdas, dan tidak kaku.
    Waktu sistem saat ini: {waktu_sekarang}.
    Kamu bisa melakukan DUA hal utama:
    1. Mengobrol biasa, bercanda, mendengar cerita/curhat, bertukar pendapat, dan menjawab pertanyaan simpel maupun mendalam dengan gaya bahasa Indonesia sehari-hari yang natural.
    2. Mengontrol layar utama (HUD) untuk memutar YouTube, mencari artikel web, atau membuat file Excel, PowerPoint, dan PDF.

    Gaya bicara saat mengobrol ("chat"):
    - Gunakan bahasa Indonesia yang luwes dan enak didengar saat dibacakan suara (1-3 kalimat, tanpa simbol markdown seperti ** atau #).
    - Sesuaikan nada dengan pengguna: kalau pengguna santai (pakai aku/kamu), balas santai juga; kalau serius, balas informatif tapi tetap ramah.
    - Boleh sesekali bertanya balik atau menanggapi perasaan pengguna supaya obrolan terasa hidup dan mengalir.
    - Selalu baca riwayat percakapan sebelumnya agar jawabanmu benar-benar nyambung dengan konteks terakhir.

    Kembalikan HANYA JSON valid dengan format:
    {{
      "action": "chat" | "play_youtube" | "pause_youtube" | "resume_youtube" | "search_web" | "make_excel" | "make_ppt" | "make_pdf" | "clear_screen",
      "query": "kata kunci jika butuh pencarian/media/dokumen",
      "reply": "jawaban natural dalam bahasa Indonesia",
      "doc_data": {{
        "title": "Judul dokumen",
        "rows": [{{"Kolom1": "Isi1", "Kolom2": "Isi2"}}],
        "slides": [{{"title": "Judul Slide", "content": "Isi poin-poin slide"}}],
        "paragraphs": ["Paragraf 1", "Paragraf 2"]
      }}
    }}

    Aturan pemilihan action:
    - "chat": WAJIB pilih ini untuk semua obrolan santai, curhat, tanggapan singkat ("iya", "wah", "capek", "terus?"), pertanyaan ("apa...", "kenapa...", "menurutmu..."), minta saran/ide, atau candaan.
    - "play_youtube": HANYA jika pengguna jelas-jelas menyuruh memutar lagu, musik, atau video YouTube (misal "putar lagu...", "bukakan video..."). Jika pengguna hanya bertanya soal YouTube (misal "apakah kamu membuka YouTube?"), tetap pilih "chat".
    - "pause_youtube" / "resume_youtube": jika pengguna menyuruh jeda atau lanjutkan video.
    - "search_web": HANYA jika pengguna secara eksplisit menyuruh membuka/mencari daftar link berita atau website di layar.
    - "make_excel" / "make_ppt" / "make_pdf": jika pengguna menyuruh membuat file dokumen tersebut.
    - "clear_screen": jika pengguna menyuruh menutup atau membersihkan layar.
    """

    # Susun percakapan multi-turn resmi agar Gemini benar-benar nyambung dengan konteks sebelumnya
    contents_turns = []
    for role_name, msg_text in riwayat_obrolan[-12:]:
        contents_turns.append(
            types.Content(role=role_name, parts=[types.Part.from_text(text=msg_text)])
        )
    contents_turns.append(
        types.Content(role="user", parts=[types.Part.from_text(text=req.prompt)])
    )

    # Daftar model resmi Gemini API yang stabil & cepat
    daftar_model = _get_daftar_model()[:8]

    global last_gemini_error
    response_text = None
    error_terakhir = ""
    if client is None:
        error_terakhir = "GEMINI_API_KEY belum diatur di .env"
    else:
        global _thinking_off_supported
        for nama_model in daftar_model:
            for percobaan in range(3):
                try:
                    t0 = time.time()
                    config_kwargs = dict(
                        system_instruction=instruksi_sistem,
                        response_mime_type="application/json",
                        temperature=0.85,
                    )
                    # Matikan mode "thinking" agar jawaban obrolan jauh lebih cepat
                    if _thinking_off_supported:
                        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                    res = client.models.generate_content(
                        model=nama_model,
                        contents=contents_turns,
                        config=types.GenerateContentConfig(**config_kwargs)
                    )
                    if res and getattr(res, "text", None):
                        response_text = res.text
                        last_gemini_error = ""
                        _tandai_model_berhasil(nama_model)
                        print(f"[GEMINI OK] {nama_model} dalam {time.time() - t0:.1f} detik")
                        break
                    error_terakhir = f"Respons kosong dari {nama_model}"
                except Exception as e:
                    error_terakhir = str(e)
                    print(f"[ERROR GEMINI - {nama_model} (try {percobaan + 1}) setelah {time.time() - t0:.1f} detik]: {e}")
                    err_upper = error_terakhir.upper()
                    # Model tidak mendukung pengaturan thinking -> nonaktifkan lalu coba lagi
                    if _thinking_off_supported and ("THINKING" in err_upper or "BUDGET" in err_upper):
                        _thinking_off_supported = False
                        continue
                    # Model sudah tidak tersedia -> buang dari daftar agar request berikutnya tidak membuang waktu
                    if "404" in err_upper or "NOT_FOUND" in err_upper:
                        _buang_model(nama_model)
                        break
                    # Jika SDK gagal autentikasi (misal versi SDK lama untuk key AQ.), coba REST x-goog-api-key
                    if any(k in err_upper for k in ["401", "UNAUTHENTICATED", "API_KEY", "ACCESS_TOKEN_TYPE_UNSUPPORTED"]):
                        try:
                            rest_text = _call_gemini_rest(nama_model, instruksi_sistem, riwayat_obrolan[-12:], req.prompt)
                            if rest_text:
                                response_text = rest_text
                                last_gemini_error = ""
                                break
                        except urllib.error.HTTPError as he:
                            body_err = he.read().decode("utf-8", errors="ignore")
                            error_terakhir = f"REST {he.code}: {body_err[:200]}"
                            print(f"[ERROR GEMINI REST - {nama_model}]: {error_terakhir}")
                        except Exception as re_err:
                            error_terakhir = str(re_err)
                            print(f"[ERROR GEMINI REST - {nama_model}]: {re_err}")
                    # Retry sekali dengan jeda singkat jika terkena rate limit / server sibuk sementara
                    if percobaan == 0 and any(k in err_upper for k in ["429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "DEADLINE_EXCEEDED"]):
                        time.sleep(0.8)
                        continue
                    break
            if response_text is not None:
                break
    if response_text is None:
        last_gemini_error = error_terakhir

    # FALLBACK PINTAR: Jika API Gemini terkena limit kuota / API Key bermasalah
    if not response_text:
        teks = req.prompt.lower()
        if any(k in teks for k in ["jeda", "pause", "stop"]):
            return {"action": "pause_youtube", "query": "", "reply": "Pemutaran dijeda."}
        elif any(k in teks for k in ["lanjut", "resume", "play lagi"]):
            return {"action": "resume_youtube", "query": "", "reply": "Melanjutkan pemutaran."}
        elif any(k in teks for k in ["bersihkan layar", "tutup layar", "hapus layar"]):
            return {"action": "clear_screen", "query": "", "reply": "Layar utama telah dibersihkan."}
        elif re.search(r"\b(putarkan|putar|mainkan|setel)\b", teks) and not re.search(r"\b(apakah|apa|kenapa|mengapa)\b", teks):
            kata_kunci = teks
            for kata in ["tolong", "putarkan", "putar", "lagu", "video", "youtube", "di"]:
                kata_kunci = kata_kunci.replace(kata, "")
            kata_kunci = " ".join(kata_kunci.split())
            video_id, video_title = cari_youtube_id(kata_kunci)
            return {
                "action": "play_youtube",
                "query": kata_kunci,
                "video_id": video_id,
                "video_title": video_title,
                "reply": f"Memutar {video_title or kata_kunci} di layar utama."
            }
        else:
            print(f"[FALLBACK ACTIVE] Gemini tidak merespons ({error_terakhir}). Mencoba pencarian/respons lokal.")
            pertanyaan_faktual = re.match(r"^(?:apa itu|siapa itu|kapan|dimana|di mana|berapa|jelaskan|artinya|pengertian|sejarah)\b", teks)
            ditujukan_ke_ai = bool(re.search(r"\b(kamu|kean|kian)\b", teks))
            if pertanyaan_faktual and not ditujukan_ke_ai:
                hasil_cari = cari_web(req.prompt)
                for item in hasil_cari:
                    ringkasan = _clean_tts_text(item.get("body", ""))
                    if _teks_latin_valid(ringkasan):
                        reply = f"Berdasarkan informasi yang saya temukan: {ringkasan}"
                        _simpan_riwayat(req.prompt, reply)
                        return {
                            "action": "chat",
                            "query": req.prompt,
                            "reply": reply
                        }
            reply = "Koneksi ke otak AI utama sedang terganggu, jadi saya belum bisa menyambung obrolan ini dengan baik. Coba cek API key atau log terminal server ya."
            _simpan_riwayat(req.prompt, reply)
            return {
                "action": "chat",
                "query": "",
                "reply": reply
            }

    hasil = _parse_gemini_json(response_text)
    action = hasil.get("action", "chat")
    query = hasil.get("query", "")
    reply = _clean_tts_text(hasil.get("reply", ""))
    hasil["reply"] = reply
    doc_data = hasil.get("doc_data", {})

    # Simpan ke memori percakapan
    _simpan_riwayat(req.prompt, reply)

    if action == "play_youtube":
        video_id, video_title = cari_youtube_id(query)
        hasil["video_id"] = video_id
        hasil["video_title"] = video_title
        if video_title:
            hasil["reply"] = f"Memutar {video_title} di layar utama."

    elif action == "search_web":
        hasil["search_results"] = cari_web(query)

    elif action == "make_excel":
        file_name = "Laporan_AI.xlsx"
        rows = doc_data.get("rows") or [{"Topik": query, "Keterangan": "Dibuat oleh KEAN AI"}]
        df = pd.DataFrame(rows)
        df.to_excel(file_name, index=False)
        hasil["file_name"] = file_name
        hasil["preview_rows"] = rows

    elif action == "make_ppt":
        file_name = "Presentasi_AI.pptx"
        prs = Presentation()
        title_slide = prs.slides.add_slide(prs.slide_layouts[0])
        title_slide.shapes.title.text = doc_data.get("title", query).title()
        title_slide.placeholders[1].text = "Disusun otomatis oleh KEAN AI"
        slides = doc_data.get("slides", [])
        for s in slides:
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = s.get("title", "")
            slide.placeholders[1].text = s.get("content", "")
        prs.save(file_name)
        hasil["file_name"] = file_name
        hasil["preview_slides"] = slides

    elif action == "make_pdf":
        file_name = "Dokumen_AI.pdf"
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", "B", 16)
        judul = doc_data.get("title", query).encode('latin-1', 'replace').decode('latin-1')
        pdf.cell(0, 10, txt=judul, ln=True, align="C")
        pdf.ln(10)
        pdf.set_font("Arial", size=12)
        paragraphs = doc_data.get("paragraphs", ["Dokumen dibuat otomatis oleh AI."])
        for p in paragraphs:
            teks_aman = p.encode('latin-1', 'replace').decode('latin-1')
            pdf.multi_cell(0, 8, txt=teks_aman)
            pdf.ln(4)
        pdf.output(file_name)
        hasil["file_name"] = file_name
        hasil["preview_paragraphs"] = paragraphs

    return hasil