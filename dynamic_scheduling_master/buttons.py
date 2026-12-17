import os
from pathlib import Path
import pandas as pd
import streamlit as st

from .app import (
    run_pipeline,
    run_prediction,
    run_scheduling,
)
from .src.dynamic_scheduling.transformer import (
    DEFAULT_INBOUND_FOLDER,
    SERVICE_MASTER_FILE,
    atomic_write_csv_bytes,
    derive_filename_daily,
    derive_filename_service,
    df_to_csv_bytes,
    get_inbound_folder,
    load_active_depots,
    load_service_master,
    parse_report_dates,
    read_day_service_report_bytes,
    read_old_year_passengers_bytes,
    transform_day_service,
    transform_service_wise,
)


def _format_for_display(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy().reset_index(drop=True)
    d.index = d.index + 1
    if "date" in d.columns:
        d["date"] = parse_report_dates(d["date"]).dt.strftime("%Y-%m-%d")
    for col in ["seat_kms", "passenger_kms", "revenue"]:
        if col in d.columns:
            d[col] = d[col].apply(lambda x: f"{x:,.2f}" if pd.notna(x) else "—")
    for col in ["actual_kms", "passengers_per_day"]:
        if col in d.columns:
            d[col] = d[col].apply(lambda x: str(int(x)) if pd.notna(x) else "—")
    if "actual_trips" in d.columns:
        d["actual_trips"] = d["actual_trips"].apply(lambda x: f"{x:.2f}" if pd.notna(x) else "—")
    if "occupancy_ratio" in d.columns:
        d["occupancy_ratio"] = d["occupancy_ratio"].apply(
            lambda x: f"{x:.4f}" if pd.notna(x) else "—"
        )
    return d


def _render_admin_raw_data_viewer() -> None:
    """Render Admin Dashboard View Raw Data section backed by SQL/Gold data."""
    with st.expander("View Raw Data"):
        from .src.dynamic_scheduling.data_pipeline import (
            GOLD_MASTER_PARQ,
            GOLD_SERVICE_PARQ,
            RAW_DEPOT_TABLE,
            RAW_SERVICE_TABLE,
            get_db_connection,
        )

        available_dates: list[str] = []
        source_used = "Parquet"

        # Try MySQL first for authoritative raw dates
        try:
            conn = get_db_connection()
            try:
                cur = conn.cursor()
                cur.execute(f"SELECT DISTINCT date FROM `{RAW_DEPOT_TABLE}` ORDER BY date DESC LIMIT 60")
                available_dates = [
                    r[0].strftime("%Y-%m-%d") if hasattr(r[0], "strftime") else str(r[0])[:10]
                    for r in cur.fetchall()
                    if r[0] is not None
                ]
                cur.close()
                source_used = "MySQL"
            finally:
                conn.close()
        except Exception:
            available_dates = []

        if not available_dates and Path(GOLD_MASTER_PARQ).exists():
            try:
                gold_dates_df = pd.read_parquet(GOLD_MASTER_PARQ, columns=["date"])
                available_dates = sorted(
                    pd.to_datetime(gold_dates_df["date"], errors="coerce")
                    .dropna()
                    .dt.strftime("%Y-%m-%d")
                    .unique()
                    .tolist(),
                    reverse=True,
                )[:60]
                source_used = "Gold Parquet"
            except Exception:
                available_dates = []

        if not available_dates:
            st.info("No operational raw data available yet.")
            return

        selected_date = st.selectbox(
            "Select Operational Upload Date",
            available_dates,
            key="admin_view_raw_data_date",
        )
        st.caption(f"Source: {source_used} | Selected Date: {selected_date}")

        daily_df = pd.DataFrame()
        service_df = pd.DataFrame()

        if source_used == "MySQL":
            try:
                conn = get_db_connection()
                try:
                    daily_df = pd.read_sql(
                        f"SELECT depot, date, passengers_per_day, actual_kms, occupancy_ratio "
                        f"FROM `{RAW_DEPOT_TABLE}` WHERE date = %s ORDER BY depot",
                        conn,
                        params=(selected_date,),
                    )
                    service_df = pd.read_sql(
                        f"SELECT depot, date, service_number, actual_kms, actual_trips, "
                        f"seat_kms, passenger_kms, occupancy_ratio, revenue "
                        f"FROM `{RAW_SERVICE_TABLE}` WHERE date = %s ORDER BY depot, service_number LIMIT 500",
                        conn,
                        params=(selected_date,),
                    )
                    cur = conn.cursor()
                    cur.execute(
                        f"SELECT COUNT(*), COUNT(DISTINCT depot) FROM `{RAW_SERVICE_TABLE}` WHERE date = %s",
                        (selected_date,),
                    )
                    svc_total_rows, svc_depots = cur.fetchone()
                    cur.close()
                finally:
                    conn.close()
            except Exception:
                daily_df = pd.DataFrame()
                service_df = pd.DataFrame()
                svc_total_rows, svc_depots = 0, 0
        else:
            svc_total_rows, svc_depots = 0, 0

        if daily_df.empty and Path(GOLD_MASTER_PARQ).exists():
            gdf = pd.read_parquet(GOLD_MASTER_PARQ)
            gdf["_d"] = pd.to_datetime(gdf["date"], errors="coerce").dt.strftime("%Y-%m-%d")
            daily_df = gdf[gdf["_d"] == selected_date].drop(columns=["_d"]).copy()

        if service_df.empty and Path(GOLD_SERVICE_PARQ).exists():
            sgdf = pd.read_parquet(GOLD_SERVICE_PARQ)
            sgdf["_d"] = pd.to_datetime(sgdf["date"], errors="coerce").dt.strftime("%Y-%m-%d")
            svc_sub = sgdf[sgdf["_d"] == selected_date].drop(columns=["_d"])
            svc_total_rows = len(svc_sub)
            svc_depots = int(svc_sub["depot"].nunique()) if len(svc_sub) > 0 else 0
            service_df = svc_sub.head(500).copy()

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Daily Ops Rows", len(daily_df))
        c2.metric("Daily Ops Depots", int(daily_df["depot"].nunique()) if len(daily_df) > 0 else 0)
        c3.metric("Service Ops Rows", int(svc_total_rows))
        c4.metric("Service Ops Depots", int(svc_depots))

        if not daily_df.empty:
            st.markdown(f"**Daily Operational Data (`{selected_date}`)**")
            st.dataframe(daily_df, use_container_width=True, height=260)
        else:
            st.warning(f"No daily operational data found for {selected_date}.")

        if not service_df.empty:
            st.markdown(f"**Service-Level Operational Data Sample (`{selected_date}`)**")
            st.dataframe(service_df, use_container_width=True, height=260)
        else:
            st.warning(f"No service-level operational data found for {selected_date}.")


def render_operations_controls():
    st.title("TGSRTC — Day Service Report Transformer")

    inbound_folder = str(get_inbound_folder() or DEFAULT_INBOUND_FOLDER)
    service_master_file = str(SERVICE_MASTER_FILE)
    allowed_depots = load_active_depots()

    st.subheader("1. Upload Files")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**📊 Ops_Daily_Service_Master**")
        xlsx_file = st.file_uploader(
            "day_service_report",
            type=["xls", "xlsx", "htm", "html"],
            label_visibility="collapsed",
            help="Upload the report directly as .xls, .xlsx, or sheet001.htm — no need to re-save first.",
        )

    with col2:
        st.markdown("**📋 Ops_Daily**")
        csv_file = st.file_uploader(
            "service_wise_report",
            type=["csv"],
            label_visibility="collapsed",
            help="Upload the service_wise_report CSV file",
        )

    sm_df = None
    if os.path.exists(service_master_file):
        try:
            sm_df = load_service_master(Path(service_master_file))
            row_count = len(sm_df) if sm_df is not None else 0
            st.caption(f"✅ Service master auto-loaded: {service_master_file}  ({row_count:,} rows)")
        except Exception:
            st.caption("⚠️ Service master found but could not be read — actual_trips will be blank.")
    else:
        st.caption(f"⚠️ Service master not found at `{service_master_file}` — actual_trips will be blank.")

    st.divider()

    if st.button("⚙️ Run Transformation", type="primary", use_container_width=True):
        # Always reset previous results so stale data is never reused on failure
        st.session_state["results"] = {}
        st.session_state["transformed"] = False

        with st.spinner("Running transformation pipeline…"):
            results = {}

            if xlsx_file is not None:
                try:
                    xlsx_file.seek(0)
                    raw_df = read_day_service_report_bytes(xlsx_file.read())
                    out_df, stats, dup_df = transform_day_service(
                        raw_df, sm_df, allowed_depots=allowed_depots
                    )
                    if out_df.empty:
                        raise ValueError(
                            f"Day Service transformation produced 0 rows (stats={stats})."
                        )
                    filename = derive_filename_service(out_df)
                    results["day_service"] = {
                        "df": out_df,
                        "filename": filename,
                        "stats": stats,
                        "duplicate_rows": dup_df,
                    }
                except Exception as e:
                    st.error(f"Day Service Report failed: {e}")

            if csv_file is not None:
                try:
                    csv_file.seek(0)
                    raw_csv_df = read_old_year_passengers_bytes(csv_file.read())
                    out_df, stats = transform_service_wise(
                        raw_csv_df, allowed_depots=allowed_depots
                    )
                    if out_df.empty:
                        raise ValueError(
                            f"Service Wise transformation produced 0 rows (stats={stats})."
                        )
                    filename = derive_filename_daily(out_df)
                    results["service_wise"] = {
                        "df": out_df,
                        "filename": filename,
                        "stats": stats,
                        "duplicate_rows": pd.DataFrame(),
                    }
                except Exception as e:
                    st.error(f"Service Wise Report failed: {e}")

            if results:
                st.session_state["results"] = results
                st.session_state["transformed"] = True

    if st.session_state.get("transformed"):
        results = st.session_state.get("results", {})
        if not results:
            st.stop()

        tab_labels = []
        if "day_service" in results:
            tab_labels.append("📊 Ops_Daily_Service_Master")
        if "service_wise" in results:
            tab_labels.append("📋 Ops_Daily")

        tabs = st.tabs(tab_labels)
        tab_keys = [k for k in ["day_service", "service_wise"] if k in results]

        for tab, key in zip(tabs, tab_keys):
            r = results[key]
            out_df = r["df"]
            filename = r["filename"]
            stats = r["stats"]
            dup_df = r.get("duplicate_rows", pd.DataFrame())

            with tab:
                st.divider()
                st.subheader("Transformation Summary")

                if key == "day_service":
                    m1, m2, m3, m4, m5, m6 = st.columns(6)
                    m1.metric("Rows Loaded", f"{stats.get('rows_after_load', 0):,}")
                    m2.metric("Depots Remapped", f"{stats.get('depots_remapped', 0):,}")
                    m3.metric("Filtered Out (Depot)", f"{stats.get('rows_filtered_out', 0):,}")
                    m4.metric("8000-8999 Removed", f"{stats.get('service_8000_8999_removed', 0):,}")
                    m5.metric("Blanked (High OR)", f"{stats.get('blanked_high_or', 0):,}")
                    m6.metric("Duplicate Rows Found", f"{stats.get('duplicate_rows_found', 0):,}")

                    m7, m8, m9, m10, m11 = st.columns(5)
                    m7.metric("Trips Calculated", f"{stats.get('trips_calculated', 0):,}")
                    m8.metric("Blanked (EPK ≥ 150)", f"{stats.get('blanked_actual_kms_epk_150plus', 0):,}")
                    m9.metric("Blanked (KMs 0-9)", f"{stats.get('blanked_actual_kms_0_to_9', 0):,}")
                    m10.metric("Blanked (Negative Vals)", f"{stats.get('blanked_negative_values', 0):,}")
                    m11.metric("Final Rows", f"{stats.get('rows_final', 0):,}")
                else:
                    m1, m2, m3, m4, m5 = st.columns(5)
                    m1.metric("Rows Loaded", f"{stats.get('rows_after_load', 0):,}")
                    m2.metric("Depots Remapped", f"{stats.get('depots_remapped', 0):,}")
                    m3.metric("Filtered Out", f"{stats.get('rows_filtered_out', 0):,}")
                    m4.metric("Blanked (High OR)", f"{stats.get('blanked_high_or', 0):,}")
                    m5.metric("Removed (Duplicates)", f"{stats.get('removed_duplicates', 0):,}")
                    st.metric("Final Rows", f"{stats.get('rows_final', 0):,}")

                st.divider()
                st.subheader("Preview — Transformed Output")
                st.caption(f"Output filename: **{filename}**")
                st.dataframe(_format_for_display(out_df), use_container_width=True, height=420)

                if key == "day_service":
                    st.divider()
                    if dup_df is not None and not dup_df.empty:
                        st.subheader(f"🔁 Duplicate Rows — Original Values ({len(dup_df):,} rows)")
                        st.caption(
                            "These rows shared the same **depot + date + service_number**. "
                            "Their numeric values were **summed** in the output above, "
                            "and `occupancy_ratio` was recalculated as `passenger_kms / seat_kms`."
                        )

                        show_cols = [
                            c for c in [
                                "depot", "date", "service_number", "actual_kms", "seat_kms",
                                "actual_trips", "passenger_kms", "occupancy_ratio", "revenue",
                            ]
                            if c in dup_df.columns
                        ]

                        st.dataframe(
                            _format_for_display(dup_df[show_cols]),
                            use_container_width=True,
                            height=320,
                        )

                        dup_csv_bytes = dup_df[show_cols].copy()
                        dup_csv_bytes["date"] = parse_report_dates(dup_csv_bytes["date"]).dt.strftime("%Y-%m-%d")

                        st.download_button(
                            label="⬇️ Download Duplicates CSV",
                            data=dup_csv_bytes.to_csv(index=False).encode("utf-8"),
                            file_name=filename.replace("ops_daily_service", "ops_daily_service_DUPLICATES"),
                            mime="text/csv",
                            key=f"dl_dup_{key}",
                        )
                    else:
                        st.success("✅ No duplicate rows found for depot + date + service_number.")

                st.divider()
                st.subheader("Export")

                csv_bytes = df_to_csv_bytes(out_df)
                col_dl, col_mv = st.columns(2)

                with col_dl:
                    st.download_button(
                        label="⬇️ Download CSV",
                        data=csv_bytes,
                        file_name=filename,
                        mime="text/csv",
                        use_container_width=True,
                        key=f"dl_{key}",
                    )

                with col_mv:
                    if st.button("📁 Move to Inbound Folder", use_container_width=True, key=f"mv_{key}"):
                        if len(out_df) == 0:
                            st.error("Cannot move empty/header-only CSV to Inbound Folder.")
                        else:
                            os.makedirs(inbound_folder, exist_ok=True)
                            dest_path = Path(inbound_folder) / filename
                            try:
                                atomic_write_csv_bytes(csv_bytes, dest_path)
                                st.success(f"✅ Saved to:\n`{dest_path}`")
                            except Exception as e:
                                st.error(f"Failed: {e}")

                st.caption(f"Inbound folder: `{inbound_folder}`")

    st.markdown("## Daily Operations")

    col1, col2, col3 = st.columns(3)

    with col1:
        if st.button("Run Data Pipeline", use_container_width=True):
            with st.spinner("Running data pipeline..."):
                try:
                    result = run_pipeline()
                    if result.get("errors"):
                        st.error(f"Pipeline reported errors: {'; '.join(result['errors'])}")
                    else:
                        st.success(
                            f"Pipeline complete — "
                            f"Depot files: {result['depot_files_processed']}, "
                            f"Service files: {result['service_files_processed']}"
                        )
                except Exception as e:
                    st.error(f"Pipeline failed: {e}")

            st.cache_data.clear()
            st.rerun()

    with col2:
        if st.button("Run Demand Prediction", use_container_width=True):
            with st.spinner("Running demand prediction..."):
                try:
                    result = run_prediction()
                    st.success(f"Predictions generated for {result['prediction_date']}")
                except Exception as e:
                    st.error(f"Prediction failed: {e}")

            st.cache_data.clear()
            st.rerun()

    with col3:
        if st.button("Run Supply Scheduling", use_container_width=True):
            with st.spinner("Running supply scheduling..."):
                try:
                    result = run_scheduling()
                    st.success(
                        f"Scheduling complete for {result['target_date']} — "
                        f"{result['depots_processed']} depot(s)"
                    )
                except Exception:
                    import traceback
                    st.error(f"Scheduling failed. Traceback:\n```\n{traceback.format_exc()}\n```")

            st.cache_data.clear()
            st.rerun()

    _render_admin_raw_data_viewer()
