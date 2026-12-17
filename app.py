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
    if "reset_id" not in st.session_state:
        st.session_state["reset_id"] = 0
    rid = st.session_state["reset_id"]

    if "mensaje_guardado" in st.session_state and st.session_state["mensaje_guardado"]:
        st.success(st.session_state["mensaje_guardado"])
        st.session_state["mensaje_guardado"] = ""

    fecha = st.date_input("Fecha", value=datetime.date.today(), key=f"fecha_{rid}")
    cliente = st.text_input("Cliente", placeholder="Ej: Flores Ruth", key=f"cliente_{rid}")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        b12 = st.number_input("Bidón 12 L", min_value=0, step=1, value=0, key=f"b12_{rid}")
    with c2:
        b20 = st.number_input("Bidón 20 L", min_value=0, step=1, value=0, key=f"b20_{rid}")
    with c3:
        soda = st.number_input("Soda", min_value=0, step=1, value=0, key=f"soda_{rid}")
    with c4:
        otro_cant = st.number_input("Otro (Cant.)", min_value=0, step=1, value=0, key=f"otro_cant_{rid}")

    otro_detalle = st.text_input("Detalle 'Otro'", placeholder="Ej: 1 DV", key=f"otro_det_{rid}")

    col_i, col_p = st.columns(2)
    with col_i:
        importe = st.number_input(
            "Importe ($)",
            min_value=0.0,
            value=0.0,
            step=500.0,
            key=f"importe_{rid}",
        )
    with col_p:
        forma_pago = st.radio(
            "Forma de pago",
            ["Efectivo", "Transferencia", "Mixto (Efectivo + Transferencia)", "Fiado"],
            horizontal=False,
            key=f"pago_{rid}",
        )

    if forma_pago == "Efectivo":
        monto_ef = float(importe)
        monto_tr = 0.0
        pagado = monto_ef
    elif forma_pago == "Transferencia":
        monto_ef = 0.0
        monto_tr = float(importe)
        pagado = monto_tr
    elif forma_pago == "Mixto (Efectivo + Transferencia)":
        m_col1, m_col2 = st.columns(2)
        with m_col1:
            monto_ef = float(
                st.number_input("Monto en Efectivo ($)", min_value=0.0, value=0.0, step=500.0, key=f"ef_{rid}")
            )
        with m_col2:
            monto_tr = float(
                st.number_input("Monto por Transferencia ($)", min_value=0.0, value=0.0, step=500.0, key=f"tr_{rid}")
            )
        pagado = round(monto_ef + monto_tr, 2)
    else:  # Fiado
        monto_ef = float(
            st.number_input("Entrega a cuenta en Efectivo ($)", min_value=0.0, value=0.0, step=500.0, key=f"ef_{rid}")
        )
        monto_tr = float(
            st.number_input("Entrega a cuenta por Transferencia ($)", min_value=0.0, value=0.0, step=500.0, key=f"tr_{rid}")
        )
        pagado = round(monto_ef + monto_tr, 2)

    referencia_productos = round(
        float((b12 * p_12l) + (b20 * p_20l) + (soda * p_soda) + (otro_cant * p_otro)),
        2,
    )
    monto_objetivo = max(float(importe), referencia_productos)
    faltante_entrega = round(max(0.0, monto_objetivo - pagado), 2)

    if forma_pago == "Fiado" or faltante_entrega > 0:
        nombre_deudor = cliente.strip() if cliente.strip() else "(Sin nombre de cliente)"
        st.warning(
            f"⚠️ **FALTA DINERO / DEUDA REGISTRADA:** a **{nombre_deudor}** le faltan "
            f"**${faltante_entrega:,.2f}** (Referencia productos: ${referencia_productos:,.2f} | "
            f"Importe: ${float(importe):,.2f} | Pagado: ${pagado:,.2f}). "
            f"Se guardará igual sin modificar el importe y quedará anotado a su nombre."
        )

    comision_venta_previa = pagado * tasa_comision
    st.caption(
        f"Referencia productos: **${referencia_productos:,.2f}** | Pagado: **${pagado:,.2f}** | "
        f"Faltante: **${faltante_entrega:,.2f}** | "
        f"Comisión ({pct_comision:.0f}% sobre pagado): **${comision_venta_previa:,.2f}**"
    )

    notas = st.text_input("Notas", placeholder="Ej: Paga el viernes / Deja bidón", key=f"notas_{rid}")

    if st.button("Guardar", use_container_width=True, key=f"btn_guardar_{rid}"):
        if not cliente.strip():
            st.warning("Ingresa el nombre del cliente.")
        elif (b12 + b20 + soda + otro_cant) == 0 and float(importe) == 0 and pagado == 0:
            st.warning("Ingresa al menos un producto o un importe.")
        else:
            fecha_str = fecha.strftime("%Y-%m-%d")
            cliente_limpio = cliente.strip()
            notas_limpias = notas.strip()

            ws_ventas.append_row(
                [
                    fecha_str,
                    cliente_limpio,
                    int(b12),
                    int(b20),
                    int(soda),
                    otro_detalle.strip(),
                    int(otro_cant),
                    float(importe),
                    float(monto_ef),
                    float(monto_tr),
                    forma_pago,
                    float(faltante_entrega),
                    notas_limpias,
                ],
                value_input_option="USER_ENTERED",
            )

            if faltante_entrega > 0 or forma_pago == "Fiado":
                ws_deudas.append_row(
                    [
                        fecha_str,
                        cliente_limpio,
                        float(monto_objetivo),
                        float(pagado),
                        float(faltante_entrega),
                        forma_pago,
                        notas_limpias,
                    ],
                    value_input_option="USER_ENTERED",
                )

            st.cache_resource.clear()
            st.session_state["reset_id"] = rid + 1
            if faltante_entrega > 0:
                st.session_state["mensaje_guardado"] = (
                    f"Guardado — Falta **${faltante_entrega:,.2f}** a nombre de **{cliente_limpio}**."
                )
            else:
                st.session_state["mensaje_guardado"] = (
                    f"Guardado: {cliente_limpio} — Pagado: ${pagado:,.2f}"
                )
            st.rerun()

