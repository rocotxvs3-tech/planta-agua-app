"""
control_bidones.py
Lógica de negocio para gestión de Clientes (Los Lapachos, AB, etc.),
repartos por cliente, producción, recuperación y stock (VACIOS, LLENOS, RECUPERADOS).
"""

import os
from datetime import date, datetime
from typing import Dict, List, Optional

from storage_backend import AlmacenamientoCSVLocal


DATA_DIR = "data"

CLIENTES_FILE = "clientes.csv"
REPARTOS_FILE = "repartos.csv"
PRODUCCION_FILE = "produccion.csv"
RECUPERACION_FILE = "recuperacion.csv"
STOCK_FILE = "stock_actual.csv"

CLIENTES_HEADERS = ["id_cliente", "nombre_cliente", "activo", "notas"]
REPARTOS_HEADERS = [
    "id_reparto",
    "fecha",
    "cliente",
    "llenos_entregados",
    "vacios_retirados",
    "recuperados_ingresados",
    "remito",
    "observaciones",
]
PRODUCCION_HEADERS = [
    "id_produccion",
    "fecha",
    "turno_lote",
    "llenos_producidos",
    "vacios_usados",
    "recuperados_usados",
    "descarte_produccion",
    "observaciones",
]
RECUPERACION_HEADERS = [
    "id_recuperacion",
    "fecha",
    "recuperados_procesados",
    "aptos_a_vacios",
    "descartados",
    "observaciones",
]
STOCK_HEADERS = ["estado", "cantidad", "ultima_actualizacion"]


