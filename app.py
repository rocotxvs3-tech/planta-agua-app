"""
app.py
Aplicación nueva desde cero en Streamlit para:
- Clientes (Los Lapachos, AB, y nuevos clientes)
- Tablas de reparto separadas por cliente
- Control de producción
- Control de stock de bidones (Vacíos, Llenos y Recuperados)

Almacenamiento:
- Guarda en Google Drive si está configurado en st.secrets (`drive.folder_id` y `gcp_service_account`)
- O en carpeta local `data/` si no hay secretos de Drive configurados
"""

from datetime import date
import io
import os
import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="Control de Bidones",
    page_icon="💧",
    layout="wide",
)

DATA_DIR = "data"

COLS_CLIENTES = ["id_cliente", "cliente", "notas"]
COLS_REPARTOS = [
    "id_reparto",
    "fecha",
    "cliente",
    "llenos_entregados",
    "vacios_retirados",
    "recuperados_ingresados",
    "remito",
    "observaciones",
]
COLS_PRODUCCION = [
    "id_produccion",
    "fecha",
    "turno_lote",
    "llenos_producidos",
    "vacios_usados",
    "recuperados_usados",
    "descarte",
    "observaciones",
]
COLS_STOCK = ["vacios", "llenos", "recuperados"]


class RepositorioBidones:
    """Maneja tablas CSV en local y, opcionalmente, sincroniza con una carpeta de Google Drive."""

    def __init__(self, data_dir: str = DATA_DIR) -> None:
        self.data_dir = data_dir
        os.makedirs(self.data_dir, exist_ok=True)
        self.drive_service = None
        self.folder_id = ""
        self._init_drive()
        self._init_tablas()

    def _init_drive(self) -> None:
        try:
            if "drive" in st.secrets and "gcp_service_account" in st.secrets:
                folder_id = str(st.secrets["drive"].get("folder_id", "")).strip()
                creds_info = dict(st.secrets["gcp_service_account"])
                if folder_id and creds_info:
                    from google.oauth2 import service_account
                    from googleapiclient.discovery import build

                    if isinstance(creds_info.get("private_key"), str):
                        creds_info["private_key"] = creds_info["private_key"].replace("\\n", "\n")

                    creds = service_account.Credentials.from_service_account_info(
                        creds_info,
                        scopes=["https://www.googleapis.com/auth/drive"],
                    )
                    self.drive_service = build(
                        "drive", "v3", credentials=creds, cache_discovery=False
                    )
                    self.folder_id = folder_id
        except Exception:
            self.drive_service = None
            self.folder_id = ""

    @property
    def usa_drive(self) -> bool:
        return self.drive_service is not None and bool(self.folder_id)

    def _ruta_local(self, nombre_archivo: str) -> str:
        return os.path.join(self.data_dir, nombre_archivo)

    def _buscar_id_drive(self, nombre_archivo: str):
        if not self.usa_drive:
            return None
        escapado = nombre_archivo.replace("'", "\\'")
        q = (
            f"name = '{escapado}' and "
            f"'{self.folder_id}' in parents and trashed = false"
        )
        res = (
            self.drive_service.files()
            .list(q=q, spaces="drive", fields="files(id, name)", pageSize=10)
            .execute()
        )
        archivos = res.get("files", [])
        return archivos[0]["id"] if archivos else None

    def _bajar_de_drive(self, nombre_archivo: str) -> bool:
        if not self.usa_drive:
            return False
        file_id = self._buscar_id_drive(nombre_archivo)
        if not file_id:
            return False

        from googleapiclient.http import MediaIoBaseDownload

        request = self.drive_service.files().get_media(fileId=file_id)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()

        with open(self._ruta_local(nombre_archivo), "w", encoding="utf-8", newline="") as f:
            f.write(buf.getvalue().decode("utf-8"))
        return True

    def _subir_a_drive(self, nombre_archivo: str) -> None:
        if not self.usa_drive:
            return
        from googleapiclient.http import MediaFileUpload

        ruta = self._ruta_local(nombre_archivo)
        media = MediaFileUpload(ruta, mimetype="text/csv", resumable=False)
        file_id = self._buscar_id_drive(nombre_archivo)
        if file_id:
            self.drive_service.files().update(
                fileId=file_id, media_body=media, fields="id"
            ).execute()
        else:
            self.drive_service.files().create(
                body={
                    "name": nombre_archivo,
                    "parents": [self.folder_id],
                    "mimeType": "text/csv",
                },
                media_body=media,
                fields="id",
            ).execute()

    def leer_tabla(self, nombre_archivo: str, columnas: list) -> pd.DataFrame:
        self._bajar_de_drive(nombre_archivo)
        ruta = self._ruta_local(nombre_archivo)
        if not os.path.exists(ruta):
            df = pd.DataFrame(columns=columnas)
            self.guardar_tabla(nombre_archivo, df, columnas)
            return df
        df = pd.read_csv(ruta, dtype=str).fillna("")
        for col in columnas:
            if col not in df.columns:
                df[col] = ""
        return df[columnas]

    def guardar_tabla(self, nombre_archivo: str, df: pd.DataFrame, columnas: list) -> None:
        salida = df.copy()
        for col in columnas:
            if col not in salida.columns:
                salida[col] = ""
        salida = salida[columnas]
        salida.to_csv(self._ruta_local(nombre_archivo), index=False, encoding="utf-8")
        self._subir_a_drive(nombre_archivo)

    def _init_tablas(self) -> None:
        df_cli = self.leer_tabla("clientes.csv", COLS_CLIENTES)
        if df_cli.empty:
            df_cli = pd.DataFrame(
                [
                    {"id_cliente": "C-01", "cliente": "Los Lapachos", "notas": ""},
                    {"id_cliente": "C-02", "cliente": "AB", "notas": ""},
                ],
                columns=COLS_CLIENTES,
            )
            self.guardar_tabla("clientes.csv", df_cli, COLS_CLIENTES)

        self.leer_tabla("repartos.csv", COLS_REPARTOS)
        self.leer_tabla("produccion.csv", COLS_PRODUCCION)

        df_stock = self.leer_tabla("stock.csv", COLS_STOCK)
        if df_stock.empty:
            df_stock = pd.DataFrame(
                [{"vacios": "0", "llenos": "0", "recuperados": "0"}],
                columns=COLS_STOCK,
            )
            self.guardar_tabla("stock.csv", df_stock, COLS_STOCK)


