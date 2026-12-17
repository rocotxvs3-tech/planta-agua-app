import io
from datetime import date
import pandas as pd
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials

# ------------------------------------------------------------------------------
# Configuración general
# ------------------------------------------------------------------------------
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

PRODUCTOS_BASE = [
    ("Agua 12Lts", 4500.0),
    ("Agua 20Lts", 7500.0),
    ("Soda 1,5", 1200.0),
    ("Soda 650ml", 300.0),
    ("Hielo 3kg", 1500.0),
    ("Hielo 10Kg", 5000.0),
]

# Precios netos de referencia para empresas (Los Lapachos / Los Coaties)
PRECIOS_EMPRESA_DEFAULT = {
    "A12L": 3719.009,
    "A20L": 6198.348,
    "S1_5L": 991.736,
    "S650ml": 247.934,
    "H3kg": 1239.669,
    "H10kg": 4132.231,
}

st.set_page_config(page_title="Planta de Agua — Carga Diaria", layout="wide")
st.title("Control Diario de Repartos y Cierre Contable")
st.caption("Carga diaria en Google Sheets, entregas a empresas con IVA 21% y cierre mensual para la contadora.")


# ------------------------------------------------------------------------------
# Conexión a Google Sheets usando st.secrets
# ------------------------------------------------------------------------------
@st.cache_resource
def conectar_spreadsheet():
    sa_info = dict(st.secrets["gcp_service_account"])
    if "private_key" in sa_info:
        sa_info["private_key"] = sa_info["private_key"].replace("\\n", "\n")

    creds = Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    gc = gspread.authorize(creds)
    sheet_id = st.secrets["SHEET_ID"]
    return gc.open_by_key(sheet_id)


def obtener_o_crear_hoja_resumen(sh):
    nombre = "RESUMEN_MES"
    encabezados = [
        "Fecha",
        "Hoja_Dia",
        "Reparto",
        "Personal",
        "Rendir_Productos",
        "Comision",
        "Viaticos",
        "Extras",
        "Neto_a_Rendir",
        "Efectivo_Caja",
        "Transferencias",
        "Combustible",
        "Total_Deudas",
        "Empresas_Total",
        "Empresas_Neto",
        "Empresas_IVA_21",
        "Diferencia_Sobran_Faltan",
    ]
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=120, cols=len(encabezados) + 2)
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")
    return ws, encabezados


def obtener_o_crear_hoja_iva(sh):
    nombre = "FACTURACION_IVA"
    encabezados = [
        "Fecha",
        "Hoja_Dia",
        "Empresa",
        "A12L",
        "A20L",
        "S1_5L",
        "S650ml",
        "H3kg",
        "H10kg",
        "Monto_Neto",
        "IVA_21",
        "Total",
    ]
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=250, cols=len(encabezados) + 2)
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")
    return ws, encabezados


def calcular_filas_empresas(df_emp: pd.DataFrame, precios_netos: dict) -> pd.DataFrame:
    if df_emp is None or df_emp.empty:
        return pd.DataFrame(
            columns=["Empresa", "A12L", "A20L", "S1_5L", "S650ml", "H3kg", "H10kg", "Monto_Neto", "IVA_21", "Total"]
        )

    filas = []
    for _, r in df_emp.iterrows():
        empresa = str(r.get("Empresa", "")).strip()
        a12 = float(pd.to_numeric(r.get("A12L", 0), errors="coerce") or 0)
        a20 = float(pd.to_numeric(r.get("A20L", 0), errors="coerce") or 0)
        s15 = float(pd.to_numeric(r.get("S1_5L", 0), errors="coerce") or 0)
        s650 = float(pd.to_numeric(r.get("S650ml", 0), errors="coerce") or 0)
        h3 = float(pd.to_numeric(r.get("H3kg", 0), errors="coerce") or 0)
        h10 = float(pd.to_numeric(r.get("H10kg", 0), errors="coerce") or 0)
        total_manual = float(pd.to_numeric(r.get("Total", 0), errors="coerce") or 0)

        neto_cant = (
            a12 * precios_netos["A12L"]
            + a20 * precios_netos["A20L"]
            + s15 * precios_netos["S1_5L"]
            + s650 * precios_netos["S650ml"]
            + h3 * precios_netos["H3kg"]
            + h10 * precios_netos["H10kg"]
        )

        if neto_cant > 0:
            monto_neto = round(neto_cant, 2)
            iva_21 = round(monto_neto * 0.21, 2)
            total = round(monto_neto + iva_21, 2)
        elif total_manual > 0:
            total = round(total_manual, 2)
            monto_neto = round(total / 1.21, 2)
            iva_21 = round(total - monto_neto, 2)
        else:
            monto_neto = 0.0
            iva_21 = 0.0
            total = 0.0

        if not empresa and total == 0 and monto_neto == 0:
            continue

        filas.append({
            "Empresa": empresa if empresa else "EMPRESA",
            "A12L": a12,
            "A20L": a20,
            "S1_5L": s15,
            "S650ml": s650,
            "H3kg": h3,
            "H10kg": h10,
            "Monto_Neto": monto_neto,
            "IVA_21": iva_21,
            "Total": total,
        })

    return pd.DataFrame(filas)


