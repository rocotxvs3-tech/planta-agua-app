"""
app.py
Interfaz Streamlit para gestión de Clientes (Los Lapachos, AB, etc.),
tablas de reparto separadas por cliente, producción, recuperación y stock de bidones.
"""

import os
from datetime import date
import pandas as pd
import streamlit as st

from control_bidones import GestorBidones
from storage_backend import (
    AlmacenamientoCSVLocal,
    AlmacenamientoGoogleDrive,
    cargar_creds_desde_entorno,
)


st.set_page_config(
    page_title="Control de Bidones",
    page_icon="💧",
    layout="wide",
)


def _obtener_config_drive():
    folder_id = ""
    creds_dict = None

    try:
        if "drive" in st.secrets:
            folder_id = str(st.secrets["drive"].get("folder_id", "")).strip()
        if not folder_id and "DRIVE_FOLDER_ID" in st.secrets:
            folder_id = str(st.secrets["DRIVE_FOLDER_ID"]).strip()
        if "gcp_service_account" in st.secrets:
            creds_dict = dict(st.secrets["gcp_service_account"])
    except Exception:
        pass

    if not folder_id:
        folder_id = os.getenv("DRIVE_FOLDER_ID", "").strip()
    if not creds_dict:
        creds_dict = cargar_creds_desde_entorno()

    return folder_id, creds_dict


@st.cache_resource
def obtener_gestor() -> GestorBidones:
    folder_id, creds_dict = _obtener_config_drive()
    if folder_id and creds_dict:
        storage = AlmacenamientoGoogleDrive(
            folder_id=folder_id,
            service_account_info=creds_dict,
            cache_dir="data",
        )
        return GestorBidones(data_dir="data", storage=storage)

    storage = AlmacenamientoCSVLocal(data_dir="data")
    return GestorBidones(data_dir="data", storage=storage)


def df_seguro(filas, columnas=None):
    if not filas:
        return pd.DataFrame(columns=columnas or [])
    return pd.DataFrame(filas)


