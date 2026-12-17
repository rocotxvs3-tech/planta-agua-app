"""
storage_backend.py
Capa de almacenamiento desacoplada para control_bidones.py y app.py.
Soporta:
  1. CSV local (por defecto, para desarrollo o respaldo)
  2. Google Drive API (sincronización/lectura/escritura de CSVs en una carpeta de Drive)
"""

import csv
import io
import json
import os
from typing import Dict, List, Optional


class AlmacenamientoCSVLocal:
    """Lee y escribe CSVs en disco local."""

    def __init__(self, data_dir: str = "data") -> None:
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)

    def _ruta(self, nombre_archivo: str) -> str:
        return os.path.join(self.data_dir, nombre_archivo)

    def existe(self, nombre_archivo: str) -> bool:
        return os.path.exists(self._ruta(nombre_archivo))

    def leer_filas(self, nombre_archivo: str) -> List[Dict[str, str]]:
        ruta = self._ruta(nombre_archivo)
        if not os.path.exists(ruta):
            return []
        with open(ruta, mode="r", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def escribir_filas(
        self,
        nombre_archivo: str,
        headers: List[str],
        rows: List[Dict[str, str]],
    ) -> None:
        ruta = self._ruta(nombre_archivo)
        os.makedirs(os.path.dirname(ruta) or ".", exist_ok=True)
        with open(ruta, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)


class AlmacenamientoGoogleDrive:
    """Sincroniza archivos CSV con una carpeta de Google Drive usando Service Account."""

    MIME_CSV = "text/csv"

    def __init__(
        self,
        folder_id: str,
        service_account_info: dict,
        cache_dir: str = "data",
    ) -> None:
        if not folder_id:
            raise ValueError("Falta configurar DRIVE_FOLDER_ID.")
        if not service_account_info:
            raise ValueError("Faltan las credenciales de Service Account para Google Drive.")

        self.folder_id = folder_id
        self.service_account_info = service_account_info
        self.local_cache = AlmacenamientoCSVLocal(data_dir=cache_dir)
        self._service = None

    def _get_service(self):
        if self._service is not None:
            return self._service

        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        scopes = ["https://www.googleapis.com/auth/drive"]
        creds = service_account.Credentials.from_service_account_info(
            self.service_account_info, scopes=scopes
        )
        self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def _buscar_archivo_id(self, nombre_archivo: str) -> Optional[str]:
        service = self._get_service()
        nombre_escapado = nombre_archivo.replace("'", "\'")
        query = (
            f"name = '{nombre_escapado}' and "
            f"'{self.folder_id}' in parents and trashed = false"
        )
        res = (
            service.files()
            .list(q=query, spaces="drive", fields="files(id, name)", pageSize=10)
            .execute()
        )
        archivos = res.get("files", [])
        return archivos[0]["id"] if archivos else None

    def existe(self, nombre_archivo: str) -> bool:
        if self.local_cache.existe(nombre_archivo):
            return True
        return self._buscar_archivo_id(nombre_archivo) is not None

    def descargar_a_local(self, nombre_archivo: str) -> bool:
        file_id = self._buscar_archivo_id(nombre_archivo)
        if not file_id:
            return False

        from googleapiclient.http import MediaIoBaseDownload

        service = self._get_service()
        request = service.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()

        texto = buf.getvalue().decode("utf-8")
        ruta_local = self.local_cache._ruta(nombre_archivo)
        with open(ruta_local, mode="w", encoding="utf-8", newline="") as f:
            f.write(texto)
        return True

    def subir_desde_local(self, nombre_archivo: str) -> str:
        from googleapiclient.http import MediaFileUpload

        ruta_local = self.local_cache._ruta(nombre_archivo)
        if not os.path.exists(ruta_local):
            raise FileNotFoundError(f"No existe el archivo local para subir: {ruta_local}")

        service = self._get_service()
        media = MediaFileUpload(ruta_local, mimetype=self.MIME_CSV, resumable=False)
        file_id = self._buscar_archivo_id(nombre_archivo)

        if file_id:
            actualizado = (
                service.files()
                .update(fileId=file_id, media_body=media, fields="id")
                .execute()
            )
            return actualizado["id"]
        else:
            metadata = {
                "name": nombre_archivo,
                "parents": [self.folder_id],
                "mimeType": self.MIME_CSV,
            }
            creado = (
                service.files()
                .create(body=metadata, media_body=media, fields="id")
                .execute()
            )
            return creado["id"]

    def leer_filas(self, nombre_archivo: str) -> List[Dict[str, str]]:
        if not self.local_cache.existe(nombre_archivo):
            self.descargar_a_local(nombre_archivo)
        return self.local_cache.leer_filas(nombre_archivo)

    def escribir_filas(
        self,
        nombre_archivo: str,
        headers: List[str],
        rows: List[Dict[str, str]],
    ) -> None:
        self.local_cache.escribir_filas(nombre_archivo, headers, rows)
        self.subir_desde_local(nombre_archivo)


def cargar_creds_desde_entorno() -> Optional[dict]:
    raw_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw_json:
        return json.loads(raw_json)

    ruta_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if ruta_json and os.path.exists(ruta_json):
        with open(ruta_json, mode="r", encoding="utf-8") as f:
            return json.load(f)

    return None