def siguiente_codigo(df: pd.DataFrame, col: str, prefijo: str) -> str:
    mayor = 0
    if not df.empty and col in df.columns:
        for val in df[col].astype(str):
            if val.startswith(prefijo + "-"):
                parte = val.split("-", 1)[1]
                if parte.isdigit():
                    mayor = max(mayor, int(parte))
    return f"{prefijo}-{mayor + 1:03d}"


def obtener_stock(repo: RepositorioBidones) -> dict:
    df = repo.leer_tabla("stock.csv", COLS_STOCK)
    if df.empty:
        return {"vacios": 0, "llenos": 0, "recuperados": 0}
    fila = df.iloc[0]
    return {
        "vacios": int(float(fila.get("vacios", 0) or 0)),
        "llenos": int(float(fila.get("llenos", 0) or 0)),
        "recuperados": int(float(fila.get("recuperados", 0) or 0)),
    }


def guardar_stock(repo: RepositorioBidones, stock: dict) -> None:
    for k in COLS_STOCK:
        if int(stock[k]) < 0:
            raise ValueError(f"El stock de '{k}' no puede quedar negativo.")
    df = pd.DataFrame(
        [
            {
                "vacios": str(int(stock["vacios"])),
                "llenos": str(int(stock["llenos"])),
                "recuperados": str(int(stock["recuperados"])),
            }
        ],
        columns=COLS_STOCK,
    )
    repo.guardar_tabla("stock.csv", df, COLS_STOCK)


