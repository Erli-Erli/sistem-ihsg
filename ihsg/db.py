"""Koneksi database per peran.

Alamat koneksi dibaca dari variabel lingkungan (di GitHub: Secrets):
  DATABASE_URL_ETL     -> peran etl_penulis   (skrip pengambil data)
  DATABASE_URL_ANALIS  -> peran claude_analis (analisis, evaluasi, kirim laporan)
Untuk uji lokal, DATABASE_URL dipakai bila variabel khusus tidak ada.
"""
from __future__ import annotations

import os
import sys

import psycopg
from psycopg.rows import dict_row

_VAR = {"etl": "DATABASE_URL_ETL", "analis": "DATABASE_URL_ANALIS"}


def sambung(peran: str) -> psycopg.Connection:
    nama = _VAR[peran]
    url = os.environ.get(nama) or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit(f"Variabel {nama} belum diisi (GitHub Secrets).")
    if url.startswith("postgres") and "sslmode" not in url and "localhost" not in url and "host=/" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=30)
