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
    ("Dispensador Natural", 0.0),
]

DENOMINACIONES_BILLETES = [20000, 10000, 2000, 1000, 500, 200, 100, 50]

# Precios netos de referencia para empresas (Los Lapachos / Los Coaties)
PRECIOS_EMPRESA_DEFAULT = {
    "A12L": 3719.009,
    "A20L": 6198.348,
    "S1_5L": 991.736,
    "S650ml": 247.934,
    "H3kg": 1239.669,
    "H10kg": 4132.231,
}

ENCABEZADOS_RESUMEN = [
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
    "Cobros_Efectivo_Clientes",
    "Empresas_Total",
    "Empresas_Neto",
    "Empresas_IVA_21",
    "Diferencia_Sobran_Faltan",
]

ENCABEZADOS_IVA = [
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

st.set_page_config(page_title="Planta de Agua — Carga Diaria", layout="wide")
st.title("Control Diario de Repartos y Cierre Contable")
st.caption("Carga diaria en Google Sheets, comisión sobre neto de empresas (sin IVA 21%) y cierre mensual para la contadora.")


# ------------------------------------------------------------------------------
# Conexión y lectura cacheada de Google Sheets (evita error 429)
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


@st.cache_data(ttl=60, show_spinner=False)
def leer_tabla_cacheada(_sh, nombre_pestana: str, encabezados_defecto: list[str], _refresh_token: int):
    try:
        ws = _sh.worksheet(nombre_pestana)
    except gspread.WorksheetNotFound:
        ws = _sh.add_worksheet(title=nombre_pestana, rows=150, cols=len(encabezados_defecto) + 2)
        ws.update("A1", [encabezados_defecto], value_input_option="USER_ENTERED")
        return encabezados_defecto, []

    valores = ws.get_all_values()
    if not valores:
        ws.update("A1", [encabezados_defecto], value_input_option="USER_ENTERED")
        return encabezados_defecto, []
    return valores[0], valores[1:]


@st.cache_data(ttl=120, show_spinner=False)
def listar_pestanas_cacheada(_sh, _refresh_token: int):
    return [w.title for w in _sh.worksheets()]


def obtener_o_crear_hoja_resumen(sh):
    nombre = "RESUMEN_MES"
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=120, cols=len(ENCABEZADOS_RESUMEN) + 2)
        ws.update("A1", [ENCABEZADOS_RESUMEN], value_input_option="USER_ENTERED")
    return ws, ENCABEZADOS_RESUMEN


def obtener_o_crear_hoja_iva(sh):
    nombre = "FACTURACION_IVA"
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=250, cols=len(ENCABEZADOS_IVA) + 2)
        ws.update("A1", [ENCABEZADOS_IVA], value_input_option="USER_ENTERED")
    return ws, ENCABEZADOS_IVA