def actualizar_resumen_mes(sh, fila_dict: dict):
    ws, encabezados = obtener_o_crear_hoja_resumen(sh)
    registros = ws.get_all_values()
    if not registros:
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")
        registros = [encabezados]

    nueva_fila = [fila_dict.get(col, "") for col in encabezados]
    clave_dia = str(fila_dict["Hoja_Dia"])
    clave_reparto = str(fila_dict["Reparto"])

    indice_encontrado = None
    for i, row in enumerate(registros[1:], start=2):
        if len(row) >= 3 and row[1] == clave_dia and row[2] == clave_reparto:
            indice_encontrado = i
            break

    if indice_encontrado is not None:
        ws.update(f"A{indice_encontrado}", [nueva_fila], value_input_option="USER_ENTERED")
    else:
        ws.append_row(nueva_fila, value_input_option="USER_ENTERED")


def registrar_facturacion_iva(sh, fecha_dia: date, nombre_hoja: str, df_emp_calc: pd.DataFrame):
    if df_emp_calc.empty:
        return
    ws, encabezados = obtener_o_crear_hoja_iva(sh)
    if not ws.get_all_values():
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")

    filas_nuevas = []
    for _, r in df_emp_calc.iterrows():
        filas_nuevas.append([
            str(fecha_dia),
            nombre_hoja,
            str(r["Empresa"]),
            float(r["A12L"]),
            float(r["A20L"]),
            float(r["S1_5L"]),
            float(r["S650ml"]),
            float(r["H3kg"]),
            float(r["H10kg"]),
            float(r["Monto_Neto"]),
            float(r["IVA_21"]),
            float(r["Total"]),
        ])
    if filas_nuevas:
        ws.append_rows(filas_nuevas, value_input_option="USER_ENTERED")


def crear_hoja_diaria(
    sh,
    fecha_dia: date,
    reparto: str,
    personal: str,
    df_prod: pd.DataFrame,
    comision_pct: float,
    viaticos: float,
    extras: float,
    combustible: float,
    efectivo_caja: float,
    df_transf: pd.DataFrame,
    df_deudas: pd.DataFrame,
    df_stock: pd.DataFrame,
    df_emp_calc: pd.DataFrame,
    incluir_empresas_comision: bool = True,
    sobrescribir: bool = True,
):
    nombre_hoja = fecha_dia.strftime("%d%m")

    try:
        ws_existente = sh.worksheet(nombre_hoja)
        if sobrescribir:
            sh.del_worksheet(ws_existente)
            ws = sh.add_worksheet(title=nombre_hoja, rows=150, cols=16)
        else:
            ws = ws_existente
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre_hoja, rows=150, cols=16)

    # Cálculos de productos (precio de lista)
    df_prod = df_prod.copy()
    df_prod["Saldo"] = (
        df_prod["Inicial"].fillna(0)
        + df_prod["1° Recarga"].fillna(0)
        + df_prod["2° Recarga"].fillna(0)
        - df_prod["Final"].fillna(0)
    )
    df_prod["Rendir"] = df_prod["Saldo"] * df_prod["Precio Vta"].fillna(0)

    total_bruto = float(df_prod["Rendir"].sum())
    emp_total = float(df_emp_calc["Total"].sum()) if not df_emp_calc.empty else 0.0
    emp_neto = float(df_emp_calc["Monto_Neto"].sum()) if not df_emp_calc.empty else 0.0
    emp_iva = float(df_emp_calc["IVA_21"].sum()) if not df_emp_calc.empty else 0.0

    # Comisión calculada sobre Productos + Empresas (si está activo el checkbox)
    base_comision = total_bruto + emp_total if incluir_empresas_comision else total_bruto
    comision_monto = round(base_comision * (comision_pct / 100.0), 2)
    total_gastos = round(comision_monto + viaticos + extras + combustible, 2)
    neto_a_rendir = round(total_bruto - total_gastos, 2)

    df_transf_ok = df_transf.dropna(how="all").copy()
    total_transf = float(pd.to_numeric(df_transf_ok["Monto"], errors="coerce").fillna(0).sum()) if not df_transf_ok.empty else 0.0

    df_deudas_ok = df_deudas.dropna(how="all").copy()
    total_deudas = float(pd.to_numeric(df_deudas_ok["Deuda"], errors="coerce").fillna(0).sum()) if not df_deudas_ok.empty else 0.0

    diferencia = round((efectivo_caja + total_transf) - neto_a_rendir, 2)

    # Armado ordenado de la hoja diaria
    filas = [
        ["FECHA", str(fecha_dia), "HOJA", nombre_hoja, "REPARTO", reparto, "PERSONAL", personal],
        [],
        ["=== 1. RENDICION DE PRODUCTOS (PRECIO VENTA) ==="],
        ["Producto", "Precio Vta", "Inicial", "1° Recarga", "2° Recarga", "Final", "Saldo", "Rendir"],
    ]
    for _, r in df_prod.iterrows():
        filas.append([
            r["Producto"],
            float(r["Precio Vta"]),
            float(r["Inicial"]),
            float(r["1° Recarga"]),
            float(r["2° Recarga"]),
            float(r["Final"]),
