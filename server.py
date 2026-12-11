from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import pandas as pd
from pptx import Presentation
from fpdf import FPDF

app = FastAPI()

# Izinkan ekstensi Chrome mengakses server lokal ini
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class CommandRequest(BaseModel):
    prompt: str

@app.post("/execute")
def execute_command(req: CommandRequest):
    prompt = req.prompt.lower()

    # Contoh Pembuatan Excel
    if "excel" in prompt:
        # Di tahap lanjut, isi data ini dihasilkan secara dinamis oleh API Gemini
        data = {
            "Item": ["Kopi Arabika", "Gula Aren", "Susu UHT"],
            "Harga": [85000, 30000, 22000]
        }
        df = pd.DataFrame(data)
        df.to_excel("Laporan_AI.xlsx", index=False)
        return {"status": "Excel berhasil dibuat"}

    # Contoh Pembuatan PowerPoint (PPT)
    elif "ppt" in prompt:
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[0])
        slide.shapes.title.text = "Presentasi Otomatis AI"
        slide.placeholders[1].text = f"Dibuat berdasarkan perintah: {req.prompt}"
        prs.save("Presentasi_AI.pptx")
        return {"status": "PPT berhasil dibuat"}

    # Contoh Pembuatan PDF
    elif "pdf" in prompt:
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Arial", size=12)
        pdf.cell(200, 10, txt=f"Dokumen AI: {req.prompt}", ln=1)
        pdf.output("Dokumen_AI.pdf")
        return {"status": "PDF berhasil dibuat"}

    return {"status": "Perintah tidak dikenali"}

# Jalankan dengan perintah di terminal: uvicorn server:app --reload