def calcular_billetes(df_billetes: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    df_b = df_billetes.copy()
    df_b["Denominacion"] = pd.to_numeric(df_b["Denominacion"], errors="coerce").fillna(0).astype(int)
    df_b["Cantidad"] = pd.to_numeric(df_b["Cantidad"], errors="coerce").fillna(0).astype(int)
    df_b["Subtotal"] = df_b["Denominacion"] * df_b["Cantidad"]
    total_billetes = float(df_b["Subtotal"].sum())
    return df_b, total_billetes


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
    df_billetes_calc: pd.DataFrame,
    total_billetes: float,
    df_transf: pd.DataFrame,
    df_deudas: pd.DataFrame,
    df_cli_ef: pd.DataFrame,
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
            ws = sh.add_worksheet(title=nombre_hoja, rows=170, cols=16)
        else:
            ws = ws_existente
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre_hoja, rows=170, cols=16)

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

    # Comisión calculada sobre Productos + NETO de Empresas (SIN el 21% de IVA)
    base_comision = total_bruto + emp_neto if incluir_empresas_comision else total_bruto
    comision_monto = round(base_comision * (comision_pct / 100.0), 2)
    total_gastos = round(comision_monto + viaticos + extras + combustible, 2)
    neto_a_rendir = round(total_bruto - total_gastos, 2)

    df_transf_ok = df_transf.dropna(how="all").copy()
    total_transf = float(pd.to_numeric(df_transf_ok["Monto"], errors="coerce").fillna(0).sum()) if not df_transf_ok.empty else 0.0

    df_deudas_ok = df_deudas.dropna(how="all").copy()
    total_deudas = float(pd.to_numeric(df_deudas_ok["Deuda"], errors="coerce").fillna(0).sum()) if not df_deudas_ok.empty else 0.0

    df_cli_ef_ok = df_cli_ef.dropna(how="all").copy()
    cobros_ef_clientes = float(pd.to_numeric(df_cli_ef_ok["Monto_Efectivo"], errors="coerce").fillna(0).sum()) if not df_cli_ef_ok.empty else 0.0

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
            float(r["Saldo"]),
            float(r["Rendir"]),
        ])
    filas.append(["TOTAL BRUTO A RENDIR", "", "", "", "", "", "", total_bruto])

    detalle_com = f"{comision_pct}% (Prod + Neto Empresas sin IVA)" if incluir_empresas_comision else f"{comision_pct}% (Solo Prod)"
    filas += [
        [],
        ["=== 2. CAJA, GASTOS Y CONTROL ==="],
        ["Concepto", "Monto", "Detalle"],
        ["Base de comisión", round(base_comision, 2), detalle_com],
        ["Comisión por venta", comision_monto, detalle_com],
        ["Viáticos", viaticos, ""],
        ["Combustible", combustible, ""],
        ["Extras", extras, ""],
        ["Total Gastos", total_gastos, ""],
        ["Neto a Rendir", neto_a_rendir, "Bruto - Gastos"],
        ["Total Billetes Contados", total_billetes, ""],
        ["Total Efectivo en Caja", efectivo_caja, ""],
        ["Total Transferencias", total_transf, ""],
        ["Diferencia (Sobran + / Faltan -)", diferencia, ""],
        [],
        ["=== 2B. DETALLE DE BILLETES ==="],
        ["Denominación ($)", "Cantidad", "Subtotal ($)"],
    ]
    for _, r in df_billetes_calc.iterrows():
        filas.append([int(r["Denominacion"]), int(r["Cantidad"]), float(r["Subtotal"])])
    filas.append(["TOTAL BILLETES", "", total_billetes])

    filas += [
        [],
        ["=== 3. CLIENTES QUE PAGAN EN EFECTIVO Y BIDONES ENTREGADOS ==="],
        ["Cliente", "A12L", "A20L", "S1_5L", "S650ml", "Monto Efectivo ($)"],
    ]
    tiene_cli_ef = False
    if not df_cli_ef_ok.empty:
        for _, r in df_cli_ef_ok.iterrows():
            cli = str(r.get("Cliente", "")).strip()
            a12_c = float(pd.to_numeric(r.get("A12L", 0), errors="coerce") or 0)
            a20_c = float(pd.to_numeric(r.get("A20L", 0), errors="coerce") or 0)
            s15_c = float(pd.to_numeric(r.get("S1_5L", 0), errors="coerce") or 0)
            s650_c = float(pd.to_numeric(r.get("S650ml", 0), errors="coerce") or 0)
            m_ef = float(pd.to_numeric(r.get("Monto_Efectivo", 0), errors="coerce") or 0)
            if not cli and (a12_c + a20_c + s15_c + s650_c + m_ef) == 0:
                continue
            tiene_cli_ef = True
            filas.append([cli, a12_c, a20_c, s15_c, s650_c, m_ef])
    if not tiene_cli_ef:
        filas.append(["Sin clientes en efectivo cargados", 0, 0, 0, 0, 0])
    else:
        filas.append(["TOTAL COBRADO EN EFECTIVO (CLIENTES)", "", "", "", "", cobros_ef_clientes])

    filas += [
        [],
        ["=== 4. TRANSFERENCIAS ==="],
        ["Cliente / Concepto", "Monto"],
    ]
    if not df_transf_ok.empty:
        for _, r in df_transf_ok.iterrows():
            filas.append([str(r.get("Cliente", "")), float(pd.to_numeric(r.get("Monto", 0), errors="coerce") or 0)])
    else:
        filas.append(["Sin movimientos", 0])

    filas += [
        [],
        ["=== 5. DEUDAS DEL DIA ==="],
        ["Cliente", "Detalle", "Monto", "Deuda"],
    ]
    if not df_deudas_ok.empty:
        for _, r in df_deudas_ok.iterrows():
            filas.append([
                str(r.get("Cliente", "")),
                str(r.get("Detalle", "")),
                float(pd.to_numeric(r.get("Monto", 0), errors="coerce") or 0),
                float(pd.to_numeric(r.get("Deuda", 0), errors="coerce") or 0),
            ])
    else:
        filas.append(["Sin deudas", "", 0, 0])

    filas += [
        [],
        ["=== 6. VACIOS, STOCK Y PRODUCCION ==="],
        ["Concepto", "Vacíos Recup.", "Stock Vacío", "Stock Empresa", "Dañados", "Producido"],
    ]
    for _, r in df_stock.iterrows():
        filas.append([
            str(r["Concepto"]),
            float(pd.to_numeric(r["Vacíos Recup."], errors="coerce") or 0),
            float(pd.to_numeric(r["Stock Vacío"], errors="coerce") or 0),
            float(pd.to_numeric(r["Stock Empresa"], errors="coerce") or 0),
            float(pd.to_numeric(r["Dañados"], errors="coerce") or 0),
            float(pd.to_numeric(r["Producido"], errors="coerce") or 0),
        ])

    filas += [
        [],
        ["=== 7. EMPRESAS (LOS LAPACHOS / LOS COATIES) — NETO E IVA 21% ==="],
        ["Empresa", "A12L", "A20L", "S1_5L", "S650ml", "H3kg", "H10kg", "Monto Neto", "IVA 21%", "Total"],
    ]
    if not df_emp_calc.empty:
        for _, r in df_emp_calc.iterrows():
            filas.append([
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
        filas.append(["TOTAL EMPRESAS", "", "", "", "", "", "", round(emp_neto, 2), round(emp_iva, 2), round(emp_total, 2)])
    else:
        filas.append(["Sin entregas a empresas hoy", 0, 0, 0, 0, 0, 0, 0, 0, 0])

    ws.update("A1", filas, value_input_option="USER_ENTERED")

    resumen_row = {
        "Fecha": str(fecha_dia),
        "Hoja_Dia": nombre_hoja,
        "Reparto": reparto,
        "Personal": personal,
        "Rendir_Productos": total_bruto,
        "Comision": comision_monto,
        "Viaticos": viaticos,
        "Extras": extras,
        "Neto_a_Rendir": neto_a_rendir,
        "Efectivo_Caja": efectivo_caja,
        "Transferencias": total_transf,
        "Combustible": combustible,
        "Total_Deudas": total_deudas,
        "Cobros_Efectivo_Clientes": round(cobros_ef_clientes, 2),
        "Empresas_Total": round(emp_total, 2),
        "Empresas_Neto": round(emp_neto, 2),
        "Empresas_IVA_21": round(emp_iva, 2),
        "Diferencia_Sobran_Faltan": diferencia,
    }
    actualizar_resumen_mes(sh, resumen_row)
    registrar_facturacion_iva(sh, fecha_dia, nombre_hoja, df_emp_calc)

    return nombre_hoja, resumen_row


# ------------------------------------------------------------------------------
# Interfaz de Streamlit
# ------------------------------------------------------------------------------
if "refresh_cierre" not in st.session_state:
    st.session_state.refresh_cierre = 0

try:
    sh = conectar_spreadsheet()
    st.success(f"Conectado a Google Sheets: **{sh.title}**")
except Exception as e:
    st.error(f"Error al conectar con Google Sheets: {e}")
    st.stop()

with st.sidebar:
    st.header("Datos de la hoja diaria")
    fecha_dia = st.date_input("Fecha", value=date.today())
    reparto = st.selectbox("Reparto / Sector", ["REPARTO 1", "Reparto 2", "R3", "Los Lapachos / Coaties"])
    personal = st.text_input("Personal", value="GABY")
    sobrescribir = st.checkbox("Si la hoja DDMM ya existe, reemplazarla", value=True)
    st.divider()
    with st.expander("Ver pestañas en Google Sheets", expanded=False):
        try:
            hojas_actuales = listar_pestanas_cacheada(sh, st.session_state.refresh_cierre)
            st.caption(", ".join(hojas_actuales) if hojas_actuales else "Sin pestañas aún")
        except Exception as e:
            st.caption(f"No se pudieron listar ahora: {e}")

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1. Rendición de Productos",
    "2. Caja y Billetes",
    "3. Clientes Efectivo, Transf. y Deudas",
    "4. Empresas (IVA), Stock y Guardar",
    "5. Cierre / Contadora",
])

