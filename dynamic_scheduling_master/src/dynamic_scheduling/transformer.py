"""
Shared transformation and report-parsing backend for TGSRTC daily reports.

Used by both the Streamlit Admin UI (`dynamic_scheduling_master/buttons.py`)
and the automated daily runner (`tgsrtc_automation_agent.py`) so UI and backend
transformations execute identical, deterministic business rules.
"""

from __future__ import annotations

import io
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from bs4 import BeautifulSoup

logger = logging.getLogger("TGSRTC_Automation.transformer")

# ---------------------------------------------------------------------------
# Cross-platform paths
# ---------------------------------------------------------------------------
DYNAMIC_SCHEDULING_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_INBOUND_FOLDER = DYNAMIC_SCHEDULING_ROOT / "data" / "inbound_daily"
SERVICE_MASTER_FILE = DYNAMIC_SCHEDULING_ROOT / "data" / "master" / "service_master.csv"
DEPOT_MASTER_FILE = DYNAMIC_SCHEDULING_ROOT / "data" / "master" / "depot_master.csv"

# ---------------------------------------------------------------------------
# Depot name lookup (raw portal name -> canonical depot_master name)
# ---------------------------------------------------------------------------
DEPOT_LOOKUP: dict[str, str] = {
    "ACHAMPET": "ACHAMPET",
    "ADILABAD": "ADILABAD",
    "ARMOOR": "ARMOOR",
    "ASIFABAD": "ASIFABAD",
    "BANDLAGUDA": "BANDLAGUDA",
    "BANSWADA": "BANSWADA",
    "BARKATPURA": "BARKATPURA",
    "BHADRACHALAM": "BADRACHALAM",
    "BHAINSA": "BHAINSA",
    "BHEL": "BHEL",
    "BHUPALPALLY": "BHUPALAPALLAY",
    "BODHAN": "BODHAN",
    "CHENGICHERLA": "CHENGICHERLA",
    "CONTONMENT": "CONTONMENT",
    "DEVARAKONDA": "DEVARAKONDA",
    "DILSUKHNAGAR": "DILSHUKNAGAR",
    "DUBBAKA": "DUBBAKA",
    "FALAKNUMA": "FALAKNUMA",
    "FAROOQNAGAR": "FAROOQNAGAR",
    "G.D.KHANI": "GODAVARIKHANI",
    "GADWAL": "GADWAL",
    "GAJWEL PRAGNAPUR": "GWL-PRGPR",
    "HAKIMPET": "HAKIMPET",
    "HANUMAKONDA": "HANAMKONDA",
    "HAYATNAGAR-1": "HAYATHNAGAR-I",
    "HAYATNAGAR-2": "HAYATHNAGAR-II",
    "HCU DEPOT": "HCU",
    "HUSNABAD": "HUSNABAD",
    "HUZURABAD": "HUZURABAD",
    "HYDERABAD-I": "HYDERABAD-I",
    "HYDERABAD-II": "HYDERABAD-II",
    "IBRAHIMPATNAM": "IBRAHIMPATNAM",
    "JAGTIAL": "JAGITYAL",
    "JANAGAON": "JANGAON",
    "JEEDIMATLA": "JEEDIMETLA",
    "KACHIGUDA": "KACHEGUDA",
    "KALVAKURTHY": "KALVAKURTHY",
    "KAMAREDDI": "KAMAREDDY",
    "KARIMNAGAR-1": "KARIMNAGAR-I",
    "KARIMNAGAR-2": "KARIMNAGAR-II",
    "KHAMMAM": "KHAMMAM",
    "KODAD": "KODAD",
    "KOLLAPUR": "KOLLAPUR",
    "KORUTLA": "KORUTLA",
    "KOSGI": "KOSGI",
    "KOTHAGUDAM": "KOTHAGUDEM",
    "KUKATPALLI": "KUKATPALLY",
    "KUSHAIGUDA": "KUSHAIGUDA",
    "MADIRA": "MADHIRA",
    "MAHABOOBABAD": "MAHABOOBABAD",
    "MAHABOOBNAGAR": "MAHABOOBNAGAR",
    "MAHESWARAM": "MAHESWARAM",
    "MANCHIRYAL": "MANCHERIAL",
    "MANTHANI": "MANTHANI",
    "MANUGUR": "MANUGURU",
    "MEDAK": "MEDAK",
    "MEDCHAL": "MEDCHAL",
    "MEHDIPATNAM": "MEHDIPATNAM",
    "METPALLY": "METPALLY",
    "MIDHANI": "MIDHANI",
    "MIRYALAGUDA": "MIRYALAGUDA",
    "MIYAPUR": "MIYAPUR-I",
    "MIYAPUR-1": "MIYAPUR-I",
    "MIYAPUR-I (NEW)": "MIYAPUR-I",
    "MIYAPUR-2": "MIYAPUR-II",
    "MUSHIRABAD-2": "MUSHIRABAD",
    "NAGARKURNOOL": "NAGARKURNOOL",
    "NALGONDA": "NALGONDA",
    "NARASAMPET": "NARSAMPET",
    "NARAYANKED": "NARAYANKHED",
    "NARAYANPET": "NARAYANPET",
    "NARKETPALLY": "NARKATPALLY",
    "NARSAPUR": "NARSAPUR",
    "NIRMAL": "NIRMAL",
    "NIZAMABAD-I": "NIZAMABAD-I",
    "NIZAMABAD-II": "NIZAMABAD-II",
    "PARIGI": "PARGI",
    "PARKAL": "PARKAL",
    "PICKET": "PICKET",
    "RAJENDERNAGAR": "RAJENDRANAGAR",
    "RANIGUNJ-I": "RANIGUNJ-I",
    "RANIGUNJ-II": "RANIGUNJ-II",
    "SANGAREDDY": "SANGAREDDY",
    "SATTUPALLI": "SATTUPALLY",
    "SHADNAGAR": "SHADNAGAR",
    "SIDDIPET": "SIDDIPET",
    "SIRCILLA": "SIRCILLA",
    "SURYAPET": "SURYAPET",
    "TANDUR": "TANDUR",
    "THORROORU": "THORROR",
    "UPPAL": "UPPAL",
    "UTNOOR": "UTNOOR",
    "VEMULAWADA": "VEMULAWADA",
    "VIKARABAD": "VIKARABAD",
    "WANAPARTHI": "WANAPARTHI",
    "WARANGAL-I": "WARANGAL-I",
    "WARANGAL-II": "WARANGAL-II",
    "YADAGIRIGUTTA": "YADAGIRIGUTTA",
    "YELLANDU": "YELLANDU",
    "ZAHIRABAD": "ZAHIRABAD",
}

