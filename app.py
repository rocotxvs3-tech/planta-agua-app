import io
import math
from datetime import date, datetime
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

PESTANA_VENTAS_DEFAULT = "Ventas"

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

# Valores unitarios de referencia para empresas (dan el Total con IVA incluido)
PRECIOS_EMPRESA_DEFAULT = {
    "A12L": 3719.009,
    "A20L": 6198.348,
    "S1_5L": 1200.0,
    "S650ml": 300.0,
    "H3kg": 1500.0,
    "H10kg": 5000.0,
}

ENCABEZADOS_RESUMEN = [
    "Fecha",
    "Hoja_Dia",
    "Reparto",
    "Personal",
    "Rendir_Productos",
    "Dispensador_Natural",
    "Comision",
    "Comision_Pagada_Ef",
    "Deuda_Comision",
    "Viaticos",
    "Combustible",
    "Extras",
    "Neto_a_Rendir",
    "Efectivo_Caja",
    "Transferencias",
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
st.caption("Conectado a la pestaña Ventas de Google Sheets, dispensador fuera de comisión, deuda de comisión y cierre mensual.")


# ------------------------------------------------------------------------------
# Sanitización para evitar InvalidJSONError (NaN / Inf) en Google Sheets
# ------------------------------------------------------------------------------
def limpiar_valor(val):
    if val is None or pd.isna(val):
        return ""
    if hasattr(val, "item"):
        val = val.item()
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return ""
    return val


def limpiar_para_sheets(filas):
    return [[limpiar_valor(cell) for cell in fila] for fila in filas]


def num_seguro(val, default=0.0) -> float:
    n = pd.to_numeric(val, errors="coerce")
    if pd.isna(n) or math.isinf(float(n)):
        return float(default)
    return float(n)


def _parsear_fecha_celda(val, fecha_ref: date) -> date | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    if " " in s:
        s_parte_fecha = s.split(" ")[0].strip()
    else:
        s_parte_fecha = s

    # Soporte DDMM (ej. "1712" o "0109") usando año/mes de fecha_ref si aplica
    if len(s_parte_fecha) == 4 and s_parte_fecha.isdigit():
        dd = int(s_parte_fecha[:2])
        mm = int(s_parte_fecha[2:])
        try:
            return date(fecha_ref.year, mm, dd)
        except ValueError:
            return None

    formatos = [
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%d-%m-%y",
        "%Y-%m-%d %H:%M:%S",
    ]
    for fmt in formatos:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            try:
                return datetime.strptime(s_parte_fecha, fmt).date()
            except ValueError:
                continue

    parsed = pd.to_datetime(s, errors="coerce", dayfirst=True)
    if pd.notna(parsed):
        return parsed.date()
    return None


def calcular_rendir_productos(df_prod: pd.DataFrame) -> tuple[pd.DataFrame, float, float, float]:
    df_p = df_prod.copy()
    df_p["Precio Vta"] = pd.to_numeric(df_p["Precio Vta"], errors="coerce").fillna(0.0)
    df_p["Inicial"] = pd.to_numeric(df_p["Inicial"], errors="coerce").fillna(0.0)
    df_p["1° Recarga"] = pd.to_numeric(df_p["1° Recarga"], errors="coerce").fillna(0.0)
    df_p["2° Recarga"] = pd.to_numeric(df_p["2° Recarga"], errors="coerce").fillna(0.0)
    df_p["Final"] = pd.to_numeric(df_p["Final"], errors="coerce").fillna(0.0)
    df_p["Saldo"] = df_p["Inicial"] + df_p["1° Recarga"] + df_p["2° Recarga"] - df_p["Final"]
    df_p["Rendir"] = df_p["Saldo"] * df_p["Precio Vta"]

    total_bruto = round(num_seguro(df_p["Rendir"].sum()), 2)
    mask_disp = df_p["Producto"].astype(str).str.strip().str.lower().str.contains("dispensador", na=False)
    dispensador_rendir = round(num_seguro(df_p.loc[mask_disp, "Rendir"].sum()), 2)
    productos_sin_disp = round(total_bruto - dispensador_rendir, 2)
    return df_p, total_bruto, dispensador_rendir, productos_sin_disp


def calcular_pago_efectivo(efectivo_caja: float, combustible: float, viaticos: float, extras: float, comision_monto: float):
    """
    Del efectivo se pagan primero combustible, viáticos y extras (estacionamiento).
    Con el efectivo restante se paga la comisión; si no alcanza, queda deuda de comisión.
    """
    ef = num_seguro(efectivo_caja)
    comb = num_seguro(combustible)
    viat = num_seguro(viaticos)
    ext = num_seguro(extras)
    com = num_seguro(comision_monto)

    gastos_operativos_ef = round(comb + viat + ext, 2)
    efectivo_disponible_com = round(ef - gastos_operativos_ef, 2)
    comision_pagada_ef = round(min(com, max(0.0, efectivo_disponible_com)), 2)
    deuda_comision = round(max(0.0, com - max(0.0, efectivo_disponible_com)), 2)

    return gastos_operativos_ef, efectivo_disponible_com, comision_pagada_ef, deuda_comision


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
def leer_tabla_cacheada(_sh, nombre_pestana: str, encabezados_defecto: list[str], crear_si_no_existe: bool, _refresh_token: int):
    try:
        ws = _sh.worksheet(nombre_pestana)
    except gspread.WorksheetNotFound:
        if not crear_si_no_existe:
            return encabezados_defecto, []
        ws = _sh.add_worksheet(title=nombre_pestana, rows=150, cols=max(10, len(encabezados_defecto) + 2))
        ws.update("A1", limpiar_para_sheets([encabezados_defecto]), value_input_option="USER_ENTERED")
        return encabezados_defecto, []

    valores = ws.get_all_values()
    if not valores:
        if crear_si_no_existe:
            ws.update("A1", limpiar_para_sheets([encabezados_defecto]), value_input_option="USER_ENTERED")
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
        ws.update("A1", limpiar_para_sheets([ENCABEZADOS_RESUMEN]), value_input_option="USER_ENTERED")
    return ws, ENCABEZADOS_RESUMEN


def obtener_o_crear_hoja_iva(sh):
    nombre = "FACTURACION_IVA"
    try:
        ws = sh.worksheet(nombre)
    except gspread.WorksheetNotFound:
        ws = sh.add_worksheet(title=nombre, rows=250, cols=len(ENCABEZADOS_IVA) + 2)
        ws.update("A1", limpiar_para_sheets([ENCABEZADOS_IVA]), value_input_option="USER_ENTERED")
    return ws, ENCABEZADOS_IVA


def _buscar_col(df: pd.DataFrame, candidatos: list[str]):
    mapa = {str(c).strip().lower().replace("ó", "o").replace("í", "i"): c for c in df.columns}
    for cand in candidatos:
        clave = cand.strip().lower().replace("ó", "o").replace("í", "i")
        if clave in mapa:
            return mapa[clave]
    for k, orig in mapa.items():
        for cand in candidatos:
            if cand.strip().lower() in k:
                return orig
    return None


def cargar_ventas_pestana(sh, nombre_pestana: str, fecha_dia: date, refresh_token: int):
    """
    Lee EXCLUSIVAMENTE las filas cuya 'Fecha' coincida con `fecha_dia`
    en la pestaña 'Ventas' (u otra indicada). Si no hay filas de esa fecha,
    devuelve DataFrames vacíos (nunca mezcla otras fechas).
    """
    if not nombre_pestana.strip():
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    cols, filas = leer_tabla_cacheada(sh, nombre_pestana.strip(), [], False, refresh_token)
    if not filas or not cols:
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    df_v = pd.DataFrame(filas, columns=cols)
    df_v.columns = [str(c).strip() for c in df_v.columns]

    col_fecha = _buscar_col(df_v, ["fecha"])
    if col_fecha:
        fechas_parseadas = df_v[col_fecha].apply(lambda v: _parsear_fecha_celda(v, fecha_dia))
        df_v = df_v[fechas_parseadas == fecha_dia].copy()
    else:
        return pd.DataFrame(columns=df_v.columns), pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    if df_v.empty:
        return df_v, pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    col_cli = _buscar_col(df_v, ["cliente"])
    col_b12 = _buscar_col(df_v, ["bidon 12 l", "bidon 12l", "a12l", "12 l", "12l"])
    col_b20 = _buscar_col(df_v, ["bidon 20 l", "bidon 20l", "a20l", "20 l", "20l"])
    col_soda = _buscar_col(df_v, ["soda", "s1_5l", "soda 1,5"])
    col_otro_det = _buscar_col(df_v, ["otro_detalle", "otro detalle", "detalle"])
    col_otro_cant = _buscar_col(df_v, ["otro_cant", "otro cant", "dispensador"])
    col_imp = _buscar_col(df_v, ["importe", "total", "monto"])
    col_ef = _buscar_col(df_v, ["efectivo"])
    col_tr = _buscar_col(df_v, ["transferencia", "transferencias"])
    col_fp = _buscar_col(df_v, ["forma_pago", "forma pago", "medio"])
    col_falt = _buscar_col(df_v, ["faltante", "deuda"])
    col_notas = _buscar_col(df_v, ["notas", "observaciones"])

    cli_ef_rows = []
    transf_rows = []
    falt_rows = []

    for _, r in df_v.iterrows():
        cliente = str(r[col_cli]).strip() if col_cli else ""
        b12 = num_seguro(r[col_b12], 0.0) if col_b12 else 0.0
        b20 = num_seguro(r[col_b20], 0.0) if col_b20 else 0.0
        soda = num_seguro(r[col_soda], 0.0) if col_soda else 0.0
        otro_det = str(r[col_otro_det]).strip() if col_otro_det else ""
        otro_cant = num_seguro(r[col_otro_cant], 0.0) if col_otro_cant else 0.0
        importe = num_seguro(r[col_imp], 0.0) if col_imp else 0.0
        ef_val = num_seguro(r[col_ef], 0.0) if col_ef else 0.0
        tr_val = num_seguro(r[col_tr], 0.0) if col_tr else 0.0
        forma_pago = str(r[col_fp]).strip().lower() if col_fp else ""
        falt_val = num_seguro(r[col_falt], 0.0) if col_falt else 0.0
        notas = str(r[col_notas]).strip() if col_notas else ""

        if not cliente and (b12 + b20 + soda + otro_cant + importe + ef_val + tr_val + falt_val) == 0:
            continue

        if "ef" in forma_pago or ef_val > 0:
            monto_ef = ef_val if ef_val > 0 else (importe if "ef" in forma_pago and tr_val == 0 else 0.0)
            if monto_ef > 0 or "ef" in forma_pago:
                cli_ef_rows.append({
                    "Cliente": cliente,
                    "Bidon_12L": b12,
                    "Bidon_20L": b20,
                    "Soda": soda,
                    "Otro_Detalle": otro_det,
                    "Otro_Cant": otro_cant,
                    "Monto_Efectivo": monto_ef,
                })

        if "transf" in forma_pago or tr_val > 0:
            monto_tr = tr_val if tr_val > 0 else (importe if "transf" in forma_pago else 0.0)
            if monto_tr > 0 or "transf" in forma_pago:
                transf_rows.append({
                    "Cliente": cliente,
                    "Monto": monto_tr,
                })

        if falt_val > 0:
            detalle_f = " | ".join([x for x in [otro_det, notas] if x])
            falt_rows.append({
                "Cliente": cliente,
                "Detalle": detalle_f if detalle_f else "Faltante en planilla Ventas",
                "Monto": importe,
                "Deuda": falt_val,
            })

    return df_v, pd.DataFrame(cli_ef_rows), pd.DataFrame(transf_rows), pd.DataFrame(falt_rows)


def calcular_billetes(df_billetes: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    df_b = df_billetes.copy()
    df_b["Denominacion"] = pd.to_numeric(df_b["Denominacion"], errors="coerce").fillna(0).astype(int)
    df_b["Cantidad"] = pd.to_numeric(df_b["Cantidad"], errors="coerce").fillna(0).astype(int)
    df_b["Subtotal"] = df_b["Denominacion"] * df_b["Cantidad"]
    total_billetes = float(df_b["Subtotal"].sum())
    return df_b, total_billetes


def calcular_filas_empresas(df_emp: pd.DataFrame, precios_empresas: dict) -> pd.DataFrame:
    """Los precios unitarios de empresa expresan el Total con IVA; Neto = Total / 1.21."""
    if df_emp is None or df_emp.empty:
        return pd.DataFrame(
            columns=["Empresa", "A12L", "A20L", "S1_5L", "S650ml", "H3kg", "H10kg", "Monto_Neto", "IVA_21", "Total"]
        )

    filas = []
    for _, r in df_emp.iterrows():
        empresa = str(r.get("Empresa", "")).strip()
        a12 = num_seguro(r.get("A12L", 0), 0.0)
        a20 = num_seguro(r.get("A20L", 0), 0.0)
        s15 = num_seguro(r.get("S1_5L", 0), 0.0)
        s650 = num_seguro(r.get("S650ml", 0), 0.0)
        h3 = num_seguro(r.get("H3kg", 0), 0.0)
        h10 = num_seguro(r.get("H10kg", 0), 0.0)
        total_manual = num_seguro(r.get("Total", 0), 0.0)

        total_cant = (
            a12 * precios_empresas["A12L"]
            + a20 * precios_empresas["A20L"]
            + s15 * precios_empresas["S1_5L"]
            + s650 * precios_empresas["S650ml"]
            + h3 * precios_empresas["H3kg"]
            + h10 * precios_empresas["H10kg"]
        )

        if total_cant > 0:
            total = round(total_cant, 2)
            monto_neto = round(total / 1.21, 2)
            iva_21 = round(total - monto_neto, 2)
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
        ws.update("A1", limpiar_para_sheets([encabezados]), value_input_option="USER_ENTERED")
        registros = [encabezados]

    nueva_fila = limpiar_para_sheets([[fila_dict.get(col, "") for col in encabezados]])[0]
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
        ws.update("A1", limpiar_para_sheets([encabezados]), value_input_option="USER_ENTERED")

    filas_nuevas = []
    for _, r in df_emp_calc.iterrows():
        filas_nuevas.append([
            str(fecha_dia),
            nombre_hoja,
            str(r["Empresa"]),
            num_seguro(r["A12L"]),
            num_seguro(r["A20L"]),
            num_seguro(r["S1_5L"]),
            num_seguro(r["S650ml"]),
            num_seguro(r["H3kg"]),
            num_seguro(r["H10kg"]),
            num_seguro(r["Monto_Neto"]),
            num_seguro(r["IVA_21"]),
            num_seguro(r["Total"]),
        ])
    if filas_nuevas:
        ws.append_rows(limpiar_para_sheets(filas_nuevas), value_input_option="USER_ENTERED")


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

    df_p, total_bruto, dispensador_rendir, productos_sin_disp = calcular_rendir_productos(df_prod)

    emp_total = round(num_seguro(df_emp_calc["Total"].sum()), 2) if not df_emp_calc.empty else 0.0
    emp_neto = round(num_seguro(df_emp_calc["Monto_Neto"].sum()), 2) if not df_emp_calc.empty else 0.0
    emp_iva = round(num_seguro(df_emp_calc["IVA_21"].sum()), 2) if not df_emp_calc.empty else 0.0

    base_comision = round(productos_sin_disp + emp_total, 2) if incluir_empresas_comision else productos_sin_disp
    comision_monto = round(base_comision * (num_seguro(comision_pct) / 100.0), 2)

    gastos_operativos_ef, efectivo_disponible_com, comision_pagada_ef, deuda_comision = calcular_pago_efectivo(
        efectivo_caja=efectivo_caja,
        combustible=combustible,
        viaticos=viaticos,
        extras=extras,
        comision_monto=comision_monto,
    )

    total_gastos = round(comision_monto + num_seguro(viaticos) + num_seguro(extras) + num_seguro(combustible), 2)
    neto_a_rendir = round(total_bruto - total_gastos, 2)

    df_transf_ok = df_transf.dropna(how="all").copy() if not df_transf.empty else pd.DataFrame()
    total_transf = round(
        sum(num_seguro(r.get("Monto", 0)) for _, r in df_transf_ok.iterrows()), 2
    ) if not df_transf_ok.empty else 0.0

    df_deudas_ok = df_deudas.dropna(how="all").copy() if not df_deudas.empty else pd.DataFrame()
    total_deudas = round(
        sum(num_seguro(r.get("Deuda", 0)) for _, r in df_deudas_ok.iterrows()), 2
    ) if not df_deudas_ok.empty else 0.0

    df_cli_ef_ok = df_cli_ef.dropna(how="all").copy() if not df_cli_ef.empty else pd.DataFrame()
    cobros_ef_clientes = round(
        sum(num_seguro(r.get("Monto_Efectivo", 0)) for _, r in df_cli_ef_ok.iterrows()), 2
    ) if not df_cli_ef_ok.empty else 0.0

    diferencia = round((num_seguro(efectivo_caja) + total_transf) - neto_a_rendir, 2)

    filas = [
        ["FECHA", str(fecha_dia), "HOJA", nombre_hoja, "REPARTO", reparto, "PERSONAL", personal],
        [],
        ["=== 1. RENDICION DE PRODUCTOS (PRECIO VENTA) ==="],
        ["Producto", "Precio Vta", "Inicial", "1° Recarga", "2° Recarga", "Final", "Saldo", "Rendir"],
    ]
    for _, r in df_p.iterrows():
        filas.append([
            str(r["Producto"]),
            num_seguro(r["Precio Vta"]),
            num_seguro(r["Inicial"]),
            num_seguro(r["1° Recarga"]),
            num_seguro(r["2° Recarga"]),
            num_seguro(r["Final"]),
            num_seguro(r["Saldo"]),
            num_seguro(r["Rendir"]),
        ])
    filas.append(["Dispensador Natural (sin comisión)", "", "", "", "", "", "", dispensador_rendir])
    filas.append(["TOTAL BRUTO A RENDIR (incluye dispensador)", "", "", "", "", "", "", total_bruto])

    detalle_com = (
        f"{comision_pct}% (Prod sin Dispensador + Total Empresas c/ IVA)"
        if incluir_empresas_comision
        else f"{comision_pct}% (Solo Prod sin Dispensador)"
    )
    filas += [
        [],
        ["=== 2. CAJA, GASTOS Y CONTROL ==="],
        ["Concepto", "Monto", "Detalle"],
        ["Base de comisión", base_comision, detalle_com],
        ["Comisión por venta", comision_monto, detalle_com],
        ["Combustible (se paga del efectivo)", num_seguro(combustible), ""],
        ["Viáticos (se pagan del efectivo)", num_seguro(viaticos), ""],
        ["Extras / Estacionamiento (se pagan del efectivo)", num_seguro(extras), ""],
        ["Total Combustible + Viáticos + Extras", gastos_operativos_ef, "Descontado del efectivo"],
        ["Efectivo restante para comisión", efectivo_disponible_com, "Efectivo - (Comb + Viát + Extras)"],
        ["Comisión pagada del efectivo", comision_pagada_ef, ""],
        ["DEUDA DE COMISIÓN (si no alcanza efectivo)", deuda_comision, "Pendiente si el efectivo no cubre la comisión"],
        ["Total Gastos", total_gastos, ""],
        ["Neto a Rendir", neto_a_rendir, "Bruto - Gastos"],
        ["Total Billetes Contados", num_seguro(total_billetes), ""],
        ["Total Efectivo en Caja", num_seguro(efectivo_caja), ""],
        ["Total Transferencias", total_transf, ""],
        ["Diferencia (Sobran + / Faltan -)", diferencia, ""],
        [],
        ["=== 2B. DETALLE DE BILLETES ==="],
        ["Denominación ($)", "Cantidad", "Subtotal ($)"],
    ]
    for _, r in df_billetes_calc.iterrows():
        filas.append([int(num_seguro(r["Denominacion"])), int(num_seguro(r["Cantidad"])), num_seguro(r["Subtotal"])])
    filas.append(["TOTAL BILLETES", "", num_seguro(total_billetes)])

    filas += [
        [],
        ["=== 3. CLIENTES QUE PAGAN EN EFECTIVO Y BIDONES ENTREGADOS ==="],
        ["Cliente", "Bidón 12 L", "Bidón 20 L", "Soda", "Otro_Detalle", "Otro_Cant", "Monto Efectivo ($)"],
    ]
    tiene_cli_ef = False
    if not df_cli_ef_ok.empty:
        for _, r in df_cli_ef_ok.iterrows():
            cli = str(r.get("Cliente", "")).strip()
            b12_c = num_seguro(r.get("Bidon_12L", 0))
            b20_c = num_seguro(r.get("Bidon_20L", 0))
            soda_c = num_seguro(r.get("Soda", 0))
            o_det = str(r.get("Otro_Detalle", "")).strip()
            o_cant = num_seguro(r.get("Otro_Cant", 0))
            m_ef = num_seguro(r.get("Monto_Efectivo", 0))
            if not cli and (b12_c + b20_c + soda_c + o_cant + m_ef) == 0:
                continue
            tiene_cli_ef = True
            filas.append([cli, b12_c, b20_c, soda_c, o_det, o_cant, m_ef])
    if not tiene_cli_ef:
        filas.append(["Sin clientes en efectivo cargados", 0, 0, 0, "", 0, 0])
    else:
        filas.append(["TOTAL COBRADO EN EFECTIVO (CLIENTES)", "", "", "", "", "", cobros_ef_clientes])

    filas += [
        [],
        ["=== 4. TRANSFERENCIAS ==="],
        ["Cliente / Concepto", "Monto"],
    ]
    tiene_tr = False
    if not df_transf_ok.empty:
        for _, r in df_transf_ok.iterrows():
            cli_t = str(r.get("Cliente", "")).strip()
            m_t = num_seguro(r.get("Monto", 0))
            if not cli_t and m_t == 0:
                continue
            tiene_tr = True
            filas.append([cli_t, m_t])
    if not tiene_tr:
        filas.append(["Sin movimientos", 0])

    filas += [
        [],
        ["=== 5. DEUDAS DEL DIA ==="],
        ["Cliente", "Detalle", "Monto", "Deuda"],
    ]
    tiene_deu = False
    if not df_deudas_ok.empty:
        for _, r in df_deudas_ok.iterrows():
            cli_d = str(r.get("Cliente", "")).strip()
            det_d = str(r.get("Detalle", "")).strip()
            m_d = num_seguro(r.get("Monto", 0))
            d_d = num_seguro(r.get("Deuda", 0))
            if not cli_d and not det_d and m_d == 0 and d_d == 0:
                continue
            tiene_deu = True
            filas.append([cli_d, det_d, m_d, d_d])
    if not tiene_deu:
        filas.append(["Sin deudas", "", 0, 0])

    filas += [
        [],
        ["=== 6. VACIOS, STOCK Y PRODUCCION ==="],
        ["Concepto", "Vacíos Recup.", "Stock Vacío", "Stock Empresa", "Dañados", "Producido"],
    ]
    for _, r in df_stock.iterrows():
        filas.append([
            str(r.get("Concepto", "")),
            num_seguro(r.get("Vacíos Recup.", 0)),
            num_seguro(r.get("Stock Vacío", 0)),
            num_seguro(r.get("Stock Empresa", 0)),
            num_seguro(r.get("Dañados", 0)),
            num_seguro(r.get("Producido", 0)),
        ])

    filas += [
        [],
        ["=== 7. EMPRESAS (LOS LAPACHOS / LOS COATIES) — TOTAL C/ IVA, NETO E IVA 21% ==="],
        ["Empresa", "A12L", "A20L", "S1_5L", "S650ml", "H3kg", "H10kg", "Monto Neto", "IVA 21%", "Total"],
    ]
    if not df_emp_calc.empty:
        for _, r in df_emp_calc.iterrows():
            filas.append([
                str(r["Empresa"]),
                num_seguro(r["A12L"]),
                num_seguro(r["A20L"]),
                num_seguro(r["S1_5L"]),
                num_seguro(r["S650ml"]),
                num_seguro(r["H3kg"]),
                num_seguro(r["H10kg"]),
                num_seguro(r["Monto_Neto"]),
                num_seguro(r["IVA_21"]),
                num_seguro(r["Total"]),
            ])
        filas.append(["TOTAL EMPRESAS", "", "", "", "", "", "", emp_neto, emp_iva, emp_total])
    else:
        filas.append(["Sin entregas a empresas hoy", 0, 0, 0, 0, 0, 0, 0, 0, 0])

    ws.update("A1", limpiar_para_sheets(filas), value_input_option="USER_ENTERED")

    resumen_row = {
        "Fecha": str(fecha_dia),
        "Hoja_Dia": nombre_hoja,
        "Reparto": reparto,
        "Personal": personal,
        "Rendir_Productos": total_bruto,
        "Dispensador_Natural": dispensador_rendir,
        "Comision": comision_monto,
        "Comision_Pagada_Ef": comision_pagada_ef,
        "Deuda_Comision": deuda_comision,
        "Viaticos": num_seguro(viaticos),
        "Combustible": num_seguro(combustible),
        "Extras": num_seguro(extras),
        "Neto_a_Rendir": neto_a_rendir,
        "Efectivo_Caja": num_seguro(efectivo_caja),
        "Transferencias": total_transf,
        "Total_Deudas": total_deudas,
        "Cobros_Efectivo_Clientes": cobros_ef_clientes,
        "Empresas_Total": emp_total,
        "Empresas_Neto": emp_neto,
        "Empresas_IVA_21": emp_iva,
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
    st.subheader("Conexión con planilla de Ventas")
    pestana_ventas = st.text_input(
        "Nombre de pestaña de clientes / ventas",
        value=PESTANA_VENTAS_DEFAULT,
        help="Pestaña con columnas Fecha, Cliente, Bidón 12 L, Bidón 20 L, Soda, Otro_Detalle, Otro_Cant, Importe, Efectivo, Transferencia, Forma_Pago, Faltante, Notas.",
    )
    st.divider()
    with st.expander("Ver pestañas en Google Sheets", expanded=False):
        try:
            hojas_actuales = listar_pestanas_cacheada(sh, st.session_state.refresh_cierre)
            st.caption(", ".join(hojas_actuales) if hojas_actuales else "Sin pestañas aún")
        except Exception as e:
            st.caption(f"No se pudieron listar ahora: {e}")

df_ventas_dia, df_cli_ext, df_tr_ext, df_falt_ext = cargar_ventas_pestana(
    sh, pestana_ventas, fecha_dia, st.session_state.refresh_cierre
)

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "1. Rendición de Productos",
    "2. Caja y Billetes",
    "3. Clientes, Transferencias y Deudas",
    "4. Empresas (IVA), Stock y Guardar",
    "5. Cierre / Contadora",
])

with tab1:
    st.subheader("Carga de mercadería, dispensadores y recargas")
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

    _, total_bruto_prev, disp_prev, prod_sin_disp_prev = calcular_rendir_productos(df_prod)
    k1, k2, k3 = st.columns(3)
    k1.metric("Total Bruto a Rendir ($)", f"{total_bruto_prev:,.2f}")
    k2.metric("Dispensador Natural ($)", f"{disp_prev:,.2f}")
    k3.metric("Base Productos p/ Comisión ($)", f"{prod_sin_disp_prev:,.2f}")

with tab2:
    st.subheader("Gastos, pago desde efectivo y deuda de comisión")
    c1, c2, c3, c4 = st.columns(4)
    comision_pct = c1.number_input("Comisión (%)", min_value=0.0, max_value=100.0, value=20.0, step=1.0)
    combustible = c2.number_input("Combustible ($)", min_value=0.0, value=0.0, step=1000.0)
    viaticos = c3.number_input("Viáticos ($)", min_value=0.0, value=7500.0, step=500.0)
    extras = c4.number_input("Extras / Estacionamiento ($)", min_value=0.0, value=0.0, step=500.0)

    incluir_empresas_comision = st.checkbox(
        "Incluir total de empresas (con IVA) en el cálculo de comisión",
        value=True,
    )
    st.caption("Nota: Dispensador Natural figura en el total bruto pero no entra en la comisión.")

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
    st.caption(
        "Subtotales: "
        + " | ".join(
            f"${int(r['Denominacion'])}×{int(r['Cantidad'])}=${float(r['Subtotal']):,.0f}"
            for _, r in df_billetes_calc.iterrows()
            if int(r["Cantidad"]) > 0
        )
        if total_billetes > 0
        else "Cargá cantidades de billetes para ver el total."
    )

    usar_billetes_como_caja = st.checkbox("Usar el Total de Billetes como Total Efectivo en Caja", value=True)
    if usar_billetes_como_caja:
        efectivo_caja = total_billetes
        st.metric("Total Efectivo en Caja ($)", f"{efectivo_caja:,.2f}")
    else:
        efectivo_caja = st.number_input("Total Efectivo en Caja ($)", min_value=0.0, value=total_billetes, step=1000.0)

    comision_prev = round(prod_sin_disp_prev * (num_seguro(comision_pct) / 100.0), 2)
    gastos_ef_prev, ef_disp_prev, com_pag_prev, deuda_com_prev = calcular_pago_efectivo(
        efectivo_caja=efectivo_caja,
        combustible=combustible,
        viaticos=viaticos,
        extras=extras,
        comision_monto=comision_prev,
    )
    st.divider()
    st.subheader("Control de efectivo y deuda de comisión")
    p1, p2, p3 = st.columns(3)
    p1.metric("Combustible + Viáticos + Extras ($)", f"{gastos_ef_prev:,.2f}")
    p2.metric("Comisión Pagada en Efectivo ($)", f"{com_pag_prev:,.2f}")
    p3.metric("Deuda de Comisión ($)", f"{deuda_com_prev:,.2f}")
    if deuda_com_prev > 0:
        st.warning(
            f"El efectivo no alcanza para cubrir toda la comisión: queda una **Deuda de Comisión de ${deuda_com_prev:,.2f}** "
            f"(efectivo disponible tras gastos: ${ef_disp_prev:,.2f})."
        )

with tab3:
    st.subheader(f"Solo fecha seleccionada: {fecha_dia} (pestaña '{pestana_ventas}')")
    if not df_ventas_dia.empty:
        st.caption(f"Mostrando {len(df_ventas_dia)} registro(s) exactos de la fecha {fecha_dia}.")
        with st.expander("Ver tabla completa leída para esta fecha", expanded=False):
            st.dataframe(df_ventas_dia, use_container_width=True)
    else:
        st.info(f"No hay registros para la fecha **{fecha_dia}** en la pestaña **'{pestana_ventas}'**. Solo se filtrará esa fecha.")

    st.markdown("### Clientes que pagan en efectivo y entregas")
    df_cli_base = (
        df_cli_ext.copy()
        if not df_cli_ext.empty
        else pd.DataFrame([
            {"Cliente": "", "Bidon_12L": 0, "Bidon_20L": 0, "Soda": 0, "Otro_Detalle": "", "Otro_Cant": 0, "Monto_Efectivo": 0.0}
        ])
    )
    df_cli_ef = st.data_editor(
        df_cli_base,
        use_container_width=True,
        num_rows="dynamic",
        key=f"ed_cli_ef_{fecha_dia}_{pestana_ventas}",
    )
    tot_cli_ef = sum(num_seguro(x) for x in df_cli_ef.get("Monto_Efectivo", []))
    tot_b20_ef = sum(num_seguro(x) for x in df_cli_ef.get("Bidon_20L", []))
    tot_b12_ef = sum(num_seguro(x) for x in df_cli_ef.get("Bidon_12L", []))
    st.caption(
        f"Efectivo clientes: **${tot_cli_ef:,.2f}** | "
        f"Bidones 20L: **{tot_b20_ef:,.0f}** | "
        f"Bidones 12L: **{tot_b12_ef:,.0f}**"
    )

    st.divider()
    col_t, col_d = st.columns(2)
    with col_t:
        st.subheader("Transferencias")
        df_tr_base = (
            df_tr_ext.copy()
            if not df_tr_ext.empty
            else pd.DataFrame([{"Cliente": "", "Monto": 0.0}])
        )
        df_transf = st.data_editor(
            df_tr_base,
            use_container_width=True,
            num_rows="dynamic",
            key=f"ed_transf_{fecha_dia}_{pestana_ventas}",
        )
    with col_d:
        st.subheader("Deudas / Faltantes")
        df_deu_base = (
            df_falt_ext.copy()
            if not df_falt_ext.empty
            else pd.DataFrame([{"Cliente": "", "Detalle": "", "Monto": 0.0, "Deuda": 0.0}])
        )
        df_deudas = st.data_editor(
            df_deu_base,
            use_container_width=True,
            num_rows="dynamic",
            key=f"ed_deudas_{fecha_dia}_{pestana_ventas}",
        )

with tab4:
    st.subheader("Entregas a Empresas (Los Lapachos / Los Coaties)")
    st.caption("Los precios unitarios de empresa expresan el Total con IVA; la comisión se calcula sobre este Total c/ IVA y se discrimina Neto e IVA 21%.")

    with st.expander("Precios unitarios para empresas (con IVA incluido, ajustables)", expanded=False):
        c_p1, c_p2, c_p3 = st.columns(3)
        p_a12 = c_p1.number_input("Unitario A12L c/IVA ($)", value=PRECIOS_EMPRESA_DEFAULT["A12L"], step=0.001, format="%.3f")
        p_a20 = c_p2.number_input("Unitario A20L c/IVA ($)", value=PRECIOS_EMPRESA_DEFAULT["A20L"], step=0.001, format="%.3f")
        p_s15 = c_p3.number_input("Unitario S1,5L c/IVA ($)", value=PRECIOS_EMPRESA_DEFAULT["S1_5L"], step=1.0, format="%.2f")

    precios_empresas_actuales = {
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
    df_emp_calc = calcular_filas_empresas(df_emp, precios_empresas_actuales)

    m1, m2, m3 = st.columns(3)
    m1.metric("Total Empresas c/ IVA ($)", f"{df_emp_calc['Total'].sum() if not df_emp_calc.empty else 0.0:,.2f}")
    m2.metric("Monto Neto Empresas ($)", f"{df_emp_calc['Monto_Neto'].sum() if not df_emp_calc.empty else 0.0:,.2f}")
    m3.metric("IVA 21% Empresas ($)", f"{df_emp_calc['IVA_21'].sum() if not df_emp_calc.empty else 0.0:,.2f}")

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
        cols_res, filas_res = leer_tabla_cacheada(sh, "RESUMEN_MES", ENCABEZADOS_RESUMEN, True, st.session_state.refresh_cierre)
        cols_iva, filas_iva = leer_tabla_cacheada(sh, "FACTURACION_IVA", ENCABEZADOS_IVA, True, st.session_state.refresh_cierre)

        if filas_res:
            df_res = pd.DataFrame(filas_res, columns=cols_res)
            cols_num = [
                "Rendir_Productos",
                "Dispensador_Natural",
                "Comision",
                "Comision_Pagada_Ef",
                "Deuda_Comision",
                "Viaticos",
                "Combustible",
                "Extras",
                "Neto_a_Rendir",
                "Efectivo_Caja",
                "Transferencias",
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
            c3.metric("Deuda Comisión Total ($)", f"{df_res['Deuda_Comision'].sum() if 'Deuda_Comision' in df_res.columns else 0.0:,.2f}")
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
