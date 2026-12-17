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

st.set_page_config(page_title="Planta de Agua — Carga Diaria", layout="wide")
st.title("Control Diario de Repartos y Cierre Contable")
st.caption("Carga diaria en Google Sheets + descarga mensual ordenada para la contadora.")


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
        "Facturacion_Total",
        "Facturacion_Neto",
        "Facturacion_IVA_21",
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
    encabezados = ["Fecha", "Hoja_Dia", "Cliente", "A12L", "A20L", "S1_5L", "S650ml", "Total", "Monto_Neto", "IVA_21"]
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=200, cols=len(encabezados) + 2)
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")
    return ws, encabezados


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


def registrar_facturacion_iva(sh, fecha_dia: date, nombre_hoja: str, df_iva: pd.DataFrame):
    if df_iva.empty:
        return
    ws, encabezados = obtener_o_crear_hoja_iva(sh)
    if not ws.get_all_values():
        ws.update("A1", [encabezados], value_input_option="USER_ENTERED")

    filas_nuevas = []
    for _, r in df_iva.iterrows():
        cliente = str(r.get("Cliente", "")).strip()
        total = float(pd.to_numeric(r.get("Total", 0), errors="coerce") or 0)
        if not cliente and total == 0:
            continue
        neto = round(total / 1.21, 2)
        iva = round(total - neto, 2)
        filas_nuevas.append([
            str(fecha_dia),
            nombre_hoja,
            cliente,
            float(pd.to_numeric(r.get("A12L", 0), errors="coerce") or 0),
            float(pd.to_numeric(r.get("A20L", 0), errors="coerce") or 0),
            float(pd.to_numeric(r.get("S1_5L", 0), errors="coerce") or 0),
            float(pd.to_numeric(r.get("S650ml", 0), errors="coerce") or 0),
            total,
            neto,
            iva,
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
    df_iva: pd.DataFrame,
    sobrescribir: bool = True,
):
    nombre_hoja = fecha_dia.strftime("%d%m")

    try:
        ws_existente = sh.worksheet(nombre_hoja)
        if sobrescribir:
            sh.del_worksheet(ws_existente)
            ws = sh.add_worksheet(title=nombre_hoja, rows=140, cols=16)
        else:
            ws = ws_existente
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre_hoja, rows=140, cols=16)

    # Cálculos de productos
    df_prod = df_prod.copy()
    df_prod["Saldo"] = (
        df_prod["Inicial"].fillna(0)
        + df_prod["1° Recarga"].fillna(0)
        + df_prod["2° Recarga"].fillna(0)
        - df_prod["Final"].fillna(0)
    )
    df_prod["Rendir"] = df_prod["Saldo"] * df_prod["Precio Vta"].fillna(0)

    total_bruto = float(df_prod["Rendir"].sum())
    comision_monto = round(total_bruto * (comision_pct / 100.0), 2)
    total_gastos = round(comision_monto + viaticos + extras + combustible, 2)
    neto_a_rendir = round(total_bruto - total_gastos, 2)

    df_transf_ok = df_transf.dropna(how="all").copy()
    total_transf = float(pd.to_numeric(df_transf_ok["Monto"], errors="coerce").fillna(0).sum()) if not df_transf_ok.empty else 0.0

    df_deudas_ok = df_deudas.dropna(how="all").copy()
    total_deudas = float(pd.to_numeric(df_deudas_ok["Deuda"], errors="coerce").fillna(0).sum()) if not df_deudas_ok.empty else 0.0

    df_iva_ok = df_iva.dropna(how="all").copy()
    fact_total = float(pd.to_numeric(df_iva_ok["Total"], errors="coerce").fillna(0).sum()) if not df_iva_ok.empty else 0.0
    fact_neto = round(fact_total / 1.21, 2)
    fact_iva = round(fact_total - fact_neto, 2)

    diferencia = round((efectivo_caja + total_transf) - neto_a_rendir, 2)

    # Armado ordenado de la hoja diaria
    filas = [
        ["FECHA", str(fecha_dia), "HOJA", nombre_hoja, "REPARTO", reparto, "PERSONAL", personal],
        [],
        ["=== 1. RENDICION DE PRODUCTOS ==="],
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

    filas += [
        [],
        ["=== 2. CAJA, GASTOS Y CONTROL ==="],
        ["Concepto", "Monto", "Detalle"],
        ["Comisión por venta", comision_monto, f"{comision_pct}%"],
        ["Viáticos", viaticos, ""],
        ["Combustible", combustible, ""],
        ["Extras", extras, ""],
        ["Total Gastos", total_gastos, ""],
        ["Neto a Rendir", neto_a_rendir, "Bruto - Gastos"],
        ["Total Efectivo en Caja", efectivo_caja, ""],
        ["Total Transferencias", total_transf, ""],
        ["Diferencia (Sobran + / Faltan -)", diferencia, ""],
        [],
        ["=== 3. TRANSFERENCIAS ==="],
        ["Cliente / Concepto", "Monto"],
    ]
    if not df_transf_ok.empty:
        for _, r in df_transf_ok.iterrows():
            filas.append([str(r.get("Cliente", "")), float(pd.to_numeric(r.get("Monto", 0), errors="coerce") or 0)])
    else:
        filas.append(["Sin movimientos", 0])

    filas += [
        [],
        ["=== 4. DEUDAS DEL DIA ==="],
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
        ["=== 5. VACIOS, STOCK Y PRODUCCION ==="],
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
        ["=== 6. FACTURACION A (IVA 21%) ==="],
        ["Cliente", "A12L", "A20L", "S1.5L", "S650ml", "Total", "Monto Neto", "IVA 21%"],
    ]
    if not df_iva_ok.empty and fact_total > 0:
        for _, r in df_iva_ok.iterrows():
            tot = float(pd.to_numeric(r.get("Total", 0), errors="coerce") or 0)
            if tot == 0 and not str(r.get("Cliente", "")).strip():
                continue
            net = round(tot / 1.21, 2)
            iva_v = round(tot - net, 2)
            filas.append([
                str(r.get("Cliente", "")),
                float(pd.to_numeric(r.get("A12L", 0), errors="coerce") or 0),
                float(pd.to_numeric(r.get("A20L", 0), errors="coerce") or 0),
                float(pd.to_numeric(r.get("S1_5L", 0), errors="coerce") or 0),
                float(pd.to_numeric(r.get("S650ml", 0), errors="coerce") or 0),
                tot,
                net,
                iva_v,
            ])
        filas.append(["TOTAL FACTURACION A", "", "", "", "", fact_total, fact_neto, fact_iva])
    else:
        filas.append(["Sin facturas A", 0, 0, 0, 0, 0, 0, 0])

    ws.update("A1", filas, value_input_option="USER_ENTERED")

    # Actualización de las pestañas acumuladas del mes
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
        "Facturacion_Total": fact_total,
        "Facturacion_Neto": fact_neto,
        "Facturacion_IVA_21": fact_iva,
        "Diferencia_Sobran_Faltan": diferencia,
    }
    actualizar_resumen_mes(sh, resumen_row)
    registrar_facturacion_iva(sh, fecha_dia, nombre_hoja, df_iva_ok)

    return nombre_hoja, resumen_row