DEFAULT_ALLOWED_DEPOTS: set[str] = {
    "ACHAMPET", "ADILABAD", "ARMOOR", "ASIFABAD", "BANDLAGUDA",
    "BANSWADA", "BARKATPURA", "BADRACHALAM", "BHAINSA", "BHEL",
    "BHUPALAPALLAY", "BODHAN", "CHENGICHERLA", "CONTONMENT",
    "DEVARAKONDA", "DILSHUKNAGAR", "DUBBAKA", "FALAKNUMA",
    "FAROOQNAGAR", "GODAVARIKHANI", "GADWAL", "GWL-PRGPR",
    "HAKIMPET", "HANAMKONDA", "HAYATHNAGAR-I", "HAYATHNAGAR-II",
    "HCU", "HUSNABAD", "HUZURABAD", "HYDERABAD-I", "HYDERABAD-II",
    "IBRAHIMPATNAM", "JAGITYAL", "JANGAON", "JEEDIMETLA",
    "KACHEGUDA", "KALVAKURTHY", "KAMAREDDY", "KARIMNAGAR-I",
    "KARIMNAGAR-II", "KHAMMAM", "KODAD", "KOLLAPUR", "KORUTLA",
    "KOSGI", "KOTHAGUDEM", "KUKATPALLY", "KUSHAIGUDA", "MADHIRA",
    "MAHABOOBABAD", "MAHABOOBNAGAR", "MAHESWARAM", "MANCHERIAL",
    "MANTHANI", "MANUGURU", "MEDAK", "MEDCHAL", "MEHDIPATNAM",
    "METPALLY", "MIDHANI", "MIRYALAGUDA", "MIYAPUR-I",
    "MIYAPUR-II", "MUSHIRABAD", "NAGARKURNOOL", "NALGONDA",
    "NARSAMPET", "NARAYANKHED", "NARAYANPET", "NARKATPALLY",
    "NARSAPUR", "NIRMAL", "NIZAMABAD-I", "NIZAMABAD-II",
    "PARGI", "PARKAL", "PICKET", "RAJENDRANAGAR", "RANIGUNJ-I",
    "RANIGUNJ-II", "SANGAREDDY", "SATTUPALLY", "SHADNAGAR", "SIDDIPET",
    "SIRCILLA", "SURYAPET", "TANDUR", "THORROR", "UPPAL",
    "UTNOOR", "VEMULAWADA", "VIKARABAD", "WANAPARTHI",
    "WARANGAL-I", "WARANGAL-II", "YADAGIRIGUTTA", "YELLANDU",
    "ZAHIRABAD",
}

SUMMARY_DEPOT_MARKERS: set[str] = {
    "", "NAN", "NONE", "NULL", "TOTAL", "GRAND TOTAL", "SUB TOTAL", "SUBTOTAL",
    "CORPORATION", "CORPORATION TOTAL", "STATE TOTAL", "ALL", "ALL DEPOTS",
    "SUMMARY", "ZONE TOTAL", "REGION TOTAL", "TGSRTC", "TSRTC",
}


