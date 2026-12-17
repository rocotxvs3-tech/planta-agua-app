with tab4:
    st.subheader("Clientes de 1 sola facturación — Control de pago y bidones")

    if "fu_reset" not in st.session_state:
        st.session_state["fu_reset"] = 0
    frid = st.session_state["fu_reset"]

    if "fu_msg" in st.session_state and st.session_state["fu_msg"]:
        st.success(st.session_state["fu_msg"])
        st.session_state["fu_msg"] = ""

    f_col1, f_col2, f_col3 = st.columns(3)
    with f_col1:
        fu_fecha = st.date_input("Fecha", value=datetime.date.today(), key=f"fu_fecha_{frid}")
    with f_col2:
        fu_cliente = st.text_input("Cliente", placeholder="Ej: Empresa / Cliente fijo", key=f"fu_cli_{frid}")
    with f_col3:
        fu_factura = st.text_input("N° Factura (única)", placeholder="Ej: FC-0001-00000120", key=f"fu_fac_{frid}")

    st.markdown("**Bidones dejados (llenos) vs. retirados (vacíos)**")
    b_col1, b_col2, b_col3, b_col4 = st.columns(4)
    with b_col1:
        b12_dej = st.number_input("Bidón 12 L — Dejados", min_value=0, step=1, value=0, key=f"b12_dej_{frid}")
    with b_col2:
        b12_ret = st.number_input("Bidón 12 L — Retirados vacíos", min_value=0, step=1, value=0, key=f"b12_ret_{frid}")
    with b_col3:
        b20_dej = st.number_input("Bidón 20 L — Dejados", min_value=0, step=1, value=0, key=f"b20_dej_{frid}")
    with b_col4:
        b20_ret = st.number_input("Bidón 20 L — Retirados vacíos", min_value=0, step=1, value=0, key=f"b20_ret_{frid}")

    dif_b12 = int(b12_dej) - int(b12_ret)
    dif_b20 = int(b20_dej) - int(b20_ret)
    st.caption(
        f"Movimiento de envases en este registro — 12 L: **{dif_b12:+d}** | 20 L: **{dif_b20:+d}** "
        f"(positivo = quedaron más bidones en el cliente; negativo = se retiraron más vacíos de los dejados)"
    )

    p_col1, p_col2 = st.columns(2)
    with p_col1:
        monto_a_pagar = float(
            st.number_input("Monto a pagar ($)", min_value=0.0, value=0.0, step=500.0, key=f"fu_pagar_{frid}")
        )
    with p_col2:
        monto_pagado = float(
            st.number_input("Monto pagado ($)", min_value=0.0, value=0.0, step=500.0, key=f"fu_abonado_{frid}")
        )

    saldo_pendiente = round(max(0.0, monto_a_pagar - monto_pagado), 2)
    if monto_a_pagar > 0 and saldo_pendiente == 0:
        estado_pago = "Pagado"
    elif monto_pagado > 0 and saldo_pendiente > 0:
        estado_pago = "Pago parcial"
    elif monto_a_pagar == 0 and monto_pagado > 0:
        estado_pago = "Pagado"
    else:
        estado_pago = "Pendiente"

    if saldo_pendiente > 0:
        st.warning(f"Saldo pendiente de pago: **${saldo_pendiente:,.2f}** ({estado_pago})")

    fu_notas = st.text_input("Notas", placeholder="Opcional", key=f"fu_notas_{frid}")

    if st.button("Guardar registro de facturación única", use_container_width=True, key=f"fu_btn_{frid}"):
        if not fu_cliente.strip():
            st.warning("Ingresa el nombre del cliente.")
        else:
            ws_fact_unica.append_row(
                [
                    fu_fecha.strftime("%Y-%m-%d"),
                    fu_cliente.strip(),
                    fu_factura.strip(),
                    int(b12_dej),
                    int(b12_ret),
                    int(b20_dej),
                    int(b20_ret),
                    monto_a_pagar,
                    monto_pagado,
                    saldo_pendiente,
                    estado_pago,
                    fu_notas.strip(),
                ],
                value_input_option="USER_ENTERED",
            )
            st.cache_resource.clear()
            st.session_state["fu_reset"] = frid + 1
            st.session_state["fu_msg"] = (
                f"Guardado para **{fu_cliente.strip()}** — Saldo pendiente: **${saldo_pendiente:,.2f}**"
            )
            st.rerun()

    st.divider()
    st.subheader("Resumen por cliente (saldo a pagar y bidones en poder)")
    datos_fu = ws_fact_unica.get_all_records()
    if not datos_fu:
        st.info("Todavía no hay registros en Facturación Única.")
    else:
        df_fu = pd.DataFrame(datos_fu)
        df_fu.columns = [str(c).strip() for c in df_fu.columns]
        for col in [
            "B12_Dejados",
            "B12_Retirados",
            "B20_Dejados",
            "B20_Retirados",
            "Monto_A_Pagar",
            "Monto_Pagado",
            "Saldo_Pendiente",
        ]:
            if col in df_fu.columns:
                df_fu[col] = pd.to_numeric(df_fu[col], errors="coerce").fillna(0)

        st.dataframe(df_fu, use_container_width=True, hide_index=True)

        if "Cliente" in df_fu.columns:
            resumen_cli = (
                df_fu.groupby("Cliente", as_index=False)
                .agg(
                    Facturado=("Monto_A_Pagar", "sum"),
                    Pagado=("Monto_Pagado", "sum"),
                    Saldo_A_Pagar=("Saldo_Pendiente", "sum"),
                    B12_Dejados=("B12_Dejados", "sum"),
                    B12_Retirados=("B12_Retirados", "sum"),
                    B20_Dejados=("B20_Dejados", "sum"),
                    B20_Retirados=("B20_Retirados", "sum"),
                )
            )
            resumen_cli["B12_En_Cliente"] = resumen_cli["B12_Dejados"] - resumen_cli["B12_Retirados"]
            resumen_cli["B20_En_Cliente"] = resumen_cli["B20_Dejados"] - resumen_cli["B20_Retirados"]
            st.dataframe(resumen_cli, use_container_width=True, hide_index=True)