def main() -> None:
    gestor = obtener_gestor()
    usa_drive = isinstance(gestor.storage, AlmacenamientoGoogleDrive)

    st.title("💧 Control de Bidones — Producción, Stock y Repartos")
    st.caption(
        "Modo activo: **Google Drive sincronizado**"
        if usa_drive
        else "Modo activo: **CSV Local (`data/`)** — Configurá `st.secrets` o `DRIVE_FOLDER_ID` para usar Google Drive."
    )

    stock = gestor.obtener_stock()
    total_stock = sum(stock.values())

    with st.sidebar:
        st.header("📦 Stock Actual")
        st.metric("Vacíos", stock["VACIOS"])
        st.metric("Llenos", stock["LLENOS"])
        st.metric("Recuperados", stock["RECUPERADOS"])
        st.metric("Total en planta", total_stock)

        if usa_drive:
            st.divider()
            st.subheader("☁️ Google Drive")
            if st.button("🔄 Sincronizar desde Drive", use_container_width=True):
                try:
                    for arch in [
                        "clientes.csv",
                        "repartos.csv",
                        "produccion.csv",
                        "recuperacion.csv",
                        "stock_actual.csv",
                    ]:
                        gestor.storage.descargar_a_local(arch)
                    st.success("Datos sincronizados desde Drive.")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.divider()
        with st.expander("⚙️ Ajustar stock inicial / conteo físico"):
            with st.form("form_ajuste_stock"):
                v_ini = st.number_input("Vacíos", min_value=0, value=int(stock["VACIOS"]), step=1)
                l_ini = st.number_input("Llenos", min_value=0, value=int(stock["LLENOS"]), step=1)
                r_ini = st.number_input("Recuperados", min_value=0, value=int(stock["RECUPERADOS"]), step=1)
                if st.form_submit_button("Guardar ajuste"):
                    try:
                        gestor.ajustar_stock_inicial(int(v_ini), int(l_ini), int(r_ini))
                        st.success("Stock actualizado.")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

        st.divider()
        st.subheader("📤 Exportar tablas")
        if st.button("Generar CSV por cliente", use_container_width=True):
            try:
                rutas = gestor.exportar_tablas_por_cliente()
                st.success(f"Exportados {len(rutas)} archivo(s) en `data/tablas_clientes/`.")
            except Exception as e:
                st.error(str(e))

    tab_resumen, tab_clientes, tab_repartos, tab_produccion, tab_recuperacion = st.tabs(
        [
            "📊 Resumen General",
            "👥 Clientes",
            "🚚 Repartos por Cliente",
            "🏭 Producción",
            "♻️ Recuperación",
        ]
    )

    with tab_resumen:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Bidones Vacíos", stock["VACIOS"])
        c2.metric("Bidones Llenos", stock["LLENOS"])
        c3.metric("Bidones Recuperados", stock["RECUPERADOS"])
        c4.metric("Total Planta", total_stock)

        st.subheader("Resumen de saldos por cliente")
        clientes = gestor.listar_clientes()
        resumenes = []
        for c in clientes:
            nombre = c["nombre_cliente"]
            r = gestor.resumen_cliente(nombre)
            resumenes.append(
                {
                    "ID Cliente": c["id_cliente"],
                    "Cliente": nombre,
                    "Movimientos": r["movimientos"],
                    "Llenos Entregados": r["llenos_entregados"],
                    "Vacíos Retirados": r["vacios_retirados"],
                    "Recuperados Ingresados": r["recuperados_ingresados"],
                    "Saldo en Cliente": r["saldo_bidones_en_cliente"],
                }
            )
        st.dataframe(df_seguro(resumenes), use_container_width=True, hide_index=True)

        st.subheader("Todos los movimientos de reparto (tabla maestra)")
        st.dataframe(
            df_seguro(
                gestor.listar_repartos(),
                [
                    "id_reparto",
                    "fecha",
                    "cliente",
                    "llenos_entregados",
                    "vacios_retirados",
                    "recuperados_ingresados",
                    "remito",
                    "observaciones",
                ],
            ),
            use_container_width=True,
            hide_index=True,
        )

    with tab_clientes:
        col_form, col_tabla = st.columns([1, 2])
        with col_form:
            st.subheader("Agregar cliente")
            with st.form("form_nuevo_cliente", clear_on_submit=True):
                nombre_cli = st.text_input("Nombre del cliente", placeholder="Ej: Los Lapachos, AB, etc.")
                notas_cli = st.text_area("Notas / observaciones", placeholder="Dirección, contacto, referencia...")
                if st.form_submit_button("Guardar cliente", use_container_width=True):
                    try:
                        creado = gestor.agregar_cliente(nombre_cli, notas_cli)
                        st.success(f"Cliente listo: {creado['id_cliente']} - {creado['nombre_cliente']}")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

        with col_tabla:
            st.subheader("Clientes registrados")
            st.dataframe(
                df_seguro(gestor.listar_clientes(), ["id_cliente", "nombre_cliente", "activo", "notas"]),
                use_container_width=True,
                hide_index=True,
            )

    with tab_repartos:
        st.subheader("Registrar nuevo reparto")
        nombres_clientes = [c["nombre_cliente"] for c in gestor.listar_clientes()]

        with st.form("form_reparto", clear_on_submit=True):
            rc1, rc2, rc3 = st.columns(3)
            with rc1:
                cli_sel = st.selectbox("Cliente", options=nombres_clientes)
                fecha_rep = st.date_input("Fecha", value=date.today())
            with rc2:
                llenos_ent = st.number_input("Llenos entregados", min_value=0, value=0, step=1)
                vacios_ret = st.number_input("Vacíos retirados", min_value=0, value=0, step=1)
            with rc3:
                recup_ing = st.number_input("Recuperados ingresados", min_value=0, value=0, step=1)
                remito_rep = st.text_input("Remito / Guía", placeholder="Ej: R-0001")
            obs_rep = st.text_input("Observaciones (opcional)")

            if st.form_submit_button("Registrar reparto", use_container_width=True):
                try:
                    reg = gestor.registrar_reparto(
                        cliente=cli_sel,
                        llenos_entregados=int(llenos_ent),
                        vacios_retirados=int(vacios_ret),
                        recuperados_ingresados=int(recup_ing),
                        remito=remito_rep,
                        fecha=fecha_rep.isoformat(),
                        observaciones=obs_rep,
                    )
                    st.success(f"Reparto registrado: {reg['id_reparto']} ({reg['cliente']})")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.divider()
        st.subheader("Tablas de reparto separadas por cliente")

        if nombres_clientes:
            subtabs = st.tabs(nombres_clientes)
            for idx, nombre_cli in enumerate(nombres_clientes):
                with subtabs[idx]:
                    res = gestor.resumen_cliente(nombre_cli)
                    m1, m2, m3, m4 = st.columns(4)
                    m1.metric("Llenos Entregados", res["llenos_entregados"])
                    m2.metric("Vacíos Retirados", res["vacios_retirados"])
                    m3.metric("Recuperados Ingresados", res["recuperados_ingresados"])
                    m4.metric("Saldo en Cliente", res["saldo_bidones_en_cliente"])

                    filas_cli = gestor.obtener_repartos_cliente(nombre_cli)
                    df_cli = df_seguro(
                        filas_cli,
                        [
                            "id_reparto",
                            "fecha",
                            "cliente",
                            "llenos_entregados",
                            "vacios_retirados",
                            "recuperados_ingresados",
                            "remito",
                            "observaciones",
                        ],
                    )
                    st.dataframe(df_cli, use_container_width=True, hide_index=True)

                    csv_bytes = df_cli.to_csv(index=False).encode("utf-8")
                    slug = nombre_cli.lower().replace(" ", "_")
                    st.download_button(
                        label=f"⬇️ Descargar CSV de {nombre_cli}",
                        data=csv_bytes,
                        file_name=f"reparto_{slug}.csv",
                        mime="text/csv",
                        key=f"dl_{slug}",
                    )

    with tab_produccion:
        st.subheader("Registrar producción (llenado)")
        with st.form("form_produccion", clear_on_submit=True):
            pc1, pc2, pc3 = st.columns(3)
            with pc1:
                fecha_prd = st.date_input("Fecha", value=date.today(), key="fecha_prd")
                turno_prd = st.text_input("Turno / Lote", value="GENERAL")
            with pc2:
                llenos_prod = st.number_input("Llenos producidos", min_value=0, value=0, step=1)
                vacios_us = st.number_input("Vacíos usados", min_value=0, value=0, step=1)
            with pc3:
                recup_us = st.number_input("Recuperados usados", min_value=0, value=0, step=1)
                desc_prd = st.number_input("Descarte en producción", min_value=0, value=0, step=1)
            obs_prd = st.text_input("Observaciones de producción", key="obs_prd")

            if st.form_submit_button("Registrar producción", use_container_width=True):
                try:
                    reg = gestor.registrar_produccion(
                        llenos_producidos=int(llenos_prod),
                        vacios_usados=int(vacios_us),
                        recuperados_usados=int(recup_us),
                        descarte_produccion=int(desc_prd),
                        turno_lote=turno_prd,
                        fecha=fecha_prd.isoformat(),
                        observaciones=obs_prd,
                    )
                    st.success(f"Producción registrada: {reg['id_produccion']}")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.subheader("Historial de producción")
        st.dataframe(
            df_seguro(
                gestor.listar_produccion(),
                [
                    "id_produccion",
                    "fecha",
                    "turno_lote",
                    "llenos_producidos",
                    "vacios_usados",
                    "recuperados_usados",
                    "descarte_produccion",
                    "observaciones",
                ],
            ),
            use_container_width=True,
            hide_index=True,
        )

    with tab_recuperacion:
        st.subheader("Procesar bidones recuperados")
        with st.form("form_recuperacion", clear_on_submit=True):
            kc1, kc2, kc3 = st.columns(3)
            with kc1:
                fecha_rec = st.date_input("Fecha", value=date.today(), key="fecha_rec")
                rec_proc = st.number_input("Recuperados procesados", min_value=0, value=0, step=1)
            with kc2:
                aptos = st.number_input("Aptos (pasan a Vacíos)", min_value=0, value=0, step=1)
            with kc3:
                descartados = st.number_input("Descartados / Merma", min_value=0, value=0, step=1)
            obs_rec = st.text_input("Observaciones de recuperación", key="obs_rec")

            if st.form_submit_button("Registrar recuperación", use_container_width=True):
                try:
                    reg = gestor.registrar_recuperacion(
                        recuperados_procesados=int(rec_proc),
                        aptos_a_vacios=int(aptos),
                        descartados=int(descartados),
                        fecha=fecha_rec.isoformat(),
                        observaciones=obs_rec,
                    )
                    st.success(f"Recuperación registrada: {reg['id_recuperacion']}")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.subheader("Historial de recuperación")
        st.dataframe(
            df_seguro(
                gestor.listar_recuperacion(),
                [
                    "id_recuperacion",
                    "fecha",
                    "recuperados_procesados",
                    "aptos_a_vacios",
                    "descartados",
                    "observaciones",
                ],
            ),
            use_container_width=True,
            hide_index=True,
        )


if __name__ == "__main__":
    main()
