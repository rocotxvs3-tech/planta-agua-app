import datetime
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

st.set_page_config(page_title="Planta de Agua", page_icon="💧", layout="wide")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

COLUMNAS_VENTAS = [
    "Fecha",
    "Cliente",
    "Bidón 12 L",
    "Bidón 20 L",
    "Soda",
    "Otro_Detalle",
    "Otro_Cant",
    "Importe",
    "Efectivo",
    "Transferencia",
    "Forma_Pago",
    "Faltante",
    "Notas",
]


@st.cache_resource
def conectar_sheets():
    creds = Credentials.from_service_account_info(
        st.secrets["gcp_service_account"],
        scopes=SCOPES,
    )
    client = gspread.authorize(creds)
    return client.open_by_key(st.secrets["SHEET_ID"])


def obtener_o_crear_hoja(spreadsheet, nombre, encabezados):
    try:
        ws = spreadsheet.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=nombre, rows=1000, cols=max(15, len(encabezados) + 2))
        ws.append_row(encabezados, value_input_option="USER_ENTERED")
    return ws


try:
    sh = conectar_sheets()
    ws_ventas = obtener_o_crear_hoja(sh, "Ventas", COLUMNAS_VENTAS)
    ws_deudas = obtener_o_crear_hoja(
        sh,
        "Deudas_Faltantes",
        ["Fecha", "Cliente", "Importe", "Pagado", "Faltante", "Forma_Pago", "Notas"],
    )
    ws_cierre = obtener_o_crear_hoja(
        sh,
        "Cierre",
        ["Fecha", "Total_Ventas", "Comision", "Neto_A_Rendir", "Total_Rendido", "Faltante", "Sobrante"],
    )
except Exception as e:
    st.error(f"Error al conectar con Google Sheets: {e}")
    st.stop()

# Barra lateral: precios unitarios y comisión
st.sidebar.header("Precios unitarios ($)")
p_12l = st.sidebar.number_input("Bidón 12 L", min_value=0, value=4500, step=500)
p_20l = st.sidebar.number_input("Bidón 20 L", min_value=0, value=7500, step=500)
p_soda = st.sidebar.number_input("Soda", min_value=0, value=2000, step=100)
p_otro = st.sidebar.number_input("Otro", min_value=0, value=0, step=100)

st.sidebar.divider()
st.sidebar.header("Comisión")
pct_comision = st.sidebar.number_input(
    "Porcentaje de comisión (%)",
    min_value=0.0,
    max_value=100.0,
    value=20.0,
    step=1.0,
)
tasa_comision = pct_comision / 100.0

st.title("💧 Planta de Agua — Planilla Diaria")
tab1, tab2, tab3 = st.tabs(["Cargar entrega", "Control diario y Cierre", "Deudas / Faltantes"])

# --- PESTAÑA 1: CARGAR ENTREGA ---
with tab1:
    # Limpieza segura ANTES de instanciar los widgets
    if st.session_state.get("limpiar_form", False):
        for k, val in [
            ("inp_cliente", ""),
            ("inp_b12", 0),
            ("inp_b20", 0),
            ("inp_soda", 0),
            ("inp_otro_cant", 0),
            ("inp_otro_det", ""),
            ("inp_importe", 0.0),
            ("inp_ef", 0.0),
            ("inp_tr", 0.0),
            ("inp_notas", ""),
        ]:
            st.session_state[k] = val
        st.session_state["limpiar_form"] = False

    if "mensaje_guardado" in st.session_state and st.session_state["mensaje_guardado"]:
        st.success(st.session_state["mensaje_guardado"])
        st.session_state["mensaje_guardado"] = ""

    fecha = st.date_input("Fecha", value=datetime.date.today())
    cliente = st.text_input("Cliente", placeholder="Ej: Flores Ruth", key="inp