def get_inbound_folder() -> Path:
    env_dir = os.getenv("INBOUND_FOLDER", "").strip()
    if env_dir:
        return Path(env_dir)
    return DEFAULT_INBOUND_FOLDER


def load_active_depots(depot_master_path: Path = DEPOT_MASTER_FILE) -> set[str]:
    if depot_master_path.exists():
        try:
            dm = pd.read_csv(depot_master_path)
            dm.columns = [str(c).strip().lower() for c in dm.columns]
            if "depot" in dm.columns:
                depots = {
                    str(v).strip().upper()
                    for v in dm["depot"].dropna().tolist()
                    if str(v).strip()
                }
                if depots:
                    return depots
        except Exception as exc:
            logger.warning(f"Failed reading {depot_master_path}: {exc}")
    return set(DEFAULT_ALLOWED_DEPOTS)


ALLOWED_DEPOTS: set[str] = load_active_depots()


def is_summary_row_label(val: Any) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return True
    s = str(val).strip().upper()
    if s in SUMMARY_DEPOT_MARKERS:
        return True
    return any(tok in s for tok in ("GRAND TOTAL", "CORPORATION TOTAL", "REGION TOTAL", "ZONE TOTAL"))


def apply_depot_lookup(series: pd.Series) -> pd.Series:
    def _map_one(val: Any) -> str:
        if val is None or (isinstance(val, float) and pd.isna(val)):
            return ""
        key = re.sub(r"\s+", " ", str(val).strip().upper())
        return DEPOT_LOOKUP.get(key, key)

    return series.map(_map_one)


def parse_single_date(val: Any) -> pd.Timestamp:
    """
    Deterministically parse a single date value without day/month swaps.

    Supports:
    - Timestamp / datetime / date
    - ISO YYYY-MM-DD / YYYY/MM/DD (with optional time)
    - Indian DD-MM-YYYY / DD/MM/YYYY (with optional time)
    - Excel serial date numbers (20000..80000)
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return pd.NaT
    if isinstance(val, pd.Timestamp):
        return pd.NaT if pd.isna(val) else val.normalize()
    if hasattr(val, "year") and hasattr(val, "month") and hasattr(val, "day"):
        return pd.Timestamp(year=val.year, month=val.month, day=val.day)

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if 20000 <= float(val) <= 80000:
            return pd.to_datetime(float(val), unit="D", origin="1899-12-30", errors="coerce").normalize()
        return pd.NaT

    s = str(val).strip()
    if not s or s.lower() in ("nan", "nat", "none", "null", "-"):
        return pd.NaT

    # Excel serial encoded as string
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s):
        num = float(s)
        if 20000 <= num <= 80000:
            return pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce").normalize()

    # Strip trailing time if present (e.g. "2026-12-01 00:00:00" or "01-12-2026T00:00:00")
    s_date = re.split(r"[T\s]+", s)[0].strip()

    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", s_date):
        return pd.to_datetime(s_date, format="%Y-%m-%d", errors="coerce")
    if re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", s_date):
        return pd.to_datetime(s_date, format="%Y/%m/%d", errors="coerce")
    if re.fullmatch(r"\d{1,2}-\d{1,2}-\d{4}", s_date):
        return pd.to_datetime(s_date, format="%d-%m-%Y", errors="coerce")
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", s_date):
        return pd.to_datetime(s_date, format="%d/%m/%Y", errors="coerce")

    return pd.NaT


def parse_report_dates(series: pd.Series) -> pd.Series:
    """Parse an entire Series of dates deterministically (normalized Timestamps)."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce").dt.normalize()
    parsed = series.map(parse_single_date)
    return pd.to_datetime(parsed, errors="coerce").dt.normalize()


def is_html_login_or_error(raw_bytes: bytes) -> bool:
    """Detect whether downloaded bytes represent a portal login page or error HTML."""
    head = raw_bytes[:8192].decode("utf-8", errors="ignore").lower()
    has_html_doc = "<html" in head or "<!doctype" in head
    has_login_form = (
        'type="password"' in head
        or "type='password'" in head
        or ("username" in head and "password" in head and "<form" in head)
        or "session expired" in head
        or "unauthorized" in head
        or "404 not found" in head
        or "500 internal server error" in head
    )
    # Note: HTML-based Excel export starts with <table ...> or <html ...> containing report headers
    if has_login_form:
        return True
    if has_html_doc and "<table" not in head:
        return True
    return False


def _clean_numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype(str).str.replace(",", "", regex=False).str.strip(),
        errors="coerce",
    )


