"""Seed reference_scripts for RAG grounding.

Run against the linked remote database after `supabase db push --remote`:
    python seeds/seed_references.py

Reads credentials from .env; never prints secret values.
"""

import os
import sys

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

REFERENCES = [
    {
        "title": "Formal Government Event — Standard Emcee Script (BM)",
        "language": "BM",
        "event_type": "Formal Government",
        "content": (
            "STRUKTUR RASMI MAJLIS KERAJAAN MALAYSIA (bahasa Melayu):\n"
            "1. Ketibaan tetamu kehormat — [CUE: MAJLIS BERDIRI] — pembacaan salutasi "
            "mengikut hierarki: Yang Berhormat, Yang Berbahagia, Tan Sri, Puan Sri, "
            "Dato', Datin, Dato' Seri.\n"
            "2. Ketibaan Perasmi — [CUE: PERASMI MEMASUKI DEWAN] — salam penghormatan, "
            "uji kajian lagu kebangsaan dimulakan.\n"
            "3. Ucapan alu-aluan oleh Pengerusi Majlis: penghargaan kepada tuan/puan, "
            "jabatan, dan pihak yang menjayakan majlis.\n"
            "4. Ucapan Perasmi diikuti perasmian rasmi — [PAUSE FOR NATIONAL ANTHEM].\n"
            "5. Makan malam / jamuan — pengumuman susunan meja dan protokol pemakanan.\n"
            "6. Penutup: ucapan terima kasih, [CUE: MAJLIS BERSURAI].\n"
            "Nada: formal, hormat, tiada perkataan Inggeris kecuali nama rasmi."
        ),
    },
    {
        "title": "Corporate Gala Dinner — Standard Emcee Script (EN)",
        "language": "EN",
        "event_type": "Corporate",
        "content": (
            "STANDARD CORPORATE GALA DINNER STRUCTURE (English):\n"
            "1. Guests arrival and seating — [CUE: DOORS OPEN 7:00 PM].\n"
            "2. Arrival of Guest of Honour — [CUE: ALL RISE] — salutation by precedence: "
            "Tan Sri, Puan Sri, Dato', Datin, followed by senior management.\n"
            "3. Welcoming remarks by Master of Ceremonies: thank sponsors, partners, guests.\n"
            "4. Opening address by Chairman/CEO, followed by official launch "
            "— [PAUSE FOR PHOTOGRAPHY SESSION].\n"
            "5. Dinner service — announce table sequence and housekeeping notes.\n"
            "6. Prize presentation and lucky draw — [CUE: WINNERS TO STAGE].\n"
            "7. Closing remarks — [CUE: EVENT CONCLUDES].\n"
            "Tone: formal, warm, professional; strictly English."
        ),
    },
    {
        "title": "Awards Night — Standard Emcee Script (BM)",
        "language": "BM",
        "event_type": "Awards",
        "content": (
            "STRUKTUR MAJLIS ANUGERAH (bahasa Melayu):\n"
            "1. Ketibaan tetamu dan VIP — [CUE: TETAMU KEHORMAT TIBA].\n"
            "2. Kata alu-aluan dan salutasi penuh mengikut senarai protokol rasmi.\n"
            "3. Ucapan dasar oleh Pengarah — [PAUSE SEBELUM PENGUMUMAN ANUGERAH].\n"
            "4. Pengumuman pemenang kategori demi kategori — [CUE: PEMENANG KE PENTAS].\n"
            "5. Penyampaian cenderamata dan sesi fotografi.\n"
            "6. Ucapan penutup dan doa selamat — [CUE: MAJLIS BERSURAI].\n"
            "Nada: meriah namun formal; salutasi wajib tepat."
        ),
    },
]


def main() -> None:
    url = os.getenv("SUPABASE_URL", "")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or "xxxx" in url or not key or "your-" in key:
        sys.exit(
            "Error: .env is missing real SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY "
            "values. Populate .env first (values are never printed)."
        )
    client = create_client(url, key)
    existing = client.table("reference_scripts").select("title").execute()
    existing_titles = {r["title"] for r in existing.data}
    inserted = 0
    for ref in REFERENCES:
        if ref["title"] in existing_titles:
            print(f"skip (exists): {ref['title']}")
            continue
        client.table("reference_scripts").insert(ref).execute()
        inserted += 1
        print(f"inserted: {ref['title']}")
    print(f"done: {inserted} inserted")


if __name__ == "__main__":
    main()
