import io
import json
import pandas as pd
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

st.set_page_config(page_title="Control de Repartos", layout="wide")
st.title("Control Diario de Repartos — Sheets + Drive")


@st.cache_resource
def get_clients():
    sa_info = dict(st.secrets["gcp_service_account"])
    # Por si la clave privada viene con \n escapados en secrets.toml
    if "private_key" in sa_info:
        sa_info["private_key"] = sa_info["private_key"].replace("\\n", "\n")

    creds = Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    gc = gspread.authorize(creds)
    drive_service = build("drive", "v3", credentials=creds)
    return gc, drive_service


def append_rows_to_sheet(gc, spreadsheet_id: str, worksheet_name: str, rows: list[list]):
    sh = gc.open_by_key(spreadsheet_id)
    try:
        ws = sh.worksheet(worksheet_name)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=worksheet_name, rows=500, cols=20)
    ws.append_rows(rows, value_input_option="USER_ENTERED")


def upload_bytes_to_drive(drive_service, folder_id: str, filename: str, content: bytes, mime_type: str):
    file_metadata = {
        "name": filename,
        "parents": [folder_id] if folder_id else [],
    }
    media = MediaIoBaseUpload(io.BytesIO(content), mimetype=mime_type, resumable=True)
    created = (
        drive_service.files()
        .create(body=file_metadata, media_body=media, fields="id, name, webViewLink")
        .execute()
    )
    return created


try:
    gc, drive_service = get_clients()
except Exception as e:
    st.error(f"Error al inicializar credenciales desde st.secrets: {e}")
    st.stop()

spreadsheet_id = st.secrets.get("spreadsheet_id", "")
drive_folder_id = st.secrets.get("drive_folder_id", "")
worksheet_name = st.text_input("Nombre de pestaña en Google Sheets", value="Registros_Diarios")

# Opción A: importar una hoja de un Excel (ej. SEPTIEMBRE_2026.xlsx) para revisar o respaldar
uploaded_xlsx = st.file_uploader("Importar Excel diario/mensual (opcional)", type=["xlsx"])
if uploaded_xlsx is not None:
    xls = pd.ExcelFile(uploaded_xlsx)
    hoja = st.selectbox("Seleccioná la hoja (ej. 0109, 0209...)", xls.sheet_names)
    df_raw = pd.read_excel(uploaded_xlsx, sheet_name=hoja)
    st.subheader(f"Vista previa — Hoja {hoja}")
    st.dataframe(df_raw.dropna(how="all"), use_container_width=True)

# Opción B: carga rápida de un movimiento / cierre diario hacia tu tabla en Sheets y respaldo en Drive
st.subheader("Nuevo registro para guardar")
with st.form("form_registro"):
    col1, col2, col3, col4 = st.columns(4)
    fecha = col1.date_input("Fecha")
    reparto = col2.selectbox("Reparto / Sector", ["REPARTO 1", "Reparto 2", "R3", "Los Lapachos / Coaties"])
    personal = col3.text_input("Personal", value="GABY")
    efectivo = col4.number_input("Total Efectivo ($)", min_value=0.0, step=100.0)

    col5, col6, col7 = st.columns(3)
    transferencias = col5.number_input("Total Transferencias ($)", min_value=0.0, step=100.0)
    gastos = col6.number_input("Gastos / Viáticos / Combustible ($)", min_value=0.0, step=100.0)
    observaciones = col7.text_input("Observaciones / Deudas / Notas")

    guardar = st.form_submit_button("Guardar en Google Sheets y Drive")

if guardar:
    if not spreadsheet_id:
        st.warning("Configurá `spreadsheet_id` en `st.secrets` para guardar en la tabla.")
    else:
        fila = [
            str(fecha),
            reparto,
            personal,
            efectivo,
            transferencias,
            gastos,
            efectivo + transferencias - gastos,
            observaciones,
        ]
        append_rows_to_sheet(gc, spreadsheet_id, worksheet_name, [fila])
        st.success("Registro guardado en Google Sheets.")

        if drive_folder_id:
            df_export = pd.DataFrame(
                [fila],
                columns=[
                    "Fecha",
                    "Reparto",
                    "Personal",
                    "Efectivo",
                    "Transferencias",
                    "Gastos",
                    "Neto",
                    "Observaciones",
                ],
            )
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                df_export.to_excel(writer, index=False, sheet_name="Registro")
            nombre_archivo = f"registro_{reparto.replace(' ', '_')}_{fecha}.xlsx"
            res_drive = upload_bytes_to_drive(
                drive_service,
                drive_folder_id,
                nombre_archivo,
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.success(f"Respaldo subido a Drive: {res_drive.get('name')}")