with tab1:
    st.subheader("Carga de mercadería, dispensadores y recargas")
    st.caption("Incluye productos base y **Dispensador Natural** (ajustá su precio el día que se venda).")
    df_init_prod = pd.DataFrame([
        {
            "Producto": prod,
            "Precio Vta": precio,
            "Inicial": 0,
            "1° Recarga": 0,
            "2° Recarga": 0,
            "Final": 0,
        }
        for prod, precio in PRODUCTOS_BASE
    ])
    df_prod = st.data_editor(df_init_prod, use_container_width=True, num_rows="dynamic", key="ed_prod")

    preview = df_prod.copy()
    preview["Saldo"] = (
        preview["Inicial"].fillna(0)
        + preview["1° Recarga"].fillna(0)
        + preview["2° Recarga"].fillna(0)
        - preview["Final"].fillna(0)
    )
    preview["Rendir"] = preview["Saldo"] * preview["Precio Vta"].fillna(0)
    st.metric("Total Bruto a Rendir ($)", f"{preview['Rendir'].sum():,.2f}")

with tab2:
    st.subheader("Gastos, billetes y control de caja")
    c1, c2, c3, c4 = st.columns(4)
    comision_pct = c1.number_input("Comisión (%)", min_value=0.0, max_value=100.0, value=20.0, step=1.0)
    viaticos = c2.number_input("Viáticos ($)", min_value=0.0, value=7500.0, step=500.0)
    combustible = c3.number_input("Combustible ($)", min_value=0.0, value=0.0, step=1000.0)
    extras = c4.number_input("Extras ($)", min_value=0.0, value=0.0, step=500.0)

    incluir_empresas_comision = st.checkbox(
        "Incluir neto de empresas (sin el 21% de IVA) en el cálculo de comisión",
        value=True,
    )

    st.divider()
    st.subheader("Conteo de billetes")
    df_billetes_init = pd.DataFrame([
        {"Denominacion": denom, "Cantidad": 0}
        for denom in DENOMINACIONES_BILLETES
    ])
    df_billetes_edit = st.data_editor(
        df_billetes_init,
        use_container_width=True,
        num_rows="fixed",
        column_config={"Denominacion": st.column_config.NumberColumn(disabled=True)},
        key="ed_billetes",
    )
    df_billetes_calc, total_billetes = calcular_billetes(df_billetes_edit)
    st.caption("Subtotales por denominación: " + " | ".join(
        f"${int(r['Denominacion'])}×{int(r['Cantidad'])}=${float(r['Subtotal']):,.0f}"
        for _, r in df_billetes_calc.iterrows()
        if int(r["Cantidad"]) > 0
    ) if total_billetes > 0 else "Cargá cantidades de billetes para ver el total.")

    usar_billetes_como_caja = st.checkbox("Usar el Total de Billetes como Total Efectivo en Caja", value=True)
    if usar_billetes_como_caja:
        efectivo_caja = total_billetes
        st.metric("Total Efectivo en Caja ($)", f"{efectivo_caja:,.2f}")
    else:
        efectivo_caja = st.number_input("Total Efectivo en Caja ($)", min_value=0.0, value=total_billetes, step=1000.0)