# ------------------------------------------------------------------------------
# Interfaz de Streamlit
# ------------------------------------------------------------------------------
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
    st.write("**Pestañas actuales:**")
    hojas_actuales = [w.title for w in sh.worksheets()]
    st.caption(", ".join(hojas_actuales) if hojas_actuales else "Sin pestañas aún")

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1. Rendición de Productos",
    "2. Caja y Gastos",
    "3. Transferencias y Deudas",
    "4. Stock, IVA y Guardar",
    "5. Cierre / Contadora",
])

with tab1:
    st.subheader("Carga de mercadería y recargas")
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
    st.subheader("Gastos y control de caja")
    c1, c2, c3, c4 = st.columns(4)
    comision_pct = c1.number_input("Comisión (%)", min_value=0.0, max_value=100.0, value=20.0, step=1.0)
    viaticos = c2.number_input("Viáticos ($)", min_value=0.0, value=7500.0, step=500.0)
    combustible = c3.number_input("Combustible ($)", min_value=0.0, value=0.0, step=1000.0)
    extras = c4.number_input("Extras ($)", min_value=0.0, value=0.0, step=500.0)

    efectivo_caja = st.number_input("Total Efectivo en Caja ($)", min_value=0.0, value=0.0, step=1000.0)

with tab3:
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
    st.subheader("Vacíos, stock y producción")
    df_stock_init = pd.DataFrame([
        {"Concepto": "Bidones 12L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
        {"Concepto": "Bidones 20L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
        {"Concepto": "Sifones 1,5L", "Vacíos Recup.": 0, "Stock Vacío": 0, "Stock Empresa": 0, "Dañados": 0, "Producido": 0},
    ])
    df_stock = st.data_editor(df_stock_init, use_container_width=True, num_rows="dynamic", key="ed_stock")

    st.subheader("Facturación A / IVA 21% (ej. Los Lapachos / Los Coaties)")
    df_iva_init = pd.DataFrame([
        {"Cliente": "LOS LAPACHOS", "A12L": 0, "A20L": 0, "S1_5L": 0, "S650ml": 0, "Total": 0.0}
    ])
    df_iva = st.data_editor(df_iva_init, use_container_width=True, num_rows="dynamic", key="ed_iva")

    tot_iva_prev = float(pd.to_numeric(df_iva["Total"], errors="coerce").fillna(0).sum())
    neto_prev = round(tot_iva_prev / 1.21, 2)
    st.caption(f"Cálculo rápido — **Neto:** ${neto_prev:,.2f} | **IVA 21%:** ${tot_iva_prev - neto_prev:,.2f}")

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
                df_transf=df_transf,
                df_deudas=df_deudas,
                df_stock=df_stock,
                df_iva=df_iva,
                sobrescribir=sobrescribir,
            )
        st.success(f"¡Listo! Se creó/actualizó la hoja **{nombre_hoja}**, **RESUMEN_MES** y **FACTURACION_IVA**.")
        st.json(resumen)

with tab5:
    st.subheader("Cierre mensual para la contadora")
    st.caption("Controlá los totales acumulados del mes y descargá el Excel ordenado listo para enviar.")

    try:
        ws_res, _ = obtener_o_crear_hoja_resumen(sh)
        datos_res = ws_res.get_all_values()

        ws_iva, _ = obtener_o_crear_hoja_iva(sh)
        datos_iva = ws_iva.get_all_values()

        if len(datos_res) > 1:
            df_res = pd.DataFrame(datos_res[1:], columns=datos_res[0])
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
                "Facturacion_Total",
                "Facturacion_Neto",
                "Facturacion_IVA_21",
                "Diferencia_Sobran_Faltan",
            ]
            for c in cols_num:
                if c in df_res.columns:
                    df_res[c] = pd.to_numeric(df_res[c], errors="coerce").fillna(0.0)

            st.dataframe(df_res, use_container_width=True)

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Bruto Productos ($)", f"{df_res['Rendir_Productos'].sum():,.2f}")
            c2.metric("Neto a Rendir ($)", f"{df_res['Neto_a_Rendir'].sum():,.2f}")
            c3.metric("Transferencias ($)", f"{df_res['Transferencias'].sum():,.2f}")
            c4.metric("IVA 21% Acumulado ($)", f"{df_res['Facturacion_IVA_21'].sum():,.2f}")

            df_iva_exp = pd.DataFrame(datos_iva[1:], columns=datos_iva[0]) if len(datos_iva) > 1 else pd.DataFrame(columns=["Fecha", "Hoja_Dia", "Cliente", "A12L", "A20L", "S1_5L", "S650ml", "Total", "Monto_Neto", "IVA_21"])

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
