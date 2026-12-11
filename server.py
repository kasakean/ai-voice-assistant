import os
import re
import json
import urllib.request
import urllib.parse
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
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class CommandRequest(BaseModel):
    prompt: str

def cari_youtube_id(query: str):
    # Metode 1: Ambil langsung videoId dari halaman hasil pencarian YouTube (cepat & anti-blokir)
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
            # Hilangkan duplikat dengan tetap menjaga urutan teratas
            unique_ids = list(dict.fromkeys(video_ids))
            return unique_ids[0], query.title()
    except Exception as e:
        print("Error YouTube Scraper:", e)

    # Metode 2: Fallback yt-dlp
    ydl_opts = {'quiet': True, 'extract_flat': True, 'default_search': 'ytsearch1'}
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
            for r in ddgs.text(query, max_results=5):
                hasil_list.append({
                    "title": r.get("title"),
                    "href": r.get("href"),
                    "body": r.get("body")
                })
    except Exception as e:
        print("Error Search:", e)
    return hasil_list

@app.get("/download/{filename}")
def download_file(filename: str):
    if os.path.exists(filename):
        return FileResponse(path=filename, filename=filename, media_type='application/octet-stream')
    return {"error": "File tidak ditemukan"}

@app.post("/execute")
def execute_command(req: CommandRequest):
    instruksi_sistem = """
    Kamu adalah KEAN, asisten AI pintar bergaya futuristik yang mengontrol layar utama (HUD viewport).
    Analisis perintah pengguna dan kembalikan HANYA JSON valid:
    {
      "action": "play_youtube" | "pause_youtube" | "resume_youtube" | "search_web" | "make_excel" | "make_ppt" | "make_pdf" | "clear_screen" | "chat",
      "query": "kata kunci pencarian atau topik dokumen",
      "reply": "kalimat balasan singkat, cerdas, elegan, dan natural dalam bahasa Indonesia untuk diucapkan ke pengguna",
      "doc_data": {
        "title": "Judul dokumen",
        "rows": [{"Kolom1": "Isi1", "Kolom2": "Isi2"}],
        "slides": [{"title": "Judul Slide", "content": "Isi poin-poin slide"}],
        "paragraphs": ["Paragraf 1", "Paragraf 2"]
      }
    }

    Aturan:
    - "play_youtube": jika pengguna ingin memutar lagu, musik, cover lagu, podcast, atau video YouTube apapun.
    - "pause_youtube": jika pengguna menyuruh jeda, pause, atau stop sementara video yang sedang diputar di layar.
    - "resume_youtube": jika pengguna menyuruh lanjutkan atau play lagi video yang sedang dijeda.
    - "search_web": jika pengguna ingin mencari informasi, berita, tutorial, atau browsing sesuatu di layar.
    - "clear_screen": jika pengguna menyuruh menutup atau membersihkan layar utama.
    - "make_excel" / "make_ppt" / "make_pdf": jika pengguna meminta pembuatan dokumen tersebut, isi doc_data dengan materi lengkap.
    - "chat": jika pengguna hanya mengobrol atau bertanya langsung tanpa membuka media/dokumen.
    """

    daftar_model = [
        "gemini-3.5-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-3-flash-preview",
        "gemini-2.5-pro"
    ]
    
    response = None
    for nama_model in daftar_model:
        try:
            response = client.models.generate_content(
                model=nama_model,
                contents=req.prompt,
                config=types.GenerateContentConfig(
                    system_instruction=instruksi_sistem,
                    response_mime_type="application/json"
                )
            )
            break
        except Exception as e:
            print(f"[ERROR GEMINI - {nama_model}]: {e}")
            continue

    # FALLBACK LOKAL
    if not response:
        teks = req.prompt.lower()
        if any(k in teks for k in ["jeda", "pause", "stop"]):
            return {"action": "pause_youtube", "query": "", "reply": "Pemutaran dijeda."}
        elif any(k in teks for k in ["lanjut", "resume", "play lagi"]):
            return {"action": "resume_youtube", "query": "", "reply": "Melanjutkan pemutaran."}
        elif any(k in teks for k in ["bersihkan layar", "tutup layar", "hapus layar"]):
            return {"action": "clear_screen", "query": "", "reply": "Layar utama telah dibersihkan."}
        elif any(k in teks for k in ["putar", "youtube", "lagu", "musik", "video"]):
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
        elif "cari" in teks:
            kata_kunci = teks.replace("tolong", "").replace("carikan", "").replace("cari", "").strip()
            return {
                "action": "search_web",
                "query": kata_kunci,
                "search_results": cari_web(kata_kunci),
                "reply": f"Menampilkan hasil pencarian untuk {kata_kunci}."
            }
        return {
            "action": "chat",
            "query": "",
            "reply": "Sistem inti sedang sibuk, silakan ulangi beberapa saat lagi."
        }

    hasil = json.loads(response.text)
    action = hasil.get("action")
    query = hasil.get("query", "")
    doc_data = hasil.get("doc_data", {})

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