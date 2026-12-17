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


@st.cache_resource
def conectar_sheets():
    creds = Credentials.from_service_account_info(
        st.secrets["gcp_service_account"],
        scopes=SCOPES,
    )
    client = gspread.authorize(creds)
    return client.open_by_key(st.secrets["SHEET_ID"])


try:
    sh = conectar_sheets()
    ws_ventas = sh.worksheet("Ventas")
    ws_cierre = sh.worksheet("Cierre")
except Exception as e:
    st.error(f"Error al conectar con Google Sheets: {e}")
    st.stop()

# Precios unitarios desde la barra lateral
st.sidebar.header("Precios unitarios ($)")
p_12l = st.sidebar.number_input("Bidón 12 L", min_value=0, value=4500, step=500)
p_20l = st.sidebar.number_input("Bidón 20 L", min_value=0, value=7500, step=500)
p_soda = st.sidebar.number_input("Soda", min_value=0, value=2000, step=100)
p_otro = st.sidebar.number_input("Otro", min_value=0, value=0, step=100)

st.title("💧 Planta de Agua — Planilla Diaria")
tab1, tab2 = st.tabs(["Cargar entrega", "Control diario"])

with tab1:
    fecha = st.date_input("Fecha", value=datetime.date.today())

    with st.form("form_entrega", clear_on_submit=True):
        cliente = st.text_input("Cliente", placeholder="Ej: Flores Ruth")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            b12 = st.number_input("Bidón 12 L", min_value=0, step=1, value=0)
        with c2:
            b20 = st.number_input("Bidón 20 L", min_value=0, step=1, value=0)
        with c3:
            soda = st.number_input("Soda", min_value=0, step=1, value=0)
        with c4:
            otro_cant = st.number_input("Otro (Cant.)", min_value=0, step=1, value=0)

        otro_detalle = st.text_input("Detalle 'Otro'", placeholder="Ej: 1 DV")

        calc = (b12 * p_12l) + (b20 * p_20l) + (soda * p_soda) + (otro_cant * p_otro)
        col_i, col_p = st.columns(2)
        with col_i:
            importe = st.number_input("Importe ($)", min_value=0.0, value=float(calc), step=500.0)
        with col_p:
            pago = st.radio("Forma de pago", ["Efectivo", "Transferencia"], horizontal=True)

        notas = st.text_input("Notas", placeholder="Opcional")
        enviar = st.form_submit_button("Guardar", use_container_width=True)

        if enviar:
            if not cliente.strip():
                st.warning("Ingresa el nombre del cliente.")
            elif (b12 + b20 + soda + otro_cant) == 0 and importe == 0:
                st.warning("Ingresa al menos un producto o importe.")
            else:
                ws_ventas.append_row(
                    [
                        fecha.strftime("%Y-%m-%d"),
                        cliente.strip(),
                        int(b12),
                        int(b20),
                        int(soda),
                        otro_detalle.strip(),
                        int(otro_cant),
                        float(importe),
                        pago,
                        notas.strip(),
                    ],
                    value_input_option="USER_ENTERED",
                )
                st.cache_resource.clear()
                st.success(f"Guardado: {cliente.strip()}")

with tab2:
    fecha_ver = st.date_input("Día a revisar", value=datetime.date.today(), key="dia_ver")
    registros = ws_ventas.get_all_records()

    if not registros:
        st.info("Todavía no hay entregas registradas.")
    else:
        df = pd.DataFrame(registros)
        df_dia = df[df["Fecha"].astype(str) == fecha_ver.strftime("%Y-%m-%d")].copy()

        if df_dia.empty:
            st.info("Sin movimientos en la fecha elegida.")
        else:
            st.dataframe(df_dia, use_container_width=True, hide_index=True)

            for col in ["Bidón 12 L", "Bidón 20 L", "Soda", "Otro_Cant", "Importe"]:
                df_dia[col] = pd.to_numeric(df_dia[col], errors="coerce").fillna(0)

            t12 = int(df_dia["Bidón 12 L"].sum())
            t20 = int(df_dia["Bidón 20 L"].sum())
            tsoda = int(df_dia["Soda"].sum())
            totro = int(df_dia["Otro_Cant"].sum())

            ef = df_dia[df_dia["Forma_Pago"] == "Efectivo"]["Importe"].sum()
            tr = df_dia[df_dia["Forma_Pago"] == "Transferencia"]["Importe"].sum()
            tot = df_dia["Importe"].sum()

            control = pd.DataFrame(
                [
                    {"Producto": "Bidón 12 L", "Cantidad": t12, "Precio unitario": p_12l, "Total": t12 * p_12l},
                    {"Producto": "Bidón 20 L", "Cantidad": t20, "Precio unitario": p_20l, "Total": t20 * p_20l},
                    {"Producto": "Soda", "Cantidad": tsoda, "Precio unitario": p_soda, "Total": tsoda * p_soda},
                    {"Producto": "Otro", "Cantidad": totro, "Precio unitario": p_otro, "Total": totro * p_otro},
                    {"Producto": "Total", "Cantidad": t12 + t20 + tsoda + totro, "Precio unitario": "", "Total": tot},
                ]
            )
            st.subheader("Control por producto")
            st.dataframe(control, use_container_width=True, hide_index=True)

            m1, m2, m3 = st.columns(3)
            m1.metric("Efectivo", f"${ef:,.2f}")
            m2.metric("Transferencia", f"${tr:,.2f}")
            m3.metric("Total", f"${tot:,.2f}")

            st.subheader("Comisión / Faltante")
            comision = st.number_input("Monto ($)", value=0.0, step=100.0)
            if st.button("Guardar cierre"):
                ws_cierre.append_row(
                    [
                        fecha_ver.strftime("%Y-%m-%d"),
                        float(comision),
                        float(ef),
                        float(tr),
                        float(tot),
                    ],
                    value_input_option="USER_ENTERED",
                )
                st.success("Cierre guardado en 'Cierre'.")
              