with tab3:
    st.subheader("Clientes que pagan en efectivo y bidones entregados")
    df_cli_ef = st.data_editor(
        pd.DataFrame([
            {"Cliente": "", "A12L": 0, "A20L": 0, "S1_5L": 0, "S650ml": 0, "Monto_Efectivo": 0.0}
        ]),
        use_container_width=True,
        num_rows="dynamic",
        key="ed_cli_ef",
    )
    tot_cli_ef = float(pd.to_numeric(df_cli_ef["Monto_Efectivo"], errors="coerce").fillna(0).sum()) if not df_cli_ef.empty else 0.0
    st.caption(f"Total cobrado en efectivo a clientes listados: **${tot_cli_ef:,.2f}**")

    st.divider()
    col_t, col_d = st.columns(2)
    with col_t:
        st.subheader("Transferencias")
        df_transf = st.data_editor(
            pd.DataFrame([{"Cliente": "", "Monto": 0.0}]),
            use_container_width=True,
            num_rows="dynamic",
            key="ed_transf",
        )
    with col_d:
        st.subheader("Deudas")
        df_deudas = st.data_editor(
            pd.DataFrame([{"Cliente": "", "Detalle": "", "Monto": 0.0, "Deuda": 0.0}]),
            use_container_width=True,
            num_rows="dynamic",
            key="ed_deudas",
        )