def _find_column(columns: list[str], candidates: list[str]) -> Optional[str]:
    norm_map = {re.sub(r"[\s_]+", "", str(c).strip().lower()): c for c in columns}
    for cand in candidates:
        key = re.sub(r"[\s_]+", "", cand.strip().lower())
        if key in norm_map:
            return norm_map[key]
    return None


def is_service_8000_to_8999(service_num: Any) -> bool:
    try:
        num = int(str(service_num).strip())
        return 8000 <= num <= 8999
    except (ValueError, TypeError):
        return False


def normalize_service_number(s: Any) -> str:
    s_clean = str(s).strip().upper()
    return str(int(s_clean)) if s_clean.isdigit() else s_clean


def read_day_service_report_bytes(content: bytes) -> pd.DataFrame:
    """Read Day Service Report from .xlsx, .xls, or HTML-based Excel export."""
    if not content or not content.strip():
        raise ValueError("Day Service Report file is empty (0 bytes).")
    if is_html_login_or_error(content):
        raise ValueError("Day Service Report appears to be an HTML login or error page, not a valid report.")

    # 1. Modern Excel (.xlsx)
    try:
        df = pd.read_excel(io.BytesIO(content), engine="openpyxl")
        if df is not None and not df.empty and _find_column(list(df.columns), ["Depot", "Ser No", "Date"]):
            return df
    except Exception:
        pass

    # 2. Legacy Excel (.xls)
    try:
        df = pd.read_excel(io.BytesIO(content), engine="xlrd")
        if df is not None and not df.empty and _find_column(list(df.columns), ["Depot", "Ser No", "Date"]):
            return df
    except Exception:
        pass

    # 3. HTML-based Excel export (e.g. <table border='1'><tr><th>SL</th>...</tr>...)
    try:
        html_str = content.decode("utf-8")
    except UnicodeDecodeError:
        html_str = content.decode("latin-1", errors="replace")

    html_clean = re.sub(r' xmlns(?::\w+)?="[^"]*"', "", html_str)
    html_clean = re.sub(r"<html[^>]*>", "<html>", html_clean, count=1, flags=re.IGNORECASE)
    soup = BeautifulSoup(html_clean, "html.parser")

    tables = soup.find_all("table")
    candidate_tables = tables if tables else [soup]
    best_df: Optional[pd.DataFrame] = None

    for tbl in candidate_tables:
        rows = tbl.find_all("tr")
        if not rows:
            continue
        raw_rows = [
            [c.get_text(strip=True) for c in row.find_all(["th", "td"])]
            for row in rows
        ]
        raw_rows = [r for r in raw_rows if any(cell.strip() for cell in r)]
        if not raw_rows:
            continue

        # Locate the header row (handles leading title/banner rows)
        header_idx = None
        for idx, r in enumerate(raw_rows[:10]):
            lower_cells = {re.sub(r"[\s_]+", "", c.strip().lower()) for c in r}
            if "depot" in lower_cells and ("date" in lower_cells or "rptdate" in lower_cells):
                header_idx = idx
                break
        if header_idx is None:
            header_idx = 0

        header = raw_rows[header_idx]
        data_rows = [r for r in raw_rows[header_idx + 1 :] if len(r) == len(header)]
        df = pd.DataFrame(data_rows, columns=header)
        df = df.replace("", pd.NA).dropna(how="all").reset_index(drop=True)
        if _find_column(list(df.columns), ["Depot"]) and _find_column(list(df.columns), ["Date", "RPT_DATE"]):
            if best_df is None or len(df) > len(best_df):
                best_df = df

    if best_df is not None:
        return best_df

    raise ValueError(
        "Could not parse Day Service Report (.xlsx/.xls/HTML). Expected Depot and Date columns."
    )


def read_old_year_passengers_bytes(content: bytes) -> pd.DataFrame:
    """Read Old Year Passengers CSV safely, skipping leading blank/title rows."""
    if not content or not content.strip():
        raise ValueError("Old Year Passengers CSV file is empty (0 bytes).")
    if is_html_login_or_error(content):
        raise ValueError("Old Year Passengers CSV appears to be an HTML login or error page.")

    text = content.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()

    # Find header line containing Depot and RPT_DATE/Date (handles leading blank lines)
    header_line_idx = 0
    for idx, line in enumerate(lines[:15]):
        low = line.lower()
        if "depot" in low and ("rpt_date" in low or "date" in low):
            header_line_idx = idx
            break

    trimmed = "\n".join(lines[header_line_idx:])
    df = pd.read_csv(io.StringIO(trimmed))
    df.columns = [str(c).strip() for c in df.columns]
    df = df.loc[:, ~df.columns.astype(str).str.contains(r"^Unnamed", regex=True)]
    return df.dropna(how="all").reset_index(drop=True)