# --- PESTAÑA 2: CONTROL DIARIO Y CIERRE DE CAJA ---
with tab2:
    fecha_ver = st.date_input("Día a revisar", value=datetime.date.today(), key="dia_ver")
    registros = ws_ventas.get_all_records()

    if not registros:
        st.info("Todavía no hay entregas registradas.")
    else:
        df = pd.DataFrame(registros)
        df.columns = [str(c).strip() for c in df.columns]

        for col in COLUMNAS_VENTAS:
            if col not in df.columns:
                df[col] = "" if col in ["Fecha", "Cliente", "Otro_Detalle", "Forma_Pago", "Notas"] else 0

        df_dia = df[df["Fecha"].astype(str).str.strip() == fecha_ver.strftime("%Y-%m-%d")].copy()

        if df_dia.empty:
            st.info("Sin movimientos en la fecha elegida.")
        else:
            for col in ["Bidón 12 L", "Bidón 20 L", "Soda", "Otro_Cant", "Importe", "Efectivo", "Transferencia", "Faltante"]:
                df_dia[col] = pd.to_numeric(df_dia[col], errors="coerce").fillna(0)

            df_dia["Pagado"] = (df_dia["Efectivo"] + df_dia["Transferencia"]).round(2)
            df_dia[f"Comisión ({pct_comision:.0f}%)"] = (df_dia["Pagado"] * tasa_comision).round(2)

            st.dataframe(df_dia, use_container_width=True, hide_index=True)

            t12 = int(df_dia["Bidón 12 L"].sum())
            t20 = int(df_dia["Bidón 20 L"].sum())
            tsoda = int(df_dia["Soda"].sum())
            totro = int(df_dia["Otro_Cant"].sum())

            ef = float(df_dia["Efectivo"].sum())
            tr = float(df_dia["Transferencia"].sum())
            tot_pagado = float(round(ef + tr, 2))
            tot_importe = float(df_dia["Importe"].sum())
            tot_faltante_dia = float(df_dia["Faltante"].sum())
            tot_comision = float(round(tot_pagado * tasa_comision, 2))
            neto_a_rendir = float(round(tot_pagado - tot_comision, 2))

            control = pd.DataFrame(
                [
                    {"Producto": "Bidón 12 L", "Cantidad": t12, "Precio ref.": p_12l, "Subtotal ref.": t12 * p_12l},
                    {"Producto": "Bidón 20 L", "Cantidad": t20, "Precio ref.": p_20l, "Subtotal ref.": t20 * p_20l},
                    {"Producto": "Soda", "Cantidad": tsoda, "Precio ref.": p_soda, "Subtotal ref.": tsoda * p_soda},
                    {"Producto": "Otro", "Cantidad": totro, "Precio ref.": p_otro, "Subtotal ref.": totro * p_otro},
                    {"Producto": "Total", "Cantidad": t12 + t20 + tsoda + totro, "Precio ref.": None, "Subtotal ref.": tot_importe},
                ]
            )
            st.subheader("Control por producto")
            st.dataframe(control, use_container_width=True, hide_index=True)

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Efectivo", f"${ef:,.2f}")
            m2.metric("Transferencia", f"${tr:,.2f}")
            m3.metric("Total pagado", f"${tot_pagado:,.2f}")
            m4.metric(f"Comisión ({pct_comision:.0f}%)", f"${tot_comision:,.2f}")
            m5.metric("Faltante en entregas", f"${tot_faltante_dia:,.2f}")

            if tot_faltante_dia > 0:
                deudores_hoy = df_dia[df_dia["Faltante"] > 0][["Cliente", "Importe", "Pagado", "Faltante", "Forma_Pago"]]
                st.warning("Clientes con faltante / deuda en este día:")
                st.dataframe(deudores_hoy, use_container_width=True, hide_index=True)

            st.divider()
            st.subheader("Cierre de caja")

            total_rendido = st.number_input(
                "Total rendido / entregado en caja ($)",
                min_value=0.0,
                value=neto_a_rendir,
                step=500.0,
            )

            diferencia_caja = round(neto_a_rendir - float(total_rendido), 2)
            faltante_cierre = max(0.0, diferencia_caja)
            sobrante_cierre = max(0.0, -diferencia_caja)

            c_f1, c_f2 = st.columns(2)
            with c_f1:
                if faltante_cierre > 0:
                    st.error(f"🚨 **FALTANTE DE CAJA: ${faltante_cierre:,.2f}**")
                else:
                    st.success("✅ **Faltante de caja: $0.00**")
            with c_f2:
                if sobrante_cierre > 0:
                    st.info(f"➕ Sobrante de caja: **${sobrante_cierre:,.2f}**")
                else:
                    st.caption("Sin sobrante.")

            if st.button("Guardar cierre en Google Sheets", use_container_width=True):
                ws_cierre.append_row(
                    [
                        fecha_ver.strftime("%Y-%m-%d"),
                        float(tot_pagado),
                        float(tot_comision),
                        float(neto_a_rendir),
                        float(total_rendido),
                        float(faltante_cierre),
                        float(sobrante_cierre),
                    ],
                    value_input_option="USER_ENTERED",
                )
                st.cache_resource.clear()
                st.success(f"Cierre guardado — Faltante de caja: **${faltante_cierre:,.2f}**")

# --- PESTAÑA 3: DEUDAS / FALTANTES ---
with tab3:
    st.subheader("Registro de clientes a los que les faltó dinero / Fiados")
    deudas_reg = ws_deudas.get_all_records()
    if not deudas_reg:
        st.info("No hay faltantes ni fiados registrados todavía.")
    else:
        df_deudas = pd.DataFrame(deudas_reg)
        st.dataframe(df_deudas, use_container_width=True, hide_index=True)
        if "Faltante" in df_deudas.columns:
            df_deudas["Faltante"] = pd.to_numeric(df_deudas["Faltante"], errors="coerce").fillna(0)
            st.metric("Total acumulado de faltantes / fiados", f"${df_deudas['Faltante'].sum():,.2f}")
            