class GestorBidones:
    """Gestiona datos y reglas de stock sin perder estructura ni trazabilidad."""

    def __init__(
        self,
        data_dir: str = DATA_DIR,
        storage=None,
    ) -> None:
        self.data_dir = data_dir
        self.storage = storage or AlmacenamientoCSVLocal(data_dir=data_dir)
        self._inicializar_archivos()

    def _inicializar_archivos(self) -> None:
        if not self.storage.existe(CLIENTES_FILE):
            self.storage.escribir_filas(
                CLIENTES_FILE,
                CLIENTES_HEADERS,
                [
                    {
                        "id_cliente": "CLI-001",
                        "nombre_cliente": "Los Lapachos",
                        "activo": "SI",
                        "notas": "Cliente principal",
                    },
                    {
                        "id_cliente": "CLI-002",
                        "nombre_cliente": "AB",
                        "activo": "SI",
                        "notas": "Cliente corporativo",
                    },
                ],
            )

        if not self.storage.existe(REPARTOS_FILE):
            self.storage.escribir_filas(REPARTOS_FILE, REPARTOS_HEADERS, [])

        if not self.storage.existe(PRODUCCION_FILE):
            self.storage.escribir_filas(PRODUCCION_FILE, PRODUCCION_HEADERS, [])

        if not self.storage.existe(RECUPERACION_FILE):
            self.storage.escribir_filas(RECUPERACION_FILE, RECUPERACION_HEADERS, [])

        if not self.storage.existe(STOCK_FILE):
            ahora = self._ahora()
            self.storage.escribir_filas(
                STOCK_FILE,
                STOCK_HEADERS,
                [
                    {"estado": "VACIOS", "cantidad": "0", "ultima_actualizacion": ahora},
                    {"estado": "LLENOS", "cantidad": "0", "ultima_actualizacion": ahora},
                    {"estado": "RECUPERADOS", "cantidad": "0", "ultima_actualizacion": ahora},
                ],
            )

    @staticmethod
    def _ahora() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _siguiente_id(rows: List[Dict[str, str]], col: str, prefijo: str) -> str:
        max_num = 0
        for r in rows:
            val = r.get(col, "")
            if val.startswith(prefijo + "-"):
                parte = val.split("-", 1)[1]
                if parte.isdigit():
                    max_num = max(max_num, int(parte))
        return f"{prefijo}-{max_num + 1:03d}"

    @staticmethod
    def _normalizar_nombre_cliente(nombre: str) -> str:
        return " ".join(nombre.strip().split())

    def listar_clientes(self) -> List[Dict[str, str]]:
        return self.storage.leer_filas(CLIENTES_FILE)

    def listar_repartos(self) -> List[Dict[str, str]]:
        return self.storage.leer_filas(REPARTOS_FILE)

    def listar_produccion(self) -> List[Dict[str, str]]:
        return self.storage.leer_filas(PRODUCCION_FILE)

    def listar_recuperacion(self) -> List[Dict[str, str]]:
        return self.storage.leer_filas(RECUPERACION_FILE)

    def agregar_cliente(self, nombre_cliente: str, notas: str = "") -> Dict[str, str]:
        nombre_limpio = self._normalizar_nombre_cliente(nombre_cliente)
        if not nombre_limpio:
            raise ValueError("El nombre del cliente no puede estar vacio.")

        clientes = self.listar_clientes()
        for c in clientes:
            if c["nombre_cliente"].lower() == nombre_limpio.lower():
                return c

        nuevo = {
            "id_cliente": self._siguiente_id(clientes, "id_cliente", "CLI"),
            "nombre_cliente": nombre_limpio,
            "activo": "SI",
            "notas": notas.strip(),
        }
        clientes.append(nuevo)
        self.storage.escribir_filas(CLIENTES_FILE, CLIENTES_HEADERS, clientes)
        return nuevo

    def obtener_stock(self) -> Dict[str, int]:
        rows = self.storage.leer_filas(STOCK_FILE)
        stock = {"VACIOS": 0, "LLENOS": 0, "RECUPERADOS": 0}
        for r in rows:
            estado = r.get("estado", "").strip().upper()
            if estado in stock:
                stock[estado] = int(r.get("cantidad", 0))
        return stock

    def ajustar_stock_inicial(self, vacios: int, llenos: int, recuperados: int) -> Dict[str, int]:
        for val, nombre in [(vacios, "vacios"), (llenos, "llenos"), (recuperados, "recuperados")]:
            if val < 0:
                raise ValueError(f"El stock inicial de {nombre} no puede ser negativo.")

        ahora = self._ahora()
        rows = [
            {"estado": "VACIOS", "cantidad": str(vacios), "ultima_actualizacion": ahora},
            {"estado": "LLENOS", "cantidad": str(llenos), "ultima_actualizacion": ahora},
            {"estado": "RECUPERADOS", "cantidad": str(recuperados), "ultima_actualizacion": ahora},
        ]
        self.storage.escribir_filas(STOCK_FILE, STOCK_HEADERS, rows)
        return self.obtener_stock()

    def _guardar_stock(self, nuevo_stock: Dict[str, int]) -> None:
        for estado, cant in nuevo_stock.items():
            if cant < 0:
                raise ValueError(
                    f"Operacion rechazada: el stock de {estado} quedaria en negativo ({cant})."
                )
        ahora = self._ahora()
        rows = [
            {"estado": "VACIOS", "cantidad": str(nuevo_stock["VACIOS"]), "ultima_actualizacion": ahora},
            {"estado": "LLENOS", "cantidad": str(nuevo_stock["LLENOS"]), "ultima_actualizacion": ahora},
            {"estado": "RECUPERADOS", "cantidad": str(nuevo_stock["RECUPERADOS"]), "ultima_actualizacion": ahora},
        ]
        self.storage.escribir_filas(STOCK_FILE, STOCK_HEADERS, rows)

    def registrar_produccion(
        self,
        llenos_producidos: int,
        vacios_usados: int,
        recuperados_usados: int = 0,
        descarte_produccion: int = 0,
        turno_lote: str = "GENERAL",
        fecha: Optional[str] = None,
        observaciones: str = "",
    ) -> Dict[str, str]:
        if any(x < 0 for x in [llenos_producidos, vacios_usados, recuperados_usados, descarte_produccion]):
            raise ValueError("Las cantidades de produccion no pueden ser negativas.")
        if vacios_usados + recuperados_usados < llenos_producidos:
            raise ValueError(
                "Los bidones vacios/recuperados usados no alcanzan para los llenos producidos."
            )

        stock = self.obtener_stock()
        stock["LLENOS"] += llenos_producidos
        stock["VACIOS"] -= vacios_usados
        stock["RECUPERADOS"] -= recuperados_usados
        self._guardar_stock(stock)

        producciones = self.listar_produccion()
        registro = {
            "id_produccion": self._siguiente_id(producciones, "id_produccion", "PRD"),
            "fecha": fecha or date.today().isoformat(),
            "turno_lote": turno_lote.strip() or "GENERAL",
            "llenos_producidos": str(llenos_producidos),
            "vacios_usados": str(vacios_usados),
            "recuperados_usados": str(recuperados_usados),
            "descarte_produccion": str(descarte_produccion),
            "observaciones": observaciones.strip(),
        }
        producciones.append(registro)
        self.storage.escribir_filas(PRODUCCION_FILE, PRODUCCION_HEADERS, producciones)
        return registro

    def registrar_recuperacion(
        self,
        recuperados_procesados: int,
        aptos_a_vacios: int,
        descartados: int = 0,
        fecha: Optional[str] = None,
        observaciones: str = "",
    ) -> Dict[str, str]:
        if any(x < 0 for x in [recuperados_procesados, aptos_a_vacios, descartados]):
            raise ValueError("Las cantidades de recuperacion no pueden ser negativas.")
        if aptos_a_vacios + descartados != recuperados_procesados:
            raise ValueError(
                "La suma de 'aptos a vacios' + 'descartados' debe igualar a 'recuperados procesados'."
            )

        stock = self.obtener_stock()
        stock["RECUPERADOS"] -= recuperados_procesados
        stock["VACIOS"] += aptos_a_vacios
        self._guardar_stock(stock)

        recuperaciones = self.listar_recuperacion()
        registro = {
            "id_recuperacion": self._siguiente_id(recuperaciones, "id_recuperacion", "REC"),
            "fecha": fecha or date.today().isoformat(),
            "recuperados_procesados": str(recuperados_procesados),
            "aptos_a_vacios": str(aptos_a_vacios),
            "descartados": str(descartados),
            "observaciones": observaciones.strip(),
        }
        recuperaciones.append(registro)
        self.storage.escribir_filas(RECUPERACION_FILE, RECUPERACION_HEADERS, recuperaciones)
        return registro

    def registrar_reparto(
        self,
        cliente: str,
        llenos_entregados: int,
        vacios_retirados: int = 0,
        recuperados_ingresados: int = 0,
        remito: str = "",
        fecha: Optional[str] = None,
        observaciones: str = "",
    ) -> Dict[str, str]:
        if any(x < 0 for x in [llenos_entregados, vacios_retirados, recuperados_ingresados]):
            raise ValueError("Las cantidades de reparto no pueden ser negativas.")

        cliente_info = self.agregar_cliente(cliente)
        nombre_cliente = cliente_info["nombre_cliente"]

        stock = self.obtener_stock()
        stock["LLENOS"] -= llenos_entregados
        stock["VACIOS"] += vacios_retirados
        stock["RECUPERADOS"] += recuperados_ingresados
        self._guardar_stock(stock)

        repartos = self.listar_repartos()
        registro = {
            "id_reparto": self._siguiente_id(repartos, "id_reparto", "REP"),
            "fecha": fecha or date.today().isoformat(),
            "cliente": nombre_cliente,
            "llenos_entregados": str(llenos_entregados),
            "vacios_retirados": str(vacios_retirados),
            "recuperados_ingresados": str(recuperados_ingresados),
            "remito": remito.strip(),
            "observaciones": observaciones.strip(),
        }
        repartos.append(registro)
        self.storage.escribir_filas(REPARTOS_FILE, REPARTOS_HEADERS, repartos)
        return registro

    def obtener_repartos_cliente(self, cliente: str) -> List[Dict[str, str]]:
        objetivo = cliente.strip().lower()
        return [
            r for r in self.listar_repartos()
            if r.get("cliente", "").strip().lower() == objetivo
        ]

    def resumen_cliente(self, cliente: str) -> Dict[str, int]:
        filas = self.obtener_repartos_cliente(cliente)
        entregados = sum(int(r["llenos_entregados"]) for r in filas)
        vacios_ret = sum(int(r["vacios_retirados"]) for r in filas)
        rec_ing = sum(int(r["recuperados_ingresados"]) for r in filas)
        saldo_en_cliente = entregados - (vacios_ret + rec_ing)
        return {
            "movimientos": len(filas),
            "llenos_entregados": entregados,
            "vacios_retirados": vacios_ret,
            "recuperados_ingresados": rec_ing,
            "saldo_bidones_en_cliente": saldo_en_cliente,
        }

    def exportar_tablas_por_cliente(self, carpeta_salida: Optional[str] = None) -> List[str]:
        destino = carpeta_salida or os.path.join(self.data_dir, "tablas_clientes")
        local_exporter = AlmacenamientoCSVLocal(data_dir=destino)
        archivos_generados = []

        for c in self.listar_clientes():
            nombre = c["nombre_cliente"]
            filas = self.obtener_repartos_cliente(nombre)
            slug = nombre.lower().replace(" ", "_")
            nombre_csv = f"reparto_{slug}.csv"
            local_exporter.escribir_filas(nombre_csv, REPARTOS_HEADERS, filas)
            archivos_generados.append(os.path.join(destino, nombre_csv))

        return archivos_generados