def load_service_master(service_master_path: Path = SERVICE_MASTER_FILE) -> Optional[pd.DataFrame]:
    if not service_master_path.exists():
        logger.warning(f"Service master not found at {service_master_path}")
        return None
    sm_df = pd.read_csv(service_master_path)
    sm_df.columns = [str(c).strip().lower().replace(" ", "_") for c in sm_df.columns]
    return sm_df


def transform_day_service(
    raw_df: pd.DataFrame,
    sm_df: Optional[pd.DataFrame] = None,
    allowed_depots: Optional[set[str]] = None,
) -> tuple[pd.DataFrame, dict[str, Any], pd.DataFrame]:
    """
    Transform raw Day Service Report into ops_daily_service schema.
    Returns (transformed_df, stats_dict, duplicate_rows_df).
    """
    if allowed_depots is None:
        allowed_depots = load_active_depots()

    stats: dict[str, Any] = {}
    df = raw_df.copy()
    df.columns = [str(c).strip() for c in df.columns]

    logger.info(f"[transform_day_service] Input rows={len(df)}, columns={list(df.columns)}")

    col_depot = _find_column(list(df.columns), ["Depot", "depot"])
    col_date = _find_column(list(df.columns), ["Date", "RPT_DATE", "date", "opd_date"])
    col_ser = _find_column(list(df.columns), ["Ser No", "Ser_No", "service_number", "Service No"])
    col_kms = _find_column(list(df.columns), ["OPD Kms", "OPD_KMS", "actual_kms"])
    col_rev = _find_column(list(df.columns), ["Engs", "revenue", "Earnings"])
    col_seat = _find_column(list(df.columns), ["Seat Cap", "Seat_Cap", "seat_cap"])
    col_occ = _find_column(list(df.columns), ["Occupancy", "OR", "occupancy_ratio"])

    missing_src = [
        name for name, found in [
            ("Depot", col_depot),
            ("Date", col_date),
            ("Ser No", col_ser),
            ("OPD Kms", col_kms),
            ("Engs", col_rev),
            ("Seat Cap", col_seat),
            ("Occupancy", col_occ),
        ]
        if found is None
    ]
    if missing_src:
        raise ValueError(f"Day Service Report missing required columns: {missing_src}. Found: {list(df.columns)}")

    df = df.rename(columns={
        col_depot: "depot",
        col_date: "date",
        col_ser: "service_number",
        col_kms: "actual_kms",
        col_rev: "revenue",
        col_seat: "_seat_cap",
        col_occ: "_occupancy_raw",
    })
    keep = ["depot", "date", "service_number", "actual_kms", "revenue", "_seat_cap", "_occupancy_raw"]
    df = df[keep].copy()

    # Strip summary/total rows before mapping
    summary_mask = df["depot"].map(is_summary_row_label)
    stats["summary_rows_removed"] = int(summary_mask.sum())
    if summary_mask.any():
        df = df[~summary_mask].copy()

    # Normalize service_number and date deterministically
    df["service_number"] = df["service_number"].astype(str).str.strip()
    df["date"] = parse_report_dates(df["date"])
    invalid_dates = int(df["date"].isna().sum())
    stats["invalid_dates_count"] = invalid_dates
    if invalid_dates > 0:
        logger.warning(f"[transform_day_service] Found {invalid_dates} invalid/unparseable dates; dropping those rows.")
        df = df.dropna(subset=["date"]).copy()

    for col in ["actual_kms", "revenue", "_seat_cap", "_occupancy_raw"]:
        df[col] = _clean_numeric(df[col])

    stats["rows_after_load"] = len(df)
    stats["unique_dates"] = sorted(df["date"].dt.strftime("%Y-%m-%d").unique().tolist())

    # Map depot names
    raw_depots = df["depot"].astype(str).str.strip().str.upper().unique().tolist()
    df["depot"] = apply_depot_lookup(df["depot"])
    stats["raw_unique_depots"] = len(raw_depots)
    stats["depots_remapped"] = int(sum(1 for d in raw_depots if DEPOT_LOOKUP.get(d, d) != d))

    unmatched_depots = sorted(set(df["depot"].unique()) - set(allowed_depots))
    if unmatched_depots:
        logger.warning(f"[transform_day_service] Unmatched/filtered depot names ({len(unmatched_depots)}): {unmatched_depots[:15]}")
    stats["unmatched_depots"] = unmatched_depots

    before_filter = len(df)
    df = df[df["depot"].isin(allowed_depots)].copy()
    stats["rows_filtered_out"] = before_filter - len(df)
    stats["matched_depots_count"] = int(df["depot"].nunique())

    # Filter out 8000-8999
    before_8000 = len(df)
    df = df[~df["service_number"].apply(is_service_8000_to_8999)].copy()
    stats["service_8000_8999_removed"] = before_8000 - len(df)

    # Derived columns
    df["seat_kms"] = df["actual_kms"] * df["_seat_cap"]
    df["occupancy_ratio"] = (df["_occupancy_raw"] / 100.0).fillna(0.0)
    df["passenger_kms"] = df["seat_kms"] * df["occupancy_ratio"]

    mask = df["occupancy_ratio"] > 3.0
    df.loc[mask, "occupancy_ratio"] = None
    df.loc[mask, "passenger_kms"] = None
    stats["blanked_high_or"] = int(mask.sum())

    df = df.drop(columns=["_seat_cap", "_occupancy_raw"], errors="ignore")

    # Service master lookup for actual_trips
    df["actual_trips"] = None
    if sm_df is not None and len(sm_df) > 0:
        sm_lookup = sm_df[["depot", "service_number", "planned_kms", "planned_trips"]].copy()
        sm_lookup["depot"] = sm_lookup["depot"].astype(str).str.strip().str.upper()
        sm_lookup["_merge_key"] = sm_lookup["service_number"].apply(normalize_service_number)
        sm_lookup = sm_lookup.drop(columns=["service_number"]).drop_duplicates(subset=["depot", "_merge_key"])

        df["_merge_key"] = df["service_number"].apply(normalize_service_number)
        df = df.merge(sm_lookup, on=["depot", "_merge_key"], how="left")
        df = df.drop(columns=["_merge_key"], errors="ignore")

        df["actual_trips"] = df.apply(
            lambda r: round(r["actual_kms"] * r["planned_trips"] / r["planned_kms"], 2)
            if pd.notna(r.get("planned_kms")) and r["planned_kms"] != 0 and pd.notna(r.get("actual_kms"))
            else None,
            axis=1,
        )
        df = df.drop(columns=["planned_kms", "planned_trips"], errors="ignore")
        stats["trips_calculated"] = int(df["actual_trips"].notna().sum())
        stats["service_master_unmatched"] = int(len(df) - stats["trips_calculated"])
    else:
        stats["trips_calculated"] = 0
        stats["service_master_unmatched"] = len(df)

    # Duplicate aggregation
    dup_mask = df.duplicated(subset=["depot", "date", "service_number"], keep=False)
    stats["duplicate_rows_found"] = int(dup_mask.sum())
    duplicate_rows_df = df[dup_mask].copy().reset_index(drop=True)

    agg_cols = [k for k in ["actual_kms", "actual_trips", "seat_kms", "passenger_kms", "revenue"] if k in df.columns]
    if agg_cols and len(df) > 0:
        df = (
            df.groupby(["depot", "date", "service_number"], as_index=False)[agg_cols]
            .sum(min_count=1)
        )
    else:
        df = df.drop_duplicates(subset=["depot", "date", "service_number"]).reset_index(drop=True)

    if len(df) > 0 and "passenger_kms" in df.columns and "seat_kms" in df.columns:
        df["occupancy_ratio"] = df.apply(
            lambda r: (r["passenger_kms"] / r["seat_kms"])
            if pd.notna(r["seat_kms"]) and r["seat_kms"] != 0
            else None,
            axis=1,
        )
        mask_or = df["occupancy_ratio"] > 3.0
        df.loc[mask_or, "occupancy_ratio"] = None
        df.loc[mask_or, "passenger_kms"] = None
    elif "occupancy_ratio" not in df.columns:
        df["occupancy_ratio"] = pd.Series(dtype=float)

    # EPK cleanup
    if len(df) > 0:
        df["_epk"] = df.apply(
            lambda r: (r["revenue"] / r["actual_kms"])
            if pd.notna(r.get("revenue")) and pd.notna(r.get("actual_kms")) and r["actual_kms"] != 0
            else None,
            axis=1,
        )
        mask_epk_high = df["_epk"] >= 150
        df.loc[mask_epk_high, "actual_kms"] = None
        stats["blanked_actual_kms_epk_150plus"] = int(mask_epk_high.sum())
        df = df.drop(columns=["_epk"], errors="ignore")

        mask_low_kms = df["actual_kms"].between(0, 9)
        df.loc[mask_low_kms, "actual_kms"] = None
        stats["blanked_actual_kms_0_to_9"] = int(mask_low_kms.sum())

        neg_check_cols = [
            c for c in ["actual_kms", "actual_trips", "seat_kms", "passenger_kms", "occupancy_ratio", "revenue"]
            if c in df.columns
        ]
        neg_cells = 0
        for col in neg_check_cols:
            neg_mask = df[col] < 0
            neg_cells += int(neg_mask.sum())
            df.loc[neg_mask, col] = None
        stats["blanked_negative_values"] = neg_cells
    else:
        stats["blanked_actual_kms_epk_150plus"] = 0
        stats["blanked_actual_kms_0_to_9"] = 0
        stats["blanked_negative_values"] = 0

    final_cols = [
        "depot", "date", "service_number", "actual_kms",
        "actual_trips", "seat_kms", "passenger_kms", "occupancy_ratio", "revenue",
    ]
    df = df[[c for c in final_cols if c in df.columns]].copy()
    df["date"] = parse_report_dates(df["date"])
    df["actual_kms"] = pd.to_numeric(df["actual_kms"], errors="coerce").round(0).astype("Int64")
    df["actual_trips"] = pd.to_numeric(df["actual_trips"], errors="coerce").round(2)

    stats["rows_final"] = len(df)
    stats["depots_final"] = int(df["depot"].nunique()) if len(df) > 0 else 0
    logger.info(
        f"[transform_day_service] Completed: rows_after_load={stats['rows_after_load']}, "
        f"filtered_out={stats['rows_filtered_out']}, matched_depots={stats['matched_depots_count']}, "
        f"trips_calc={stats['trips_calculated']}, dups={stats['duplicate_rows_found']}, "
        f"rows_final={stats['rows_final']}"
    )
    return df, stats, duplicate_rows_df