with tab4:
    st.subheader("Entregas a Empresas (Los Lapachos / Los Coaties)")
    st.caption("Completá solo los días que vayas a las empresas. La comisión se calcula sobre el Monto Neto (sin el 21% de IVA).")

    with st.expander("Precios netos unitarios para empresas (ajustables)", expanded=False):
        p1, p2, p3 = st.columns(3)
        p_a12 = p1.number_input("Neto A12L ($)", value=PRECIOS_EMPRESA_DEFAULT["A12L"], step=0.001, format="%.3f")
        p_a20 = p2.number_input("Neto A20L ($)", value=PRECIOS_EMPRESA_DEFAULT["A20L"], step=0.001, format="%.3f")
        p_s15 = p3.number_input("Neto S1,5L ($)", value=PRECIOS_EMPRESA_DEFAULT["S1_5L"], step=0.001, format="%.3f")

    precios_netos_actuales = {
        "A12L": p_a12,
        "A20L": p_a20,
        "S1_5L": p_s15,
        "S650ml": PRECIOS_EMPRESA_DEFAULT["S650ml"],
        "H3kg": PRECIOS_EMPRESA_DEFAULT["H3kg"],
        "H10kg": PRECIOS_EMPRESA_DEFAULT["H10kg"],
    }

    df_emp_init = pd.DataFrame([
        {"Empresa": "LOS LAPACHOS", "A12L": 0, "A20L": 0, "S1_5L": 0, "S650ml": 0, "H3kg": 0, "H10kg": 0, "Total": 0.0},
        {"Empresa": "LOS COATIES", "A12L": 0, "A20L": 0, "S1_5L": 0, "S650ml": 0, "H3kg": 0, "H10kg": 0, "Total": 0.0},
    ])
    df_emp = st.data_editor(df_emp_init, use_container_width=True, num_rows="dynamic", key="ed_emp")
    df_emp_calc = calcular_filas_empresas(df_emp, precios_netos_actuales)

    m1, m2, m3 = st.columns(3)
    m1.metric("Monto Neto Empresas ($)", f"{df_emp_calc['Monto_Neto'].sum() if not df_emp_calc.empty else 0.0:,.2f}")
    m2.metric("IVA 21% Empresas ($)", f"{df_emp_calc['IVA_21'].sum() if not df_emp_calc.empty else 0.0:,.2f}")
    m3.metric("Total Empresas c/ IVA ($)", f"{df_emp_calc['Total'].sum() if not df_emp_calc.empty else 0.0:,.2f}")

    st.divider()
    st.subheader("Vacíos, stock y producción")
    df_stock_init = pd.DataFrame([
        {"Concepto": "Bidones 12L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
        {"Concepto": "Bidones 20L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
        {"Concepto": "Sifones 1,5L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
    ])
    df_stock = st.data_editor(df_stock_init, use_container_width=True, num_rows="dynamic", key="ed_stock")

    st.divider()
    if st.button("Crear / Guardar hoja diaria en Google Sheets", type="primary", use_container_width=True):
        with st.spinner("Creando hoja ordenada y actualizando RESUMEN_MES y FACTURACION_IVA..."):
            nombre_hoja, resumen = crear_hoja_diaria(
                sh=sh,
                fecha_dia=fecha_dia,
                reparto=reparto,
                personal=personal,
                df_prod=df_prod,
                comision_pct=comision_pct,
                viaticos=viaticos,
                extras=extras,
                combustible=combustible,
                efectivo_caja=efectivo_caja,
                df_billetes_calc=df_billetes_calc,
                total_billetes=total_billetes,
                df_transf=df_transf,
                df_deudas=df_deudas,
                df_cli_ef=df_cli_ef,
                df_stock=df_stock,
                df_emp_calc=df_emp_calc,
                incluir_empresas_comision=incluir_empresas_comision,
                sobrescribir=sobrescribir,
            )
            st.session_state.refresh_cierre += 1
            st.cache_data.clear()
        st.success(f"¡Listo! Se creó/actualizó la hoja **{nombre_hoja}**, **RESUMEN_MES** y **FACTURACION_IVA**.")
        st.json(resumen)

with tab5:
    st.subheader("Cierre mensual para la contadora")
    st.caption("Controlá los totales acumulados del mes y descargá el Excel ordenado listo para enviar.")

    if st.button("Actualizar datos desde Google Sheets"):
        st.session_state.refresh_cierre += 1
        st.cache_data.clear()

    try:
        cols_res, filas_res = leer_tabla_cacheada(sh, "RESUMEN_MES", ENCABEZADOS_RESUMEN, st.session_state.refresh_cierre)
        cols_iva, filas_iva = leer_tabla_cacheada(sh, "FACTURACION_IVA", ENCABEZADOS_IVA, st.session_state.refresh_cierre)

        if filas_res:
            df_res = pd.DataFrame(filas_res, columns=cols_res)
            cols_num = [
                "Rendir_Productos",
                "Comision",
                "Viaticos",
                "Extras",
                "Neto_a_Rendir",
                "Efectivo_Caja",
                "Transferencias",
                "Combustible",
                "Total_Deudas",
                "Cobros_Efectivo_Clientes",
                "Empresas_Total",
                "Empresas_Neto",
                "Empresas_IVA_21",
                "Diferencia_Sobran_Faltan",
            ]
            for c in cols_num:
                if c in df_res.columns:
                    df_res[c] = pd.to_numeric(df_res[c], errors="coerce").fillna(0.0)

            st.dataframe(df_res, use_container_width=True)

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Bruto Productos ($)", f"{df_res['Rendir_Productos'].sum():,.2f}")
            c2.metric("Comisión Total ($)", f"{df_res['Comision'].sum():,.2f}")
            c3.metric("IVA 21% Empresas ($)", f"{df_res['Empresas_IVA_21'].sum():,.2f}")
            c4.metric("Total Empresas ($)", f"{df_res['Empresas_Total'].sum():,.2f}")

            df_iva_exp = pd.DataFrame(filas_iva, columns=cols_iva) if filas_iva else pd.DataFrame(columns=cols_iva)

            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                df_res.to_excel(writer, index=False, sheet_name="Resumen_Mensual")
                df_iva_exp.to_excel(writer, index=False, sheet_name="Facturacion_IVA")

                cols_existentes = [c for c in cols_num if c in df_res.columns]
                totales = df_res[cols_existentes].sum().reset_index()
                totales.columns = ["Concepto", "Total_Mes"]
                totales.to_excel(writer, index=False, sheet_name="Totales_Control")

            st.download_button(
                label="Descargar Excel ordenado para la Contadora",
                data=buffer.getvalue(),
                file_name=f"cierre_mensual_{date.today().strftime('%m_%Y')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                use_container_width=True,
            )
        else:
            st.info("Todavía no hay días cargados en `RESUMEN_MES`. Cargá el primer día desde las pestañas 1 a 4.")
    except Exception as e:
        st.error(f"Error al leer los datos de cierre: {e}")
