"""
All Regions Prediction vs Actual Report Generator (TGSRTC)
========================================================

Extracts Demand Predictions (Passenger-KMs), Actuals, and Errors across all
TGSRTC regions and depots for a given date window (default: Nov 1 to Nov 9, 2026),
and outputs a formatted multi-sheet Excel workbook plus a console summary.

Sheet Layout per Region:
    Row 1: Title Banner
    Row 2: Metadata / Period Banner
    Row 3: DEPOT (merged A3:A4) | 2026-11-01 (3 cols) | 2026-11-02 (3 cols) | ... | TOTAL (3 cols)
    Row 4:                       | PREDICTIONS | ACTUALS | ERROR | ...
    Row 5+: Depot rows with numeric values and live Excel ERROR (=PRED - ACT) formulas
    Bottom: REGION TOTAL row with live Excel SUM formulas

Data Sources:
    1. Local MySQL database (tgsrtc_new via config.json):
       - TS_ADMIN (region -> depot_name mapping)
       - ops_daily_raw / ops_daily_service_raw (actual operations for Nov 1-9)
       - Any prediction table in MySQL if present (e.g. daily_predictions / predictions)
    2. Local Parquet files (dynamic_scheduling_master):
       - output/predictions/daily_predictions.parquet
       - data/processed/ops_daily_gold.parquet
       - data/master/depot_master.csv (avg_seats_per_bus)
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

# ── Paths & Defaults ───────────────────────────────────────────────────────────
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
PROJECT_ROOT = (
    os.path.join(BASE_DIR, "dynamic_scheduling_master")
    if os.path.exists(os.path.join(BASE_DIR, "dynamic_scheduling_master"))
    else BASE_DIR
)

DEFAULT_PREDICTIONS_PATH = os.path.join(PROJECT_ROOT, "output", "predictions", "daily_predictions.parquet")
DEFAULT_GOLD_PATH = os.path.join(PROJECT_ROOT, "data", "processed", "ops_daily_gold.parquet")
DEFAULT_DEPOT_MASTER_PATH = os.path.join(PROJECT_ROOT, "data", "master", "depot_master.csv")
DEFAULT_CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DEFAULT_OUTPUT_PATH = os.path.join(BASE_DIR, "all_regions_prediction.xlsx")

DEFAULT_START_DATE = "2026-11-01"
DEFAULT_END_DATE = "2026-11-09"

# ── Region Aliases & Fallback Mapping ──────────────────────────────────────────
REGION_ALIASES = {
    "KRMR": "KARIMNAGAR",
    "KARIMNAGAR": "KARIMNAGAR",
    "KARIMNAGAR REGION": "KARIMNAGAR",
    "ADB": "ADILABAD",
    "ADILABAD": "ADILABAD",
    "ADHILABAD": "ADILABAD",
    "ADILABAD REGION": "ADILABAD",
    "HYD": "HYDERABAD",
    "HYDERABAD": "HYDERABAD",
    "SC": "SECUNDERABAD",
    "SECUNDERABAD": "SECUNDERABAD",
    "RR": "RANGAREDDY",
    "RANGAREDDY": "RANGAREDDY",
    "WL": "WARANGAL",
    "WARANGAL": "WARANGAL",
    "KHM": "KHAMMAM",
    "KHAMMAM": "KHAMMAM",
    "NLG": "NALGONDA",
    "NALGONDA": "NALGONDA",
    "MBNR": "MAHABOOBNAGAR",
    "MAHABOOBNAGAR": "MAHABOOBNAGAR",
    "MDK": "MEDAK",
    "MEDAK": "MEDAK",
    "NZB": "NIZAMABAD",
    "NIZAMABAD": "NIZAMABAD",
}

FALLBACK_REGION_DEPOTS = {
    "ADILABAD": ["ADILABAD", "ASIFABAD", "BHAINSA", "MANCHERIAL", "NIRMAL", "UTNOOR"],
    "HYDERABAD": [
        "BANDLAGUDA", "BARKATPURA", "DILSHUKNAGAR", "FALAKNUMA", "FAROOQNAGAR",
        "HYDERABAD-I", "HYDERABAD-II", "IBRAHIMPATNAM", "KACHEGUDA", "MAHESWARAM",
        "MEHDIPATNAM", "MIDHANI", "MUSHIRABAD", "RAJENDRANAGAR",
    ],
    "KARIMNAGAR": [
        "GODAVARIKHANI", "HUSNABAD", "HUZURABAD", "JAGITYAL", "KARIMNAGAR-I",
        "KARIMNAGAR-II", "KORUTLA", "MANTHANI", "METPALLY", "SIRCILLA", "VEMULAWADA",
    ],
    "KHAMMAM": ["BADRACHALAM", "KHAMMAM", "KOTHAGUDEM", "MADHIRA", "MANUGURU", "SATTUPALLY", "YELLANDU"],
    "MAHABOOBNAGAR": [
        "ACHAMPET", "GADWAL", "KALVAKURTHY", "KOLLAPUR", "KOSGI",
        "MAHABOOBNAGAR", "NAGARKURNOOL", "NARAYANPET", "SHADNAGAR", "WANAPARTHI",
    ],
    "MEDAK": ["DUBBAKA", "GWL-PRGPR", "MEDAK", "NARAYANKHED", "NARSAPUR", "SANGAREDDY", "SIDDIPET", "ZAHIRABAD"],
    "NALGONDA": ["DEVARAKONDA", "KODAD", "MIRYALAGUDA", "NALGONDA", "NARKATPALLY", "SURYAPET", "YADAGIRIGUTTA"],
    "NIZAMABAD": ["ARMOOR", "BANSWADA", "BODHAN", "KAMAREDDY", "NIZAMABAD-I", "NIZAMABAD-II"],
    "RANGAREDDY": ["BHEL", "HAYATHNAGAR-I", "HAYATHNAGAR-II", "HCU", "KUKATPALLY", "MIYAPUR-I", "MIYAPUR-II", "PARGI"],
    "SECUNDERABAD": [
        "CHENGICHERLA", "CONTONMENT", "HAKIMPET", "JEEDIMETLA", "KUSHAIGUDA",
        "MEDCHAL", "PICKET", "RANIGUNJ-I", "RANIGUNJ-II", "TANDUR", "UPPAL", "VIKARABAD",
    ],
    "WARANGAL": [
        "BHUPALAPALLAY", "HANAMKONDA", "JANGAON", "MAHABOOBABAD",
        "NARSAMPET", "PARKAL", "THORROR", "WARANGAL-I", "WARANGAL-II",
    ],
}


# ── Helpers ────────────────────────────────────────────────────────────────────
def load_db_config(config_path: str = DEFAULT_CONFIG_PATH) -> Optional[dict]:
    """Load database settings from config.json."""
    if not os.path.exists(config_path):
        return None
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f).get("db", {})
    except Exception:
        return None


def connect_mysql(db_cfg: Optional[dict]):
    """Open a MySQL connection using pymysql or mysql.connector. Returns None if unavailable."""
    if not db_cfg:
        return None
    host = db_cfg.get("host", "localhost")
    port = int(db_cfg.get("port", 3306))
    user = db_cfg.get("user", "root")
    password = db_cfg.get("password", "")
    database = db_cfg.get("database", "tgsrtc_new")

    try:
        import pymysql

        return pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            connect_timeout=5,
        )
    except Exception:
        pass

    try:
        import mysql.connector

        return mysql.connector.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            connection_timeout=5,
        )
    except Exception:
        return None


def get_region_depot_mapping(config_path: str = DEFAULT_CONFIG_PATH) -> Dict[str, List[str]]:
    """Fetch region-to-depots mapping from MySQL TS_ADMIN, or use fallback."""
    db_cfg = load_db_config(config_path)
    conn = connect_mysql(db_cfg)
    if conn is not None:
        try:
            cur = conn.cursor()
            cur.execute("SELECT region, depot_name FROM TS_ADMIN ORDER BY region, depot_name")
            rows = cur.fetchall()
            cur.close()
            reg_map: Dict[str, List[str]] = defaultdict(list)
            for reg, dep in rows:
                reg_name = str(reg).strip().upper()
                dep_name = str(dep).strip().upper()
                if reg_name and dep_name and dep_name not in reg_map[reg_name]:
                    reg_map[reg_name].append(dep_name)
            if reg_map:
                return dict(sorted(reg_map.items()))
        except Exception as exc:
            print(f"[!] Could not read TS_ADMIN from MySQL ({exc}); using fallback region map.")
        finally:
            conn.close()
    return FALLBACK_REGION_DEPOTS


def resolve_target_regions(region_arg: Optional[str], all_regions: Dict[str, List[str]]) -> List[str]:
    """Resolve CLI --region argument to canonical region names."""
    if not region_arg or region_arg.strip().upper() == "ALL":
        return list(all_regions.keys())

    selected: List[str] = []
    for token in (t.strip().upper() for t in region_arg.split(",") if t.strip()):
        canonical = REGION_ALIASES.get(token, token)
        if canonical in all_regions:
            if canonical not in selected:
                selected.append(canonical)
            continue
        matched = next((r for r in all_regions if token in r or r in token), None)
        if matched and matched not in selected:
            selected.append(matched)
        elif not matched:
            print(f"[!] Warning: Region '{token}' not recognized.")
    return selected if selected else list(all_regions.keys())


def load_depot_avg_seats(depot_master_path: str = DEFAULT_DEPOT_MASTER_PATH) -> Dict[str, float]:
    """Load avg_seats_per_bus per depot from depot_master.csv (matches data_pipeline.py)."""
    if not os.path.exists(depot_master_path):
        return {}
    try:
        df = pd.read_csv(depot_master_path)
        df.columns = [c.strip().lower() for c in df.columns]
        if "depot" in df.columns and "avg_seats_per_bus" in df.columns:
            df["depot"] = df["depot"].astype(str).str.strip().str.upper()
            df["avg_seats_per_bus"] = pd.to_numeric(df["avg_seats_per_bus"], errors="coerce").fillna(45.0)
            return dict(zip(df["depot"], df["avg_seats_per_bus"]))
    except Exception as exc:
        print(f"[!] Warning reading depot_master.csv: {exc}")
    return {}


# ── MySQL & Parquet Loaders ────────────────────────────────────────────────────
def _find_mysql_prediction_table(cur) -> Optional[Tuple[str, str, str, str]]:
    """
    Inspect MySQL tables for a demand prediction table matching known schemas.
    Returns (table_name, depot_col, date_col, pred_col) if found, else None.
    """
    cur.execute("SHOW TABLES")
    tables = [row[0] for row in cur.fetchall()]

    preferred = [
        "daily_predictions",
        "demand_predictions",
        "tgsrtc_daily_predictions",
        "predictions",
    ]
    ordered = [t for t in preferred if t in tables] + [
        t for t in tables if "predict" in t.lower() and t not in preferred
    ]

    for tbl in ordered:
        cur.execute(f"DESCRIBE `{tbl}`")
        cols = [r[0] for r in cur.fetchall()]
        lower_map = {c.lower(): c for c in cols}

        depot_col = next((lower_map[k] for k in ("depot", "depot_name") if k in lower_map), None)
        date_col = next((lower_map[k] for k in ("prediction_date", "date", "data_date") if k in lower_map), None)
        pred_col = next(
            (lower_map[k] for k in ("predicted_passenger_kms", "predicted_pkm", "predicted") if k in lower_map),
            None,
        )
        if depot_col and date_col and pred_col:
            return tbl, depot_col, date_col, pred_col
    return None


def load_mysql_records(
    config_path: str,
    start_date: str,
    end_date: str,
    avg_seats_map: Dict[str, float],
) -> Tuple[Dict[Tuple[str, str], float], Dict[Tuple[str, str], float], bool]:
    """
    Query MySQL (tgsrtc_new) for predictions and actuals in [start_date, end_date].
    Returns (mysql_preds, mysql_actuals, connected_ok).
    """
    mysql_preds: Dict[Tuple[str, str], float] = {}
    mysql_actuals: Dict[Tuple[str, str], float] = {}

    db_cfg = load_db_config(config_path)
    conn = connect_mysql(db_cfg)
    if conn is None:
        return mysql_preds, mysql_actuals, False

    try:
        cur = conn.cursor()
        cur.execute("SHOW TABLES")
        tables = {row[0] for row in cur.fetchall()}

        # 1. Check for a prediction table in MySQL
        pred_meta = _find_mysql_prediction_table(cur)
        if pred_meta:
            tbl, depot_col, date_col, pred_col = pred_meta
            query = (
                f"SELECT UPPER(TRIM(`{depot_col}`)) AS depot, "
                f"DATE_FORMAT(`{date_col}`, '%Y-%m-%d') AS dt, `{pred_col}` "
                f"FROM `{tbl}` WHERE DATE(`{date_col}`) BETWEEN %s AND %s"
            )
            cur.execute(query, (start_date, end_date))
            for depot, dt, val in cur.fetchall():
                if depot and dt and val is not None:
                    mysql_preds[(str(depot), str(dt))] = float(val)
            print(f"[+] MySQL `{tbl}`: loaded {len(mysql_preds)} prediction records.")

        # 2. Load actuals from ops_daily_service_raw (direct SUM(passenger_kms))
        if "ops_daily_service_raw" in tables:
            cur.execute(
                """
                SELECT UPPER(TRIM(depot)) AS depot,
                       DATE_FORMAT(`date`, '%Y-%m-%d') AS dt,
                       SUM(passenger_kms) AS pkm
                FROM `ops_daily_service_raw`
                WHERE `date` BETWEEN %s AND %s
                GROUP BY UPPER(TRIM(depot)), DATE_FORMAT(`date`, '%Y-%m-%d')
                """,
                (start_date, end_date),
            )
            svc_count = 0
            for depot, dt, pkm in cur.fetchall():
                if depot and dt and pkm is not None:
                    mysql_actuals[(str(depot), str(dt))] = float(pkm)
                    svc_count += 1
            if svc_count:
                print(f"[+] MySQL `ops_daily_service_raw`: loaded {svc_count} actual PKM records.")

        # 3. Load/fill actuals from ops_daily_raw (occupancy_ratio * actual_kms * avg_seats_per_bus)
        if "ops_daily_raw" in tables:
            cur.execute(
                """
                SELECT UPPER(TRIM(depot)) AS depot,
                       DATE_FORMAT(`date`, '%Y-%m-%d') AS dt,
                       occupancy_ratio,
                       actual_kms
                FROM `ops_daily_raw`
                WHERE `date` BETWEEN %s AND %s
                """,
                (start_date, end_date),
            )
            raw_count = 0
            for depot, dt, occ_ratio, act_kms in cur.fetchall():
                if not depot or not dt or occ_ratio is None or act_kms is None:
                    continue
                key = (str(depot), str(dt))
                avg_seats = avg_seats_map.get(str(depot), 45.0)
                pkm = float(occ_ratio) * float(act_kms) * avg_seats
                # Prefer ops_daily_raw formula to stay 100% consistent with build_depot_gold()
                mysql_actuals[key] = pkm
                raw_count += 1
            if raw_count:
                print(f"[+] MySQL `ops_daily_raw`: loaded {raw_count} actual PKM records.")

        cur.close()
    except Exception as exc:
        print(f"[!] MySQL query error: {exc}")
    finally:
        conn.close()

    return mysql_preds, mysql_actuals, True


def load_parquet_records(
    predictions_path: str,
    gold_path: str,
    start_date: str,
    end_date: str,
) -> Tuple[Dict[Tuple[str, str], float], Dict[Tuple[str, str], float]]:
    """Load predictions from daily_predictions.parquet and actuals from gold/predictions parquet."""
    pq_preds: Dict[Tuple[str, str], float] = {}
    pq_actuals: Dict[Tuple[str, str], float] = {}

    if os.path.exists(predictions_path):
        try:
            df = pd.read_parquet(predictions_path)
            df.columns = [c.strip().lower() for c in df.columns]
            if "prediction_date" in df.columns and "depot" in df.columns:
                df["dt"] = pd.to_datetime(df["prediction_date"], errors="coerce").dt.strftime("%Y-%m-%d")
                df["depot_norm"] = df["depot"].astype(str).str.upper().str.strip()
                if "run_date" in df.columns:
                    df["run_date_dt"] = pd.to_datetime(df["run_date"], errors="coerce")
                    df = df.sort_values("run_date_dt")
                df = df[(df["dt"] >= start_date) & (df["dt"] <= end_date)]
                df = df.drop_duplicates(subset=["depot_norm", "dt"], keep="last")

                pred_col = "predicted_passenger_kms" if "predicted_passenger_kms" in df.columns else None
                act_col = "actual_passenger_kms" if "actual_passenger_kms" in df.columns else None

                for _, row in df.iterrows():
                    key = (row["depot_norm"], row["dt"])
                    if pred_col and pd.notna(row[pred_col]):
                        pq_preds[key] = float(row[pred_col])
                    if act_col and pd.notna(row[act_col]):
                        pq_actuals[key] = float(row[act_col])
                print(
                    f"[+] Parquet `daily_predictions`: {len(pq_preds)} predictions, "
                    f"{len(pq_actuals)} actuals in [{start_date} .. {end_date}]."
                )
        except Exception as exc:
            print(f"[!] Warning reading {predictions_path}: {exc}")

    if os.path.exists(gold_path):
        try:
            gdf = pd.read_parquet(gold_path, columns=["depot", "date", "passenger_kms"])
            gdf.columns = [c.strip().lower() for c in gdf.columns]
            gdf["dt"] = pd.to_datetime(gdf["date"], errors="coerce").dt.strftime("%Y-%m-%d")
            gdf["depot_norm"] = gdf["depot"].astype(str).str.upper().str.strip()
            gdf = gdf[(gdf["dt"] >= start_date) & (gdf["dt"] <= end_date)]
            gold_added = 0
            for _, row in gdf.iterrows():
                key = (row["depot_norm"], row["dt"])
                if key not in pq_actuals and pd.notna(row["passenger_kms"]):
                    pq_actuals[key] = float(row["passenger_kms"])
                    gold_added += 1
            if gold_added:
                print(f"[+] Parquet `ops_daily_gold`: supplemented {gold_added} actual PKM records.")
        except Exception as exc:
            print(f"[!] Warning reading {gold_path}: {exc}")

    return pq_preds, pq_actuals


def generate_missing_predictions(
    missing_dates: List[str],
    existing_preds: Dict[Tuple[str, str], float],
) -> Dict[Tuple[str, str], float]:
    """
    Optional helper (--predict-missing) that runs the saved XGBoost model from
    dynamic_scheduling_master to forecast Passenger-KMs for dates not yet in
    daily_predictions.parquet.
    """
    if not missing_dates:
        return {}

    sys.path.insert(0, BASE_DIR)
    try:
        import joblib
        from dynamic_scheduling_master.src.dynamic_scheduling.demand_prediction import (
            FEATURES_JSON_PATH,
            FEATURES_PARQUET,
            MODEL_FILE_PATH,
            build_all_features,
            construct_future_features,
            load_gold_data,
            load_model_config,
            prepare_model_data,
            split_train_test,
        )

        if not os.path.exists(MODEL_FILE_PATH) or not os.path.exists(FEATURES_JSON_PATH):
            print("[!] Saved model files not found; cannot generate missing predictions.")
            return {}

        model = joblib.load(MODEL_FILE_PATH)
        with open(FEATURES_JSON_PATH, "r", encoding="utf-8") as f:
            feat_meta = json.load(f)
        feature_cols = feat_meta["features"]

        config = load_model_config()
        gold_df = load_gold_data()
        features_df = (
            pd.read_parquet(FEATURES_PARQUET)
            if os.path.exists(FEATURES_PARQUET)
            else build_all_features(gold_df, config=config)
        )
        model_df, _, target = prepare_model_data(config)
        _, _, _, _, _, _, _, train_median, _ = split_train_test(
            model_df, feature_cols, target, config["split"]["test_days"]
        )

        generated: Dict[Tuple[str, str], float] = {}
        for dt_str in missing_dates:
            target_dt = pd.to_datetime(dt_str).date()
            info_df, x_future = construct_future_features(
                target_date=target_dt,
                gold_df=gold_df,
                feature_cols=feature_cols,
                train_median=train_median,
                target_col=target,
                config=config,
            )
            preds = model.predict(x_future)
            for depot, pred_val in zip(info_df["depot"], preds):
                key = (str(depot).strip().upper(), dt_str)
                if key not in existing_preds:
                    generated[key] = float(pred_val)
        print(f"[+] Generated {len(generated)} model predictions for missing dates.")
        return generated
    except Exception as exc:
        print(f"[!] Could not generate missing predictions: {exc}")
        return {}


# ── Excel Workbook Builder ─────────────────────────────────────────────────────
def _write_matrix_sheet(
    ws,
    title_text: str,
    subtitle_text: str,
    rows_meta: List[Tuple[Optional[str], str]],
    date_list: List[str],
    preds_map: Dict[Tuple[str, str], float],
    actuals_map: Dict[Tuple[str, str], float],
    include_region_col: bool,
    error_mode: str,
):
    """
    Write a formatted prediction/actual/error matrix onto an openpyxl worksheet.

    Layout:
        Row 1: Title Banner
        Row 2: Subtitle Banner
        Row 3: [REGION] | DEPOT | DATE 1 (3 cols) | DATE 2 (3 cols) | ... | TOTAL (3 cols)
        Row 4:                  | PREDICTIONS | ACTUALS | ERROR | ...
        Row 5+: Depot rows
        Bottom: TOTAL row
    """
    ws.views.sheetView[0].showGridLines = True

    lead_cols = 2 if include_region_col else 1
    num_date_blocks = len(date_list) + 1  # +1 for TOTAL block
    total_cols = lead_cols + num_date_blocks * 3

    # Styles (no colours: bold and normal only)
    font_banner = Font(name="Segoe UI", size=12, bold=True)
    font_sub = Font(name="Segoe UI", size=9, bold=False)
    font_hdr_top = Font(name="Segoe UI", size=10, bold=True)
    font_hdr_sub = Font(name="Segoe UI", size=9, bold=True)
    font_depot = Font(name="Segoe UI", size=9, bold=True)
    font_region = Font(name="Segoe UI", size=9, bold=True)
    font_num = Font(name="Segoe UI", size=9, bold=False)
    font_total = Font(name="Segoe UI", size=10, bold=True)

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    border_thin = Border(
        left=Side(style="thin", color="000000"),
        right=Side(style="thin", color="000000"),
        top=Side(style="thin", color="000000"),
        bottom=Side(style="thin", color="000000"),
    )
    border_total = Border(
        left=Side(style="thin", color="000000"),
        right=Side(style="thin", color="000000"),
        top=Side(style="medium", color="000000"),
        bottom=Side(style="double", color="000000"),
    )

    num_fmt = "#,##0"
    err_fmt = '+0.00"%";-0.00"%";0.00"%"' if error_mode == "pct" else "+#,##0;-#,##0;0"

    # Row 1: Title Banner
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    c_banner = ws.cell(row=1, column=1, value=title_text)
    c_banner.font = font_banner
    c_banner.alignment = align_center
    ws.row_dimensions[1].height = 30
    for col in range(1, total_cols + 1):
        ws.cell(row=1, column=col).border = border_thin

    # Row 2: Subtitle Banner
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=total_cols)
    c_sub = ws.cell(row=2, column=1, value=subtitle_text)
    c_sub.font = font_sub
    c_sub.alignment = align_center
    ws.row_dimensions[2].height = 20
    for col in range(1, total_cols + 1):
        ws.cell(row=2, column=col).border = border_thin

    # Row 3 & Row 4: Lead Headers (REGION / DEPOT)
    ws.row_dimensions[3].height = 24
    ws.row_dimensions[4].height = 22

    if include_region_col:
        ws.merge_cells(start_row=3, start_column=1, end_row=4, end_column=1)
        c_reg = ws.cell(row=3, column=1, value="REGION")
        c_reg.font = font_hdr_top
        c_reg.alignment = align_center

        ws.merge_cells(start_row=3, start_column=2, end_row=4, end_column=2)
        c_dep = ws.cell(row=3, column=2, value="DEPOT")
        c_dep.font = font_hdr_top
        c_dep.alignment = align_center
    else:
        ws.merge_cells(start_row=3, start_column=1, end_row=4, end_column=1)
        c_dep = ws.cell(row=3, column=1, value="DEPOT")
        c_dep.font = font_hdr_top
        c_dep.alignment = align_center

    for r in (3, 4):
        for c in range(1, lead_cols + 1):
            ws.cell(row=r, column=c).border = border_thin

    # Date Group Headers (Row 3) and Sub-Headers (Row 4)
    err_label = "ERROR %" if error_mode == "pct" else "ERROR"
    sub_labels = ["PREDICTIONS", "ACTUALS", err_label]

    block_headers = [
        f"{datetime.strptime(d, '%Y-%m-%d').strftime('%b %d')} ({d})"
        for d in date_list
    ] + [f"TOTAL ({date_list[0]} to {date_list[-1]})"]

    for b_idx, blk_title in enumerate(block_headers):
        start_c = lead_cols + 1 + b_idx * 3
        end_c = start_c + 2
        ws.merge_cells(start_row=3, start_column=start_c, end_row=3, end_column=end_c)
        c_top = ws.cell(row=3, column=start_c, value=blk_title)
        c_top.font = font_hdr_top
        c_top.alignment = align_center
        for c in range(start_c, end_c + 1):
            ws.cell(row=3, column=c).border = border_thin

        for offset, sub_lbl in enumerate(sub_labels):
            c_sub_h = ws.cell(row=4, column=start_c + offset, value=sub_lbl)
            c_sub_h.font = font_hdr_sub
            c_sub_h.alignment = align_center
            c_sub_h.border = border_thin

    # Data Rows (Row 5+)
    data_start_row = 5
    row_num = data_start_row

    for reg_name, depot in rows_meta:
        ws.row_dimensions[row_num].height = 20

        if include_region_col:
            cr = ws.cell(row=row_num, column=1, value=reg_name)
            cr.font = font_region
            cr.alignment = align_left
            cr.border = border_thin

            cd = ws.cell(row=row_num, column=2, value=depot)
            cd.font = font_depot
            cd.alignment = align_left
            cd.border = border_thin
        else:
            cd = ws.cell(row=row_num, column=1, value=depot)
            cd.font = font_depot
            cd.alignment = align_left
            cd.border = border_thin

        pred_letters: List[str] = []
        act_letters: List[str] = []

        for d_idx, dt_str in enumerate(date_list):
            col_pred = lead_cols + 1 + d_idx * 3
            col_act = col_pred + 1
            col_err = col_pred + 2

            pred_ltr = get_column_letter(col_pred)
            act_ltr = get_column_letter(col_act)
            pred_letters.append(pred_ltr)
            act_letters.append(act_ltr)

            pred_val = preds_map.get((depot, dt_str))
            act_val = actuals_map.get((depot, dt_str))

            c_p = ws.cell(row=row_num, column=col_pred, value=round(pred_val, 2) if pred_val is not None else None)
            c_p.font = font_num
            c_p.alignment = align_right
            c_p.number_format = num_fmt
            c_p.border = border_thin

            c_a = ws.cell(row=row_num, column=col_act, value=round(act_val, 2) if act_val is not None else None)
            c_a.font = font_num
            c_a.alignment = align_right
            c_a.number_format = num_fmt
            c_a.border = border_thin

            if error_mode == "pct":
                err_formula = (
                    f'=IF(AND(ISNUMBER({pred_ltr}{row_num}),ISNUMBER({act_ltr}{row_num}),{act_ltr}{row_num}>0),'
                    f'(({pred_ltr}{row_num}-{act_ltr}{row_num})/{act_ltr}{row_num})*100,"")'
                )
            else:
                err_formula = (
                    f'=IF(AND(ISNUMBER({pred_ltr}{row_num}),ISNUMBER({act_ltr}{row_num})),'
                    f'{pred_ltr}{row_num}-{act_ltr}{row_num},"")'
                )

            c_e = ws.cell(row=row_num, column=col_err, value=err_formula)
            c_e.font = font_num
            c_e.alignment = align_right
            c_e.number_format = err_fmt
            c_e.border = border_thin

        # Row-level TOTAL block across all dates in range
        tot_pred_col = lead_cols + 1 + len(date_list) * 3
        tot_act_col = tot_pred_col + 1
        tot_err_col = tot_pred_col + 2

        tot_pred_ltr = get_column_letter(tot_pred_col)
        tot_act_ltr = get_column_letter(tot_act_col)

        pred_sum_refs = ",".join(f"{ltr}{row_num}" for ltr in pred_letters)
        act_sum_refs = ",".join(f"{ltr}{row_num}" for ltr in act_letters)

        c_tp = ws.cell(row=row_num, column=tot_pred_col, value=f"=SUM({pred_sum_refs})")
        c_tp.font = font_depot
        c_tp.alignment = align_right
        c_tp.number_format = num_fmt
        c_tp.border = border_thin

        c_ta = ws.cell(row=row_num, column=tot_act_col, value=f"=SUM({act_sum_refs})")
        c_ta.font = font_depot
        c_ta.alignment = align_right
        c_ta.number_format = num_fmt
        c_ta.border = border_thin

        if error_mode == "pct":
            tot_err_formula = (
                f'=IF(AND(ISNUMBER({tot_pred_ltr}{row_num}),ISNUMBER({tot_act_ltr}{row_num}),{tot_act_ltr}{row_num}>0),'
                f'(({tot_pred_ltr}{row_num}-{tot_act_ltr}{row_num})/{tot_act_ltr}{row_num})*100,"")'
            )
        else:
            tot_err_formula = f"=IF({tot_act_ltr}{row_num}>0,{tot_pred_ltr}{row_num}-{tot_act_ltr}{row_num},\"\")"

        c_te = ws.cell(row=row_num, column=tot_err_col, value=tot_err_formula)
        c_te.font = font_depot
        c_te.alignment = align_right
        c_te.number_format = err_fmt
        c_te.border = border_thin

        row_num += 1

    # Bottom TOTAL Row
    data_end_row = row_num - 1
    ws.row_dimensions[row_num].height = 24

    if include_region_col:
        ws.merge_cells(start_row=row_num, start_column=1, end_row=row_num, end_column=2)
        c_tot_lbl = ws.cell(row=row_num, column=1, value="GRAND TOTAL (ALL DEPOTS)")
        ws.cell(row=row_num, column=1).border = border_total
        ws.cell(row=row_num, column=2).border = border_total
    else:
        c_tot_lbl = ws.cell(row=row_num, column=1, value="REGION TOTAL")
        c_tot_lbl.border = border_total

    c_tot_lbl.font = font_total
    c_tot_lbl.alignment = align_center

    for b_idx in range(num_date_blocks):
        col_pred = lead_cols + 1 + b_idx * 3
        col_act = col_pred + 1
        col_err = col_pred + 2
        pred_ltr = get_column_letter(col_pred)
        act_ltr = get_column_letter(col_act)

        c_gp = ws.cell(
            row=row_num,
            column=col_pred,
            value=f"=SUM({pred_ltr}{data_start_row}:{pred_ltr}{data_end_row})" if data_end_row >= data_start_row else 0,
        )
        c_gp.font = font_total
        c_gp.alignment = align_right
        c_gp.number_format = num_fmt
        c_gp.border = border_total

        c_ga = ws.cell(
            row=row_num,
            column=col_act,
            value=f"=SUM({act_ltr}{data_start_row}:{act_ltr}{data_end_row})" if data_end_row >= data_start_row else 0,
        )
        c_ga.font = font_total
        c_ga.alignment = align_right
        c_ga.number_format = num_fmt
        c_ga.border = border_total

        if error_mode == "pct":
            g_err_formula = (
                f'=IF({act_ltr}{row_num}>0,(({pred_ltr}{row_num}-{act_ltr}{row_num})/{act_ltr}{row_num})*100,"")'
            )
        else:
            g_err_formula = f'=IF({act_ltr}{row_num}>0,{pred_ltr}{row_num}-{act_ltr}{row_num},"")'

        c_ge = ws.cell(row=row_num, column=col_err, value=g_err_formula)
        c_ge.font = font_total
        c_ge.alignment = align_right
        c_ge.number_format = err_fmt
        c_ge.border = border_total

    # Column widths & Freeze Panes
    if include_region_col:
        ws.column_dimensions["A"].width = 18
        ws.column_dimensions["B"].width = 20
        ws.freeze_panes = "C5"
    else:
        ws.column_dimensions["A"].width = 22
        ws.freeze_panes = "B5"

    for c_idx in range(lead_cols + 1, total_cols + 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = 14


def print_console_summary(
    region_depot_map: Dict[str, List[str]],
    target_regions: List[str],
    date_list: List[str],
    preds_map: Dict[Tuple[str, str], float],
    actuals_map: Dict[Tuple[str, str], float],
    error_mode: str,
):
    """Print the DEPOT | DATE 1,2,3 / PREDICTIONS, ACTUALS, ERROR report to the console."""
    print("\n" + "=" * 100)
    print(f"ALL REGIONS PREDICTION REPORT ({date_list[0]} to {date_list[-1]}) | Metric: Passenger-KMs")
    print("=" * 100)

    for reg in target_regions:
        depots = region_depot_map.get(reg, [])
        if not depots:
            continue

        print(f"\n--- REGION: {reg} ({len(depots)} Depots) ---")
        err_hdr = "ERROR %" if error_mode == "pct" else "ERROR"
        date_hdr = " | ".join(f"{datetime.strptime(d, '%Y-%m-%d').strftime('%b %d'):^31}" for d in date_list)
        sub_hdr = " | ".join(f"{'PREDICTIONS':>10} {'ACTUALS':>10} {err_hdr:>9}" for _ in date_list)
        print(f"{'DEPOT':<18} | {date_hdr}")
        print(f"{'':<18} | {sub_hdr}")
        print("-" * (21 + len(date_list) * 34))

        for depot in depots:
            cells = []
            for dt_str in date_list:
                p = preds_map.get((depot, dt_str))
                a = actuals_map.get((depot, dt_str))
                p_txt = f"{p:,.0f}" if p is not None else "-"
                a_txt = f"{a:,.0f}" if a is not None else "-"
                if p is not None and a is not None:
                    diff = p - a
                    if error_mode == "pct" and a > 0:
                        e_txt = f"{(diff / a) * 100:+.1f}%"
                    else:
                        e_txt = f"{diff:+,.0f}"
                else:
                    e_txt = "-"
                cells.append(f"{p_txt:>10} {a_txt:>10} {e_txt:>9}")
            print(f"{depot:<18} | " + " | ".join(cells))


def generate_all_regions_prediction_report(
    regions: Optional[str] = "ALL",
    start_date: str = DEFAULT_START_DATE,
    end_date: str = DEFAULT_END_DATE,
    output_path: str = DEFAULT_OUTPUT_PATH,
    predictions_path: str = DEFAULT_PREDICTIONS_PATH,
    gold_path: str = DEFAULT_GOLD_PATH,
    depot_master_path: str = DEFAULT_DEPOT_MASTER_PATH,
    config_path: str = DEFAULT_CONFIG_PATH,
    error_mode: str = "pct",
    predict_missing: bool = False,
) -> str:
    """Build the multi-sheet All Regions Prediction vs Actual Excel workbook."""
    region_depot_map = get_region_depot_mapping(config_path)
    target_regions = resolve_target_regions(regions, region_depot_map)
    date_list = [d.strftime("%Y-%m-%d") for d in pd.date_range(start=start_date, end=end_date, freq="D")]

    if not date_list:
        raise ValueError(f"Invalid date range: {start_date} to {end_date}")

    print(f"[*] Target Regions ({len(target_regions)}): {', '.join(target_regions)}")
    print(f"[*] Date Window: {date_list[0]} to {date_list[-1]} ({len(date_list)} days)")

    avg_seats_map = load_depot_avg_seats(depot_master_path)

    # 1. Load from MySQL + Parquet
    mysql_preds, mysql_actuals, db_ok = load_mysql_records(config_path, start_date, end_date, avg_seats_map)
    if not db_ok:
        print("[!] MySQL connection unavailable; falling back to local Parquet files.")

    pq_preds, pq_actuals = load_parquet_records(predictions_path, gold_path, start_date, end_date)

    # Merge (MySQL preferred for live Nov data, Parquet fills anything missing)
    preds_map: Dict[Tuple[str, str], float] = {**pq_preds, **mysql_preds}
    actuals_map: Dict[Tuple[str, str], float] = {**pq_actuals, **mysql_actuals}

    # Optional: generate missing predictions using saved XGBoost model
    if predict_missing:
        missing_dates = [
            dt for dt in date_list
            if not any(k[1] == dt for k in preds_map)
        ]
        if missing_dates:
            gen_preds = generate_missing_predictions(missing_dates, preds_map)
            preds_map.update(gen_preds)

    if not preds_map and not actuals_map:
        print(
            f"[!] Warning: No prediction or actual records found for {start_date} to {end_date} "
            f"in MySQL or local Parquet files. Output Excel will contain empty cells for missing dates."
        )

    # 2. Build Excel Workbook
    wb = Workbook()
    wb.remove(wb.active)

    err_desc = "Error % = ((Predicted - Actual) / Actual) * 100" if error_mode == "pct" else "Error = Predicted - Actual"
    all_rows_meta: List[Tuple[Optional[str], str]] = []
    for reg in target_regions:
        for dep in region_depot_map.get(reg, []):
            all_rows_meta.append((reg, dep))

    # Sheet 1: ALL REGIONS combined
    ws_all = wb.create_sheet(title="ALL REGIONS")
    _write_matrix_sheet(
        ws=ws_all,
        title_text="TGSRTC ALL REGIONS — PREDICTIONS vs ACTUALS (PASSENGER-KMs)",
        subtitle_text=f"Period: {date_list[0]} to {date_list[-1]}  |  Regions: {len(target_regions)}  |  {err_desc}",
        rows_meta=all_rows_meta,
        date_list=date_list,
        preds_map=preds_map,
        actuals_map=actuals_map,
        include_region_col=True,
        error_mode=error_mode,
    )

    # Per-Region Sheets
    for reg in target_regions:
        depots = region_depot_map.get(reg, [])
        if not depots:
            continue
        ws_reg = wb.create_sheet(title=reg[:31])
        reg_rows_meta = [(None, dep) for dep in depots]
        _write_matrix_sheet(
            ws=ws_reg,
            title_text=f"{reg} REGION — PREDICTIONS vs ACTUALS (PASSENGER-KMs)",
            subtitle_text=f"Period: {date_list[0]} to {date_list[-1]}  |  Depots: {len(depots)}  |  {err_desc}",
            rows_meta=reg_rows_meta,
            date_list=date_list,
            preds_map=preds_map,
            actuals_map=actuals_map,
            include_region_col=False,
            error_mode=error_mode,
        )

    # 3. Save Workbook safely (handles locked file in Excel)
    saved_path = output_path
    try:
        wb.save(saved_path)
    except PermissionError:
        saved_path = output_path.replace(".xlsx", f"_{datetime.now().strftime('%H%M%S')}.xlsx")
        print(f"[!] Warning: '{output_path}' is locked; saving to '{saved_path}'")
        wb.save(saved_path)

    # 4. Print Console Summary
    print_console_summary(region_depot_map, target_regions, date_list, preds_map, actuals_map, error_mode)
    print(f"\n[SUCCESS] Saved All Regions Prediction report to:\n  -> {saved_path}")
    return saved_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="TGSRTC All Regions Demand Prediction vs Actual Report (Nov 1 - Nov 9)."
    )
    parser.add_argument("--region", type=str, default="ALL", help="Region(s) or 'ALL' (default: ALL)")
    parser.add_argument("--start-date", type=str, default=DEFAULT_START_DATE, help="Start date YYYY-MM-DD (default: 2026-11-01)")
    parser.add_argument("--end-date", type=str, default=DEFAULT_END_DATE, help="End date YYYY-MM-DD (default: 2026-11-09)")
    parser.add_argument("--output", type=str, default=DEFAULT_OUTPUT_PATH, help="Output Excel path")
    parser.add_argument("--predictions-path", type=str, default=DEFAULT_PREDICTIONS_PATH, help="Path to daily_predictions.parquet")
    parser.add_argument("--gold-path", type=str, default=DEFAULT_GOLD_PATH, help="Path to ops_daily_gold.parquet")
    parser.add_argument("--depot-master", type=str, default=DEFAULT_DEPOT_MASTER_PATH, help="Path to depot_master.csv")
    parser.add_argument("--config", type=str, default=DEFAULT_CONFIG_PATH, help="Path to config.json")
    parser.add_argument("--error-mode", choices=["diff", "pct"], default="pct", help="Error calculation: 'pct' (default, Error %%) or 'diff' (Pred - Act)")
    parser.add_argument("--predict-missing", action="store_true", help="Generate predictions via saved XGBoost model for dates missing in parquet/MySQL")

    args = parser.parse_args()

    generate_all_regions_prediction_report(
        regions=args.region,
        start_date=args.start_date,
        end_date=args.end_date,
        output_path=args.output,
        predictions_path=args.predictions_path,
        gold_path=args.gold_path,
        depot_master_path=args.depot_master,
        config_path=args.config,
        error_mode=args.error_mode,
        predict_missing=args.predict_missing,
    )