def transform_service_wise(
    raw_df: pd.DataFrame,
    allowed_depots: Optional[set[str]] = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Transform Old Year Passengers CSV into ops_daily schema."""
    if allowed_depots is None:
        allowed_depots = load_active_depots()

    stats: dict[str, Any] = {}
    df = raw_df.copy()
    df.columns = [str(c).strip() for c in df.columns]

    logger.info(f"[transform_service_wise] Input rows={len(df)}, columns={list(df.columns)}")

    col_depot = _find_column(list(df.columns), ["Depot", "depot"])
    col_date = _find_column(list(df.columns), ["RPT_DATE", "Date", "date", "report_date"])
    col_psng = _find_column(list(df.columns), ["Psng_Total", "passengers_per_day", "Psng Total"])
    col_kms = _find_column(list(df.columns), ["OPD_KMS", "OPD Kms", "actual_kms"])
    col_or = _find_column(list(df.columns), ["OR_Total", "OR Total", "occupancy_ratio"])

    missing_src = [
        name for name, found in [
            ("Depot", col_depot),
            ("RPT_DATE", col_date),
            ("Psng_Total", col_psng),
            ("OPD_KMS", col_kms),
            ("OR_Total", col_or),
        ]
        if found is None
    ]
    if missing_src:
        raise ValueError(f"Old Year Passengers CSV missing required columns: {missing_src}. Found: {list(df.columns)}")

    df = df.rename(columns={
        col_depot: "depot",
        col_date: "date",
        col_psng: "passengers_per_day",
        col_kms: "actual_kms",
        col_or: "occupancy_ratio",
    })
    df = df[["depot", "date", "passengers_per_day", "actual_kms", "occupancy_ratio"]].copy()

    # Remove corporation/total summary rows
    summary_mask = df["depot"].map(is_summary_row_label)
    stats["summary_rows_removed"] = int(summary_mask.sum())
    if summary_mask.any():
        df = df[~summary_mask].copy()

    for col in ["passengers_per_day", "actual_kms", "occupancy_ratio"]:
        df[col] = _clean_numeric(df[col])

    df["date"] = parse_report_dates(df["date"])
    invalid_dates = int(df["date"].isna().sum())
    stats["invalid_dates_count"] = invalid_dates
    if invalid_dates > 0:
        logger.warning(f"[transform_service_wise] Found {invalid_dates} invalid/unparseable dates; dropping those rows.")
        df = df.dropna(subset=["date"]).copy()

    stats["rows_after_load"] = len(df)
    stats["unique_dates"] = sorted(df["date"].dt.strftime("%Y-%m-%d").unique().tolist())

    raw_depots = df["depot"].astype(str).str.strip().str.upper().unique().tolist()
    df["depot"] = apply_depot_lookup(df["depot"])
    stats["raw_unique_depots"] = len(raw_depots)
    stats["depots_remapped"] = int(sum(1 for d in raw_depots if DEPOT_LOOKUP.get(d, d) != d))

    unmatched_depots = sorted(set(df["depot"].unique()) - set(allowed_depots))
    if unmatched_depots:
        logger.warning(f"[transform_service_wise] Unmatched/filtered depot names ({len(unmatched_depots)}): {unmatched_depots[:15]}")
    stats["unmatched_depots"] = unmatched_depots

    before_filter = len(df)
    df = df[df["depot"].isin(allowed_depots)].copy()
    stats["rows_filtered_out"] = before_filter - len(df)
    stats["matched_depots_count"] = int(df["depot"].nunique())

    df["occupancy_ratio"] = df["occupancy_ratio"] / 100.0
    mask = df["occupancy_ratio"] > 2.0
    df.loc[mask, "occupancy_ratio"] = None
    stats["blanked_high_or"] = int(mask.sum())

    before_dup = len(df)
    df = df.drop_duplicates(subset=["depot", "date"], keep="first").reset_index(drop=True)
    stats["removed_duplicates"] = before_dup - len(df)

    df["actual_kms"] = pd.to_numeric(df["actual_kms"], errors="coerce").round(0).astype("Int64")
    df["passengers_per_day"] = pd.to_numeric(df["passengers_per_day"], errors="coerce").round(0).astype("Int64")

    stats["rows_final"] = len(df)
    stats["depots_final"] = int(df["depot"].nunique()) if len(df) > 0 else 0
    logger.info(
        f"[transform_service_wise] Completed: rows_after_load={stats['rows_after_load']}, "
        f"filtered_out={stats['rows_filtered_out']}, matched_depots={stats['matched_depots_count']}, "
        f"removed_dups={stats['removed_duplicates']}, rows_final={stats['rows_final']}"
    )
    return df, stats


def derive_filename_service(df: pd.DataFrame) -> str:
    unique_dates = parse_report_dates(df["date"]).dropna().unique()
    if len(unique_dates) == 1:
        return f"ops_daily_service_{pd.Timestamp(unique_dates[0]).strftime('%Y-%m-%d')}.csv"
    return "ops_daily_service.csv"


def derive_filename_daily(df: pd.DataFrame) -> str:
    unique_dates = parse_report_dates(df["date"]).dropna().unique()
    if len(unique_dates) == 1:
        return f"ops_daily_{pd.Timestamp(unique_dates[0]).strftime('%Y-%m-%d')}.csv"
    return "ops_daily.csv"


def df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    out = df.copy()
    out["date"] = parse_report_dates(out["date"]).dt.strftime("%Y-%m-%d")
    return out.to_csv(index=False).encode("utf-8")


def atomic_write_csv_bytes(csv_bytes: bytes, dest_path: Path) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f".{dest_path.name}.{os.getpid()}.tmp")
    with open(tmp_path, "wb") as f:
        f.write(csv_bytes)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, dest_path)


def transform_and_write_inbound(
    service_data_path: Path,
    old_year_passengers_path: Path,
    expected_upload_date: str,
    inbound_folder: Optional[Path] = None,
    service_master_path: Path = SERVICE_MASTER_FILE,
    depot_master_path: Path = DEPOT_MASTER_FILE,
) -> dict[str, Any]:
    """
    End-to-end approved backend transformation for both source reports.
    Validates non-empty output and exact date match before atomically writing inbound CSVs.
    """
    if inbound_folder is None:
        inbound_folder = get_inbound_folder()

    allowed = load_active_depots(depot_master_path)
    sm_df = load_service_master(service_master_path)

    svc_raw = read_day_service_report_bytes(service_data_path.read_bytes())
    svc_df, svc_stats, dup_df = transform_day_service(svc_raw, sm_df, allowed_depots=allowed)
    if svc_df.empty:
        raise ValueError(
            f"Transformed service DataFrame has 0 records (stats={svc_stats}). Refusing to write header-only CSV."
        )
    svc_dates = sorted(parse_report_dates(svc_df["date"]).dropna().dt.strftime("%Y-%m-%d").unique().tolist())
    if svc_dates != [expected_upload_date]:
        raise ValueError(
            f"Transformed service dates {svc_dates} do not match expected upload_date {expected_upload_date}."
        )

    daily_raw = read_old_year_passengers_bytes(old_year_passengers_path.read_bytes())
    daily_df, daily_stats = transform_service_wise(daily_raw, allowed_depots=allowed)
    if daily_df.empty:
        raise ValueError(
            f"Transformed daily DataFrame has 0 records (stats={daily_stats}). Refusing to write header-only CSV."
        )
    daily_dates = sorted(parse_report_dates(daily_df["date"]).dropna().dt.strftime("%Y-%m-%d").unique().tolist())
    if daily_dates != [expected_upload_date]:
        raise ValueError(
            f"Transformed daily dates {daily_dates} do not match expected upload_date {expected_upload_date}."
        )

    svc_filename = derive_filename_service(svc_df)
    daily_filename = derive_filename_daily(daily_df)
    svc_dest = inbound_folder / svc_filename
    daily_dest = inbound_folder / daily_filename

    atomic_write_csv_bytes(df_to_csv_bytes(svc_df), svc_dest)
    atomic_write_csv_bytes(df_to_csv_bytes(daily_df), daily_dest)

    return {
        "service_file": svc_dest,
        "daily_file": daily_dest,
        "service_stats": svc_stats,
        "daily_stats": daily_stats,
        "service_rows": len(svc_df),
        "daily_rows": len(daily_df),
        "duplicate_rows_count": len(dup_df),
    }