def main() -> None:
    repo = RepositorioBidones(DATA_DIR)
    stock = obtener_stock(repo)

    st.title("💧 Control de Bidones")
    st.caption(
        "Guardado en **Google Drive**"
        if repo.usa_drive
        else "Guardado en carpeta local **`data/`**"
    )

    with st.sidebar:
        st.header("Stock de Bidones")
        st.metric("Vacíos", stock["vacios"])
        st.metric("Llenos", stock["llenos"])
        st.metric("Recuperados", stock["recuperados"])

        with st.expander("Definir stock inicial / conteo"):
            with st.form("form_stock_ini"):
                v_new = st.number_input("Vacíos", min_value=0, value=stock["vacios"], step=1)
                l_new = st.number_input("Llenos", min_value=0, value=stock["llenos"], step=1)
                r_new = st.number_input("Recuperados", min_value=0, value=stock["recuperados"], step=1)
                if st.form_submit_button("Guardar stock"):
                    try:
                        guardar_stock(repo, {"vacios": v_new, "llenos": l_new, "recuperados": r_new})
                        st.success("Stock guardado.")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))

    tab_clientes, tab_repartos, tab_produccion, tab_stock = st.tabs(
        ["Clientes", "Repartos por Cliente", "Producción", "Stock y Recuperación"]
    )

    with tab_clientes:
        df_cli = repo.leer_tabla("clientes.csv", COLS_CLIENTES)
        col_a, col_b = st.columns([1, 2])
        with col_a:
            st.subheader("Nuevo cliente")
            with st.form("form_cli", clear_on_submit=True):
                nombre = st.text_input("Nombre del cliente", placeholder="Ej: Los Lapachos, AB...")
                notas = st.text_input("Notas")
                if st.form_submit_button("Agregar"):
                    limpio = " ".join(nombre.strip().split())
                    if not limpio:
                        st.error("Ingresá un nombre de cliente.")
                    elif limpio.lower() in df_cli["cliente"].str.lower().tolist():
                        st.warning("Ese cliente ya existe.")
                    else:
                        nuevo_id = f"C-{len(df_cli) + 1:02d}"
                        nueva_fila = pd.DataFrame(
                            [{"id_cliente": nuevo_id, "cliente": limpio, "notas": notas.strip()}],
                            columns=COLS_CLIENTES,
                        )
                        df_cli = pd.concat([df_cli, nueva_fila], ignore_index=True)
                        repo.guardar_tabla("clientes.csv", df_cli, COLS_CLIENTES)
                        st.success(f"Cliente '{limpio}' agregado.")
                        st.rerun()
        with col_b:
            st.subheader("Clientes")
            st.dataframe(df_cli, use_container_width=True, hide_index=True)

    with tab_repartos:
        df_cli = repo.leer_tabla("clientes.csv", COLS_CLIENTES)
        df_rep = repo.leer_tabla("repartos.csv", COLS_REPARTOS)
        lista_clientes = df_cli["cliente"].tolist()

        st.subheader("Registrar reparto")
        with st.form("form_rep", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                cli_elegido = st.selectbox("Cliente", options=lista_clientes)
                fec_rep = st.date_input("Fecha", value=date.today(), key="fec_rep")
            with c2:
                ent_llenos = st.number_input("Llenos entregados", min_value=0, value=0, step=1)
                ret_vacios = st.number_input("Vacíos retirados", min_value=0, value=0, step=1)
            with c3:
                ing_recup = st.number_input("Recuperados ingresados", min_value=0, value=0, step=1)
                remito = st.text_input("Remito")
            obs_rep = st.text_input("Observaciones", key="obs_rep")

            if st.form_submit_button("Guardar reparto", use_container_width=True):
                try:
                    nuevo_stock = {
                        "vacios": stock["vacios"] + int(ret_vacios),
                        "llenos": stock["llenos"] - int(ent_llenos),
                        "recuperados": stock["recuperados"] + int(ing_recup),
                    }
                    guardar_stock(repo, nuevo_stock)
                    fila_rep = pd.DataFrame(
                        [
                            {
                                "id_reparto": siguiente_codigo(df_rep, "id_reparto", "REP"),
                                "fecha": fec_rep.isoformat(),
                                "cliente": cli_elegido,
                                "llenos_entregados": str(int(ent_llenos)),
                                "vacios_retirados": str(int(ret_vacios)),
                                "recuperados_ingresados": str(int(ing_recup)),
                                "remito": remito.strip(),
                                "observaciones": obs_rep.strip(),
                            }
                        ],
                        columns=COLS_REPARTOS,
                    )
                    df_rep = pd.concat([df_rep, fila_rep], ignore_index=True)
                    repo.guardar_tabla("repartos.csv", df_rep, COLS_REPARTOS)
                    st.success(f"Reparto registrado para {cli_elegido}.")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.divider()
        st.subheader("Tablas separadas por cliente")
        if lista_clientes:
            subtabs = st.tabs(lista_clientes)
            for idx, nombre_c in enumerate(lista_clientes):
                with subtabs[idx]:
                    sub_df = df_rep[df_rep["cliente"] == nombre_c]
                    tot_ent = sum(int(float(x or 0)) for x in sub_df["llenos_entregados"]) if not sub_df.empty else 0
                    tot_ret = sum(int(float(x or 0)) for x in sub_df["vacios_retirados"]) if not sub_df.empty else 0
                    tot_rec = sum(int(float(x or 0)) for x in sub_df["recuperados_ingresados"]) if not sub_df.empty else 0
                    saldo_c = tot_ent - (tot_ret + tot_rec)

                    m1, m2, m3, m4 = st.columns(4)
                    m1.metric("Llenos entregados", tot_ent)
                    m2.metric("Vacíos retirados", tot_ret)
                    m3.metric("Recuperados ingresados", tot_rec)
                    m4.metric("Saldo en cliente", saldo_c)

                    st.dataframe(sub_df, use_container_width=True, hide_index=True)

    with tab_produccion:
        df_prd = repo.leer_tabla("produccion.csv", COLS_PRODUCCION)
        st.subheader("Registrar producción")
        with st.form("form_prd", clear_on_submit=True):
            p1, p2, p3 = st.columns(3)
            with p1:
                fec_prd = st.date_input("Fecha", value=date.today(), key="fec_prd")
                lote = st.text_input("Turno / Lote", value="GENERAL")
            with p2:
                prod_llenos = st.number_input("Llenos producidos", min_value=0, value=0, step=1)
                usa_vacios = st.number_input("Vacíos usados", min_value=0, value=0, step=1)
            with p3:
                usa_recup = st.number_input("Recuperados usados", min_value=0, value=0, step=1)
                descarte = st.number_input("Descarte", min_value=0, value=0, step=1)
            obs_prd = st.text_input("Observaciones", key="obs_prd")

            if st.form_submit_button("Guardar producción", use_container_width=True):
                try:
                    if int(usa_vacios) + int(usa_recup) < int(prod_llenos):
                        raise ValueError("Los vacíos/recuperados usados no alcanzan para los llenos producidos.")
                    nuevo_stock = {
                        "vacios": stock["vacios"] - int(usa_vacios),
                        "llenos": stock["llenos"] + int(prod_llenos),
                        "recuperados": stock["recuperados"] - int(usa_recup),
                    }
                    guardar_stock(repo, nuevo_stock)
                    fila_prd = pd.DataFrame(
                        [
                            {
                                "id_produccion": siguiente_codigo(df_prd, "id_produccion", "PRD"),
                                "fecha": fec_prd.isoformat(),
                                "turno_lote": lote.strip() or "GENERAL",
                                "llenos_producidos": str(int(prod_llenos)),
                                "vacios_usados": str(int(usa_vacios)),
                                "recuperados_usados": str(int(usa_recup)),
                                "descarte": str(int(descarte)),
                                "observaciones": obs_prd.strip(),
                            }
                        ],
                        columns=COLS_PRODUCCION,
                    )
                    df_prd = pd.concat([df_prd, fila_prd], ignore_index=True)
                    repo.guardar_tabla("produccion.csv", df_prd, COLS_PRODUCCION)
                    st.success("Producción registrada.")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

        st.subheader("Historial de producción")
        st.dataframe(df_prd, use_container_width=True, hide_index=True)

    with tab_stock:
        s1, s2, s3 = st.columns(3)
        s1.metric("Vacíos", stock["vacios"])
        s2.metric("Llenos", stock["llenos"])
        s3.metric("Recuperados", stock["recuperados"])

        st.divider()
        st.subheader("Pasar bidones Recuperados a Vacíos (o Descarte)")
        with st.form("form_recup", clear_on_submit=True):
            r1, r2, r3 = st.columns(3)
            with r1:
                procesados = st.number_input("Recuperados procesados", min_value=0, value=0, step=1)
            with r2:
                aptos = st.number_input("Aptos (pasan a Vacíos)", min_value=0, value=0, step=1)
            with r3:
                desc_rec = st.number_input("Descartados", min_value=0, value=0, step=1)

            if st.form_submit_button("Aplicar recuperación", use_container_width=True):
                try:
                    if int(aptos) + int(desc_rec) != int(procesados):
                        raise ValueError("Aptos + Descartados debe ser igual a Recuperados procesados.")
                    nuevo_stock = {
                        "vacios": stock["vacios"] + int(aptos),
                        "llenos": stock["llenos"],
                        "recuperados": stock["recuperados"] - int(procesados),
                    }
                    guardar_stock(repo, nuevo_stock)
                    st.success("Stock actualizado.")
                    st.rerun()
                except Exception as e:
                    st.error(str(e))


if __name__ == "__main__":
    main()
