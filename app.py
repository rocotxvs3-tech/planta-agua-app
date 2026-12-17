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
    "Forma_Pago",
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


try:
    sh = conectar_sheets()
    ws_ventas = sh.worksheet("Ventas")
    ws_cierre = sh.worksheet("Cierre")
except Exception as e:
    st.error(f"Error al conectar con Google Sheets: {e}")
    st.stop()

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

        importe_esperado_form = float(
            (b12 * p_12l) + (b20 * p_20l) + (soda * p_soda) + (otro_cant * p_otro)
        )

        col_i, col_p = st.columns(2)
        with col_i:
            importe = st.number_input(
                "Importe ($)",
                min_value=0.0,
                value=importe_esperado_form,
                step=500.0,
            )
        with col_p:
            pago = st.radio("Forma de pago", ["Efectivo", "Transferencia"], horizontal=True)

        faltante_form = max(0.0, importe_esperado_form - float(importe))
        if importe_esperado_form > 0 and float(importe) < importe_esperado_form:
            st.warning(
                f"⚠️ Importe menor al esperado (${importe_esperado_form:,.2f}). "
                f"Faltante: **${faltante_form:,.2f}**"
            )
            confirmar_faltante = st.checkbox(
                "Confirmar que quiero guardar esta entrega con importe faltante / en $0"
            )
        else:
            confirmar_faltante = True

        comision_venta_previa = float(importe) * tasa_comision
        st.caption(
            f"Importe esperado: **${importe_esperado_form:,.2f}** | "
            f"Comisión estimada ({pct_comision:.0f}%): **${comision_venta_previa:,.2f}**"
        )

        notas = st.text_input("Notas", placeholder="Opcional")
        enviar = st.form_submit_button("Guardar", use_container_width=True)

        if enviar:
            if not cliente.strip():
                st.warning("Ingresa el nombre del cliente.")
            elif (b12 + b20 + soda + otro_cant) == 0 and float(importe) == 0:
                st.warning("Ingresa al menos un producto o importe.")
            elif importe_esperado_form > 0 and float(importe) < importe_esperado_form and not confirmar_faltante:
                st.error("Marca la casilla de confirmación para guardar con importe faltante.")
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
                if faltante_form > 0:
                    st.success(
                        f"Guardado: {cliente.strip()} — Cobrado: ${float(importe):,.2f} "
                        f"(Faltante: ${faltante_form:,.2f})"
                    )
                else:
                    st.success(
                        f"Guardado: {cliente.strip()} — Importe: ${float(importe):,.2f} "
                        f"(Comisión: ${comision_venta_previa:,.2f})"
                    )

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
            for col in ["Bidón 12 L", "Bidón 20 L", "Soda", "Otro_Cant", "Importe"]:
                df_dia[col] = pd.to_numeric(df_dia[col], errors="coerce").fillna(0)

            df_dia["Importe esperado"] = (
                df_dia["Bidón 12 L"] * p_12l
                + df_dia["Bidón 20 L"] * p_20l
                + df_dia["Soda"] * p_soda
                + df_dia["Otro_Cant"] * p_otro
            ).round(2)
            df_dia["Faltante"] = (df_dia["Importe esperado"] - df_dia["Importe"]).clip(lower=0).round(2)
            df_dia[f"Comisión ({pct_comision:.0f}%)"] = (df_dia["Importe"] * tasa_comision).round(2)

            columnas_mostrar = COLUMNAS_VENTAS + [
                "Importe esperado",
                "Faltante",
                f"Comisión ({pct_comision:.0f}%)",
            ]
            st.dataframe(df_dia[columnas_mostrar], use_container_width=True, hide_index=True)

            t12 = int(df_dia["Bidón 12 L"].sum())
            t20 = int(df_dia["Bidón 20 L"].sum())
            tsoda = int(df_dia["Soda"].sum())
            totro = int(df_dia["Otro_Cant"].sum())

            ef = df_dia[df_dia["Forma_Pago"].astype(str).str.strip() == "Efectivo"]["Importe"].sum()
            tr = df_dia[df_dia["Forma_Pago"].astype(str).str.strip() == "Transferencia"]["Importe"].sum()
            tot = df_dia["Importe"].sum()
            tot_esperado = df_dia["Importe esperado"].sum()
            tot_faltante = df_dia["Faltante"].sum()
            tot_comision = df_dia[f"Comisión ({pct_comision:.0f}%)"].sum()

            control = pd.DataFrame(
                [
                    {"Producto": "Bidón 12 L", "Cantidad": t12, "Precio unitario": p_12l, "Total esperado": t12 * p_12l},
                    {"Producto": "Bidón 20 L", "Cantidad": t20, "Precio unitario": p_20l, "Total esperado": t20 * p_20l},
                    {"Producto": "Soda", "Cantidad": tsoda, "Precio unitario": p_soda, "Total esperado": tsoda * p_soda},
                    {"Producto": "Otro", "Cantidad": totro, "Precio unitario": p_otro, "Total esperado": totro * p_otro},
                    {
                        "Producto": "Total",
                        "Cantidad": t12 + t20 + tsoda + totro,
                        "Precio unitario": None,
                        "Total esperado": tot_esperado,
                    },
                ]
            )
            st.subheader("Control por producto")
            st.dataframe(control, use_container_width=True, hide_index=True)

            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Efectivo", f"${ef:,.2f}")
            m2.metric("Transferencia", f"${tr:,.2f}")
            m3.metric("Total cobrado", f"${tot:,.2f}")
            m4.metric(f"Comisión ({pct_comision:.0f}%)", f"${tot_comision:,.2f}")
            m5.metric("Faltante del día", f"${tot_faltante:,.2f}")

            st.subheader("Comisión / Faltante del cierre")
            comision_cierre = st.number_input(
                "Monto a registrar en cierre ($)",
                value=float(round(tot_comision, 2)),
                step=100.0,
            )
            if st.button("Guardar cierre"):
                ws_cierre.append_row(
                    [
                        fecha_ver.strftime("%Y-%m-%d"),
                        float(comision_cierre),
                        float(ef),
                        float(tr),
                        float(tot),
                    ],
                    value_input_option="USER_ENTERED",
                )
                st.success("Cierre guardado en 'Cierre'.")
