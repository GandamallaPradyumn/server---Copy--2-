"""
Comprehensive automated test suite for TGSRTC End-to-End Automation System.
Covers all 30 required production, validation, catch-up, failure, and recovery scenarios
using isolated temporary directories and mocks (never modifies production DB/files).
"""

from __future__ import annotations

import json
import sys
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tgsrtc_automation_agent as agent_mod
from dynamic_scheduling_master.src.dynamic_scheduling.data_pipeline import (
    GOLD_COLUMNS,
    INBOUND_COLUMNS,
    PREDICTIONS_COLUMNS,
    SERVICE_INBOUND_COLUMNS,
    coerce_depot_types,
    coerce_service_types,
    validate_service_inbound,
    verify_date_in_gold,
)
from dynamic_scheduling_master.src.dynamic_scheduling.demand_prediction import (
    DEFAULT_CONFIG,
    add_predictions,
)
from dynamic_scheduling_master.src.dynamic_scheduling.transformer import (
    DEPOT_LOOKUP,
    parse_report_dates,
    read_day_service_report_bytes,
    read_old_year_passengers_bytes,
    transform_and_write_inbound,
    transform_day_service,
    transform_service_wise,
)


# ---------------------------------------------------------------------------
# Helpers to build valid synthetic source reports & outputs
# ---------------------------------------------------------------------------
TEST_DEPOTS = {"CONTONMENT", "KARIMNAGAR-I", "NIZAMABAD-I", "WARANGAL-I"}
RAW_DEPOTS = ["CONTONMENT", "KARIMNAGAR-1", "NIZAMABAD-I", "WARANGAL-I"]


def _write_passengers_csv(path: Path, rpt_dates: list[str], depots: list[str] = RAW_DEPOTS) -> Path:
    rows = []
    for i, (d, dt_str) in enumerate(zip(depots, rpt_dates), 1):
        rows.append({
            "SL. NO": i,
            "Zone": "TEST ZONE",
            "Region": "TEST REGION",
            "Depot": d,
            "RPT_DATE": dt_str,
            "Day": "Thursday",
            "Tidhi": "Saptami",
            "OPD_KMS": 25000 + i * 100,
            "Psng_Total": 90000 + i * 500,
            "OR_Total": 85.5,
        })
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _write_service_html_excel(path: Path, svc_dates: list[str], depots: list[str] = RAW_DEPOTS) -> Path:
    trs = [
        "<tr><th>SL</th><th>Date</th><th>Zone</th><th>Region</th><th>Depot</th>"
        "<th>Dpt Code</th><th>Ser No</th><th>Ser Type</th><th>Long Type</th>"
        "<th>Route</th><th>Day Schedule</th><th>Sch R Kms</th><th>OPD Kms</th>"
        "<th>Can Kms</th><th>Engs</th><th>EPK</th><th>Occupancy</th><th>BF</th><th>Seat Cap</th></tr>"
    ]
    for i, (d, dt_str) in enumerate(zip(depots, svc_dates), 1):
        trs.append(
            f"<tr><td>{i}</td><td>{dt_str}</td><td>Z</td><td>R</td><td>{d}</td>"
            f"<td>01</td><td>00{i}1</td><td>EXP</td><td>LONG</td><td>R1</td><td>1</td>"
            f"<td>300</td><td>250</td><td>0</td><td>12500</td><td>50.0</td>"
            f"<td>82.5</td><td>100</td><td>45</td></tr>"
        )
    html = "<table border='1'>" + "".join(trs) + "</table>"
    path.write_text(html, encoding="utf-8")
    return path


def _write_valid_inbound(svc_path: Path, daily_path: Path, upload_date: str, depots=TEST_DEPOTS) -> None:
    svc_rows = []
    daily_rows = []
    for i, d in enumerate(sorted(depots), 1):
        svc_rows.append({
            "depot": d,
            "date": upload_date,
            "service_number": f"S{i}",
            "actual_kms": 250,
            "actual_trips": 2.0,
            "seat_kms": 11250.0,
            "passenger_kms": 9000.0,
            "occupancy_ratio": 0.80,
            "revenue": 12500.0,
        })
        daily_rows.append({
            "depot": d,
            "date": upload_date,
            "passengers_per_day": 90000,
            "actual_kms": 25000,
            "occupancy_ratio": 0.85,
        })
    pd.DataFrame(svc_rows).to_csv(svc_path, index=False)
    pd.DataFrame(daily_rows).to_csv(daily_path, index=False)


def _write_schedule_dir(root: Path, sched_date: str, depots=TEST_DEPOTS) -> Path:
    d_dir = root / sched_date
    d_dir.mkdir(parents=True, exist_ok=True)
    for d in depots:
        df = pd.DataFrame([{
            "service_number": "S1",
            "route": "R1",
            "product": "EXP",
            "dep_time": "08:00",
            "allocated_pkm": 10000.0,
            "planned_kms": 250.0,
            "revenue": 12500.0,
            "epk": 50.0,
            "or": 0.85,
            "cpk": 25.0,
            "quadrant": "UNDERSUPPLY",
            "contribution": 6250.0,
            "action": "NO_CHANGE",
            "suggested_new_slot": None,
            "reason": "Within policy bounds",
            "depot": d,
        }])
        df.to_excel(d_dir / f"epk_schedule_{d}_{sched_date}.xlsx", index=False)
        with open(d_dir / f"epk_summary_{d}_{sched_date}.json", "w", encoding="utf-8") as f:
            json.dump({"depot": d, "target_date": sched_date, "total_services": 1}, f)
    return d_dir


def _write_predictions(pred_path: Path, pred_dates: list[str], depots=TEST_DEPOTS) -> None:
    rows = []
    for pd_str in pred_dates:
        for d in sorted(depots):
            rows.append({
                "run_date": pd.to_datetime(pd_str),
                "prediction_date": pd.to_datetime(pd_str),
                "depot": d,
                "predicted_passenger_kms": 1500000.0,
                "actual_passenger_kms": None,
                "assumed_or": 0.85,
                "actual_or": None,
                "estimated_kms": 39000.0,
                "actual_kms": None,
                "bus_capacity": 45,
                "estimated_buses": 156,
                "actual_buses": None,
                "pkm_error": None,
                "pkm_error_pct": None,
                "km_error": None,
                "km_error_pct": None,
                "status": "pending",
            })
    pd.DataFrame(rows).to_parquet(pred_path, index=False)


# ---------------------------------------------------------------------------
# 1-6: Date calculation, transitions & prediction horizon alignment
# ---------------------------------------------------------------------------
class TestDateRulesAndTransitions:
    def test_04_month_end_transition(self):
        res = agent_mod.calculate_dates_for_upload(date(2026, 11, 30))
        assert res["upload_date"] == date(2026, 11, 30)
        assert res["expected_prediction_date"] == date(2026, 12, 1)
        assert res["expected_schedule_date"] == date(2026, 12, 1)

    def test_05_year_end_transition(self):
        res = agent_mod.calculate_dates_for_upload(date(2026, 12, 31))
        assert res["expected_prediction_date"] == date(2027, 1, 1)
        assert res["expected_schedule_date"] == date(2027, 1, 1)

    def test_06_leap_year_transition(self):
        r1 = agent_mod.calculate_dates_for_upload(date(2024, 2, 28))
        r2 = agent_mod.calculate_dates_for_upload(date(2024, 2, 29))
        assert r1["expected_schedule_date"] == date(2024, 2, 29)
        assert r2["expected_schedule_date"] == date(2024, 3, 1)

    def test_future_date_rejected(self):
        today = date(2026, 12, 2)
        with pytest.raises(agent_mod.ValidationError):
            agent_mod.validate_upload_date_allowed(date(2026, 12, 2), today_ist=today)
        with pytest.raises(agent_mod.ValidationError):
            agent_mod.validate_upload_date_allowed(date(2026, 12, 3), today_ist=today)
        agent_mod.validate_upload_date_allowed(date(2026, 12, 1), today_ist=today)

    def test_26_prediction_horizon_reconciled_to_upload_plus_1(self):
        assert DEFAULT_CONFIG["forecast"]["horizon"] == 1
        cfg_path = ROOT / "dynamic_scheduling_master" / "model" / "xgb_v1" / "config.yaml"
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        assert cfg["forecast"]["horizon"] == 1


# ---------------------------------------------------------------------------
# 2, 3, 7: Pending date discovery & sequential catch-up
# ---------------------------------------------------------------------------
class TestPendingDateDiscovery:
    def test_02_multiple_pending_dates(self, tmp_path):
        state = agent_mod.StateStore(tmp_path / "state.json")
        today = date(2026, 12, 2)
        complete_dates = {"2026-11-25"}

        def fake_checker(d: date, depots):
            return {"complete": d.isoformat() in complete_dates}

        pending, last_comp, yest = agent_mod.discover_pending_dates(
            today_ist=today,
            expected_depots=TEST_DEPOTS,
            state_store=state,
            recovery_start_date="2026-11-25",
            artifact_checker=fake_checker,
        )
        assert yest == date(2026, 12, 1)
        assert last_comp == "2026-11-25"
        assert [d.isoformat() for d in pending] == [
            "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01"
        ]

    def test_03_missing_intermediate_date_detected_first(self, tmp_path):
        state = agent_mod.StateStore(tmp_path / "state.json")
        today = date(2026, 12, 2)
        # 2026-11-28 is missing even though 11-29..12-01 exist
        complete_dates = {"2026-11-26", "2026-11-27", "2026-11-29", "2026-11-30", "2026-12-01"}

        def fake_checker(d: date, depots):
            return {"complete": d.isoformat() in complete_dates}

        pending, last_comp, _ = agent_mod.discover_pending_dates(
            today_ist=today,
            expected_depots=TEST_DEPOTS,
            state_store=state,
            recovery_start_date="2026-11-26",
            artifact_checker=fake_checker,
        )
        assert last_comp == "2026-11-27"
        assert [d.isoformat() for d in pending] == ["2026-11-28"]

    def test_07_no_pending_dates(self, tmp_path):
        state = agent_mod.StateStore(tmp_path / "state.json")
        today = date(2026, 12, 2)
        pending, last_comp, _ = agent_mod.discover_pending_dates(
            today_ist=today,
            expected_depots=TEST_DEPOTS,
            state_store=state,
            recovery_start_date="2026-11-29",
            artifact_checker=lambda d, depots: {"complete": True},
        )
        assert pending == []
        assert last_comp == "2026-12-01"


# ---------------------------------------------------------------------------
# 8-15: Strict source report & inbound validation
# ---------------------------------------------------------------------------
class TestStrictValidation:
    def test_08_source_data_not_yet_available_zero_rows(self, tmp_path):
        p_csv = tmp_path / "p.csv"
        s_xlsx = tmp_path / "s.xlsx"
        p_csv.write_text("SL. NO,Depot,RPT_DATE,OPD_KMS,Psng_Total,OR_Total\n", encoding="utf-8")
        s_xlsx.write_text("<table><tr><th>SL</th><th>Date</th><th>Depot</th><th>Ser No</th><th>OPD Kms</th><th>Engs</th><th>Seat Cap</th><th>Occupancy</th></tr></table>", encoding="utf-8")
        with pytest.raises(agent_mod.WaitingForSourceDataError):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_09_empty_downloaded_report_rejected(self, tmp_path):
        p_csv = tmp_path / "p.csv"
        s_xlsx = tmp_path / "s.xlsx"
        p_csv.write_bytes(b"")
        s_xlsx.write_bytes(b"")
        with pytest.raises(agent_mod.ValidationError):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_html_login_page_rejected(self, tmp_path):
        p_csv = tmp_path / "p.csv"
        s_xlsx = tmp_path / "s.xlsx"
        p_csv.write_text("<html><form><input type='password'/></form></html>", encoding="utf-8")
        _write_service_html_excel(s_xlsx, ["2026-11-26"] * 4)
        with pytest.raises(agent_mod.ValidationError):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_10_header_only_transformed_csv_rejected(self, tmp_path):
        svc = tmp_path / "ops_daily_service_2026-11-26.csv"
        daily = tmp_path / "ops_daily_2026-11-26.csv"
        svc.write_text(",".join(SERVICE_INBOUND_COLUMNS) + "\n", encoding="utf-8")
        daily.write_text(",".join(INBOUND_COLUMNS) + "\n", encoding="utf-8")
        with pytest.raises(agent_mod.ValidationError, match="zero records"):
            agent_mod.validate_inbound_files(svc, daily, "2026-11-26", TEST_DEPOTS)
        assert len(validate_service_inbound(pd.read_csv(svc))) > 0

    def test_11_incorrect_source_report_date_rejected(self, tmp_path):
        p_csv = _write_passengers_csv(tmp_path / "p.csv", ["25-11-2026"] * 4)
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-25"] * 4)
        with pytest.raises(agent_mod.ValidationError, match="mismatch"):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_11b_ambiguous_day_month_01_12_parsed_deterministically(self, tmp_path):
        p_csv = _write_passengers_csv(tmp_path / "p.csv", ["01-12-2026"] * 4)
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-12-01"] * 4)
        res = agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-12-01", TEST_DEPOTS)
        assert res["date"] == "2026-12-01"
        assert res["passengers_rows"] == 4

    def test_12_missing_date_column_rejected(self, tmp_path):
        p_csv = tmp_path / "p.csv"
        pd.DataFrame([{"Depot": "CONTONMENT", "Psng_Total": 1000, "OPD_KMS": 500, "OR_Total": 80}]).to_csv(p_csv, index=False)
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        with pytest.raises(agent_mod.ValidationError, match="missing required columns"):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_13_multiple_report_dates_rejected(self, tmp_path):
        p_csv = _write_passengers_csv(
            tmp_path / "p.csv", ["26-11-2026", "26-11-2026", "27-11-2026", "26-11-2026"]
        )
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        with pytest.raises(agent_mod.ValidationError, match="mismatch"):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_14_invalid_date_values_rejected(self, tmp_path):
        p_csv = _write_passengers_csv(
            tmp_path / "p.csv", ["26-11-2026", "NOT-A-DATE", "26-11-2026", "26-11-2026"]
        )
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        with pytest.raises(agent_mod.ValidationError, match="invalid/unparseable date"):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)

    def test_15_missing_depot_records_and_summary_rows_excluded(self, tmp_path):
        # Only 3 depots + a TOTAL corporation summary row -> missing WARANGAL-I must fail
        p_csv = _write_passengers_csv(
            tmp_path / "p.csv",
            ["26-11-2026"] * 4,
            depots=["CONTONMENT", "KARIMNAGAR-1", "NIZAMABAD-I", "CORPORATION TOTAL"],
        )
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        with pytest.raises(agent_mod.ValidationError, match="depot coverage incomplete"):
            agent_mod.validate_source_reports(p_csv, s_xlsx, "2026-11-26", TEST_DEPOTS)


# ---------------------------------------------------------------------------
# 16-25: Gold, predictions, schedules, DB failure, restart, lock, historical preservation
# ---------------------------------------------------------------------------
class TestVerificationAndRecovery:
    def test_16_existing_stale_gold_file_rejected(self, tmp_path):
        gold_d = tmp_path / "ops_daily_gold.parquet"
        gold_s = tmp_path / "ops_daily_service_gold.parquet"
        # Gold only has 2026-11-25, NOT 2026-11-26
        pd.DataFrame([
            {"depot": d, "date": pd.Timestamp("2026-11-25"), "passenger_kms": 100000.0}
            for d in TEST_DEPOTS
        ]).to_parquet(gold_d, index=False)
        pd.DataFrame([
            {"depot": d, "date": pd.Timestamp("2026-11-25"), "service_number": "S1", "actual_kms": 200.0}
            for d in TEST_DEPOTS
        ]).to_parquet(gold_s, index=False)
        res = verify_date_in_gold(date(2026, 11, 26), TEST_DEPOTS, gold_d, gold_s)
        assert res["ok"] is False
        assert any("0 rows" in e for e in res["errors"])

    def test_17_and_18_missing_or_older_prediction_date_rejected(self, tmp_path):
        pred_file = tmp_path / "daily_predictions.parquet"
        _write_predictions(pred_file, ["2026-11-26"])  # Older date only
        res = agent_mod.verify_predictions_for_date(date(2026, 11, 27), TEST_DEPOTS, pred_file)
        assert res["ok"] is False
        assert "not found" in res["errors"][0]

    def test_19_and_20_incomplete_schedule_dir_and_missing_depot_rejected(self, tmp_path):
        sched_root = tmp_path / "dynamic_schedule"
        # Empty dir
        (sched_root / "2026-11-27").mkdir(parents=True)
        r_empty = agent_mod.verify_schedule_outputs_for_date(date(2026, 11, 27), TEST_DEPOTS, sched_root)
        assert r_empty["ok"] is False

        # Only 3 of 4 depots
        _write_schedule_dir(sched_root, "2026-11-27", depots={"CONTONMENT", "KARIMNAGAR-I", "NIZAMABAD-I"})
        r_partial = agent_mod.verify_schedule_outputs_for_date(date(2026, 11, 27), TEST_DEPOTS, sched_root)
        assert r_partial["ok"] is False
        assert r_partial["missing_depots"] == ["WARANGAL-I"]
        assert r_partial["verified_depots"] == 3

    def test_21_database_connection_failure_stops_and_marks_failed(self, tmp_path):
        state = agent_mod.StateStore(tmp_path / "state.json")
        agent = agent_mod.TGSRTCAutomationAgent(TEST_DEPOTS, state)
        p_csv = _write_passengers_csv(tmp_path / "p.csv", ["26-11-2026"] * 4)
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        inbound_dir = tmp_path / "inbound"
        inbound_dir.mkdir()

        with patch.object(agent, "start_browser"), \
             patch.object(agent, "ensure_portal_session"), \
             patch.object(agent, "download_old_year_passengers", return_value=p_csv), \
             patch.object(agent, "download_service_data", return_value=s_xlsx), \
             patch.object(agent, "upload_and_transform_via_admin_ui", side_effect=RuntimeError("use backend")), \
             patch.object(agent_mod, "INBOUND_FOLDER", inbound_dir), \
             patch.object(agent_mod, "DEPOT_MASTER_FILE", tmp_path / "dm.csv"), \
             patch.object(agent_mod, "run_daily_pipeline", side_effect=ConnectionError("MySQL down")), \
             patch.object(agent_mod, "RETRY_BASE_DELAY_SECONDS", 0):
            pd.DataFrame({"depot": sorted(TEST_DEPOTS)}).to_csv(tmp_path / "dm.csv", index=False)
            with pytest.raises(ConnectionError):
                agent.process_single_date(date(2026, 11, 26), "run1", 1, 1)

        rec = state.get_date_record("2026-11-26")
        assert rec["overall_status"] == "FAILED"
        assert "MySQL down" in rec["error_details"]

    def test_22_server_restart_recovery_revalidates_before_trusting_state(self, tmp_path):
        state_path = tmp_path / "state.json"
        state = agent_mod.StateStore(state_path)
        # Simulate stale/lying SUCCESS flag in state file when artifact is actually missing
        state.mark_completed("2026-11-26")

        state_reloaded = agent_mod.StateStore(state_path)
        pending, _, _ = agent_mod.discover_pending_dates(
            today_ist=date(2026, 11, 28),
            expected_depots=TEST_DEPOTS,
            state_store=state_reloaded,
            recovery_start_date="2026-11-26",
            artifact_checker=lambda d, depots: {"complete": False},
        )
        assert [d.isoformat() for d in pending] == ["2026-11-26", "2026-11-27"]

    def test_23_and_25_idempotent_predictions_preserve_historical_data(self, tmp_path):
        pred_file = tmp_path / "daily_predictions.parquet"
        _write_predictions(pred_file, ["2026-11-25", "2026-11-26"])
        df_hist = pd.read_parquet(pred_file)
        df_hist.loc[df_hist["prediction_date"] == pd.Timestamp("2026-11-25"), "status"] = "completed"
        depot_preds = {d: 1800000.0 for d in TEST_DEPOTS}

        # Re-running 2026-11-27 twice must not duplicate rows or alter 2026-11-25
        out = add_predictions(df_hist, "2026-11-27", "2026-11-27", depot_preds, replace_existing=True)
        out = add_predictions(out, "2026-11-27", "2026-11-27", depot_preds, replace_existing=True)
        assert len(out[out["prediction_date"] == pd.Timestamp("2026-11-27")]) == len(TEST_DEPOTS)
        assert (out[out["prediction_date"] == pd.Timestamp("2026-11-25")]["status"] == "completed").all()

    def test_24_overlapping_crontab_execution_blocked_by_lock(self, tmp_path):
        lock_file = tmp_path / "test.lock"
        lock1 = agent_mod.ExecutionLock(lock_file)
        lock2 = agent_mod.ExecutionLock(lock_file)
        assert lock1.acquire() is True
        try:
            assert lock2.acquire() is False
        finally:
            lock1.release()
        assert lock2.acquire() is True
        lock2.release()


# ---------------------------------------------------------------------------
# 27-30: CLI modes (dry-run, verify-only), transformation recovery, full catch-up
# ---------------------------------------------------------------------------
class TestCLIModesAndEndToEnd:
    def test_27_dry_run_mode_no_modifications(self, tmp_path, capsys):
        lock_file = tmp_path / "lock"
        state_file = tmp_path / "state.json"
        dm_file = tmp_path / "depot_master.csv"
        pd.DataFrame({"depot": sorted(TEST_DEPOTS)}).to_csv(dm_file, index=False)

        with patch.object(agent_mod, "LOCK_FILE", lock_file), \
             patch.object(agent_mod, "STATE_FILE", state_file), \
             patch.object(agent_mod, "DEPOT_MASTER_FILE", dm_file), \
             patch.object(agent_mod, "get_ist_today", return_value=date(2026, 12, 2)), \
             patch.object(agent_mod, "RECOVERY_START_DATE", "2026-11-30"), \
             patch.object(agent_mod, "check_date_artifacts_complete", return_value={"complete": False}):
            rc = agent_mod.main(["--dry-run"])

        assert rc == agent_mod.EXIT_SUCCESS
        out = capsys.readouterr().out
        assert "DRY-RUN MODE" in out
        assert "Upload=2026-11-30 -> Prediction=2026-12-01 -> Schedule=2026-12-01" in out
        assert "Upload=2026-12-01 -> Prediction=2026-12-02 -> Schedule=2026-12-02" in out

    def test_28_verify_only_mode(self, tmp_path):
        lock_file = tmp_path / "lock"
        state_file = tmp_path / "state.json"
        dm_file = tmp_path / "depot_master.csv"
        pd.DataFrame({"depot": sorted(TEST_DEPOTS)}).to_csv(dm_file, index=False)

        ok_backend = {
            "complete": True,
            "sql": {"ok": True, "errors": []},
            "gold": {"ok": True, "errors": []},
            "predictions": {"ok": True, "errors": []},
            "schedule": {"ok": True, "verified_depots": 4, "expected_depots": 4, "errors": []},
        }
        with patch.object(agent_mod, "LOCK_FILE", lock_file), \
             patch.object(agent_mod, "STATE_FILE", state_file), \
             patch.object(agent_mod, "DEPOT_MASTER_FILE", dm_file), \
             patch.object(agent_mod, "get_ist_today", return_value=date(2026, 12, 2)), \
             patch.object(agent_mod, "check_date_artifacts_complete", return_value=ok_backend), \
             patch.object(agent_mod.TGSRTCAutomationAgent, "start_browser"), \
             patch.object(agent_mod.TGSRTCAutomationAgent, "close_browser"), \
             patch.object(agent_mod.TGSRTCAutomationAgent, "verify_admin_view_raw_data"), \
             patch.object(agent_mod.TGSRTCAutomationAgent, "verify_jn_dashboard"):
            rc = agent_mod.main(["--date", "2026-12-01", "--verify-only"])

        assert rc == agent_mod.EXIT_SUCCESS

    def test_29_recovery_after_failed_transformation_uses_backend_transformer(self, tmp_path):
        p_csv = _write_passengers_csv(tmp_path / "p.csv", ["26-11-2026"] * 4)
        s_xlsx = _write_service_html_excel(tmp_path / "s.xlsx", ["2026-11-26"] * 4)
        dm_file = tmp_path / "depot_master.csv"
        pd.DataFrame({"depot": sorted(TEST_DEPOTS)}).to_csv(dm_file, index=False)
        sm_file = tmp_path / "service_master.csv"
        pd.DataFrame([{
            "depot": "CONTONMENT", "service_number": "11", "planned_kms": 250.0, "planned_trips": 2
        }]).to_csv(sm_file, index=False)
        inbound_dir = tmp_path / "inbound"

        res = transform_and_write_inbound(
            s_xlsx, p_csv, "2026-11-26",
            inbound_folder=inbound_dir,
            service_master_path=sm_file,
            depot_master_path=dm_file,
        )
        assert res["service_rows"] == 4
        assert res["daily_rows"] == 4
        val = agent_mod.validate_inbound_files(
            res["service_file"], res["daily_file"], "2026-11-26", TEST_DEPOTS
        )
        assert val["service_depots"] == 4
        assert val["daily_depots"] == 4

    def test_01_and_30_full_daily_and_catchup_completion(self, tmp_path, capsys):
        lock_file = tmp_path / "lock"
        state_file = tmp_path / "state.json"
        dm_file = tmp_path / "depot_master.csv"
        pd.DataFrame({"depot": sorted(TEST_DEPOTS)}).to_csv(dm_file, index=False)
        sm_file = tmp_path / "service_master.csv"
        pd.DataFrame([{
            "depot": "CONTONMENT", "service_number": "11", "planned_kms": 250.0, "planned_trips": 2
        }]).to_csv(sm_file, index=False)

        inbound_dir = tmp_path / "inbound"
        inbound_dir.mkdir()
        gold_d = tmp_path / "ops_daily_gold.parquet"
        gold_s = tmp_path / "ops_daily_service_gold.parquet"
        pred_file = tmp_path / "daily_predictions.parquet"
        sched_root = tmp_path / "dynamic_schedule"

        completed_dates: set[str] = {"2026-11-29"}

        def fake_checker(d: date, depots):
            return {"complete": d.isoformat() in completed_dates}

        def fake_dl_psng(u_str: str) -> Path:
            return _write_passengers_csv(tmp_path / f"psng_{u_str}.csv", [u_str] * 4)

        def fake_dl_svc(u_str: str) -> Path:
            return _write_service_html_excel(tmp_path / f"svc_{u_str}.xlsx", [u_str] * 4)

        def fake_pipeline(**kwargs):
            # Ingest whatever inbound CSVs exist into gold parquets
            all_d, all_s = [], []
            if gold_d.exists():
                all_d.append(pd.read_parquet(gold_d))
            if gold_s.exists():
                all_s.append(pd.read_parquet(gold_s))
            for f in inbound_dir.glob("ops_daily_2*.csv"):
                df = pd.read_csv(f)
                df["date"] = pd.to_datetime(df["date"])
                df["passenger_kms"] = 1000000.0
                all_d.append(df)
                f.unlink()
            for f in inbound_dir.glob("ops_daily_service_2*.csv"):
                df = pd.read_csv(f)
                df["date"] = pd.to_datetime(df["date"])
                all_s.append(df)
                f.unlink()
            pd.concat(all_d, ignore_index=True).to_parquet(gold_d, index=False)
            pd.concat(all_s, ignore_index=True).to_parquet(gold_s, index=False)
            return {"depot_files_processed": 1, "service_files_processed": 1, "errors": []}

        def fake_pred(as_of_date: date, replace_existing: bool = True):
            p_dt = as_of_date + timedelta(days=1)
            existing = pd.read_parquet(pred_file) if pred_file.exists() else pd.DataFrame(columns=PREDICTIONS_COLUMNS)
            updated = add_predictions(existing, p_dt.isoformat(), p_dt.isoformat(), {d: 1500000.0 for d in TEST_DEPOTS}, replace_existing=True)
            updated.to_parquet(pred_file, index=False)
            return {"prediction_date": p_dt.isoformat()}

        def fake_sched(target_date: date, engine: str = "epk", require_predictions: bool = True):
            _write_schedule_dir(sched_root, target_date.isoformat(), TEST_DEPOTS)
            return {"target_date": target_date.isoformat(), "depots_processed": len(TEST_DEPOTS), "failed_depots": []}

        patches = [
            patch.object(agent_mod, "LOCK_FILE", lock_file),
            patch.object(agent_mod, "STATE_FILE", state_file),
            patch.object(agent_mod, "DEPOT_MASTER_FILE", dm_file),
            patch.object(agent_mod, "SERVICE_MASTER_FILE", sm_file),
            patch.object(agent_mod, "INBOUND_FOLDER", inbound_dir),
            patch.object(agent_mod, "GOLD_MASTER_PARQ", gold_d),
            patch.object(agent_mod, "GOLD_SERVICE_PARQ", gold_s),
            patch.object(agent_mod, "PREDICTIONS_FILE", pred_file),
            patch.object(agent_mod, "SCHEDULE_OUTPUT_ROOT", sched_root),
            patch.object(agent_mod, "get_ist_today", return_value=date(2026, 12, 2)),
            patch.object(agent_mod, "RECOVERY_START_DATE", "2026-11-29"),
            patch.object(agent_mod, "check_date_artifacts_complete", side_effect=fake_checker),
            patch.object(agent_mod, "run_daily_pipeline", side_effect=fake_pipeline),
            patch.object(agent_mod, "verify_date_in_mysql", return_value={"ok": True, "errors": []}),
            patch.object(agent_mod, "verify_date_in_gold", side_effect=lambda d, expected_depots=None: verify_date_in_gold(d, TEST_DEPOTS, gold_d, gold_s)),
            patch.object(agent_mod, "run_demand_prediction", side_effect=fake_pred),
            patch.object(agent_mod, "run_supply_scheduling", side_effect=fake_sched),
            patch.object(agent_mod.TGSRTCAutomationAgent, "start_browser"),
            patch.object(agent_mod.TGSRTCAutomationAgent, "close_browser"),
            patch.object(agent_mod.TGSRTCAutomationAgent, "ensure_portal_session"),
            patch.object(agent_mod.TGSRTCAutomationAgent, "download_old_year_passengers", side_effect=fake_dl_psng),
            patch.object(agent_mod.TGSRTCAutomationAgent, "download_service_data", side_effect=fake_dl_svc),
            patch.object(agent_mod.TGSRTCAutomationAgent, "upload_and_transform_via_admin_ui", side_effect=RuntimeError("use backend")),
            patch.object(agent_mod.TGSRTCAutomationAgent, "verify_admin_view_raw_data"),
            patch.object(agent_mod.TGSRTCAutomationAgent, "verify_jn_dashboard"),
        ]
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            rc = agent_mod.main([])

        assert rc == agent_mod.EXIT_SUCCESS
        out = capsys.readouterr().out
        assert "Pending Upload Dates: 2" in out
        assert "Successfully Completed: 2" in out
        assert "Remaining Pending Dates: 0" in out
        assert "Latest Upload Date: 2026-12-01" in out
        assert "Latest Prediction Date: 2026-12-02" in out
        assert "Latest Schedule Date: 2026-12-02" in out
        assert "Overall Status: SUCCESS" in out

        # Verify historical preservation across both catch-up dates
        final_preds = pd.read_parquet(pred_file)
        pred_dates = sorted(pd.to_datetime(final_preds["prediction_date"]).dt.strftime("%Y-%m-%d").unique().tolist())
        assert pred_dates == ["2026-12-01", "2026-12-02"]

    def test_26b_demand_prediction_as_of_date_prevents_future_leakage(self, tmp_path):
        import dynamic_scheduling_master.src.dynamic_scheduling.demand_prediction as dp_mod

        rng = np.random.default_rng(7)
        dates = pd.date_range("2026-08-01", "2026-11-30", freq="D")
        rows = []
        for depot in sorted(TEST_DEPOTS):
            for d in dates:
                # Deliberately put huge anomalous spike on 2026-11-28..30 (future relative to 2026-11-26)
                pkm = 9e8 if d >= pd.Timestamp("2026-11-27") else float(1_200_000 + rng.integers(-50_000, 50_000))
                rows.append({
                    "depot": depot,
                    "date": d,
                    "passengers_per_day": 50000,
                    "actual_kms": 30000.0,
                    "occupancy_ratio": 0.85,
                    "passenger_kms": pkm,
                    "telugu_thithi": "Dashami",
                    "telugu_paksham": "Shukla",
                    "marriage_day": 0.0,
                    "telugu_month": "Kartika",
                    "moudyami_day": 0.0,
                    "fes_hol_code": 0,
                    "Holiday_Festival": "NONE",
                    "fes_hol_category": "NONE",
                    "is_fes_hol": 0,
                })
        gold_p = tmp_path / "ops_daily_gold.parquet"
        pd.DataFrame(rows).to_parquet(gold_p, index=False)
        weather_p = tmp_path / "weather.parquet"
        w_rows = [{"depot": d, "date": dt, "max_temp": 32.0, "min_temp": 22.0, "daily_rainfall": 0.0} for d in TEST_DEPOTS for dt in dates]
        pd.DataFrame(w_rows).to_parquet(weather_p, index=False)
        dm_p = tmp_path / "depot_master.csv"
        pd.DataFrame([{"depot": d, "avg_seats_per_bus": 45, "lat": 17.4, "lon": 78.5, "target_or": "80%"} for d in TEST_DEPOTS]).to_csv(dm_p, index=False)

        feat_p = tmp_path / "features.parquet"
        model_p = tmp_path / "model.joblib"
        fjson_p = tmp_path / "features.json"
        eval_dir = tmp_path / "eval"
        eval_dir.mkdir()
        pred_p = tmp_path / "daily_predictions.parquet"

        cfg = json.loads(json.dumps(dp_mod.DEFAULT_CONFIG))
        cfg["split"]["test_days"] = 20
        cfg["xgb"]["n_estimators"] = 30

        with patch.object(dp_mod, "GOLD_PARQUET", gold_p), \
             patch.object(dp_mod, "WEATHER_CACHE", weather_p), \
             patch.object(dp_mod, "DEPOT_MASTER_CSV", dm_p), \
             patch.object(dp_mod, "FEATURES_PARQUET", feat_p), \
             patch.object(dp_mod, "MODEL_FILE_PATH", model_p), \
             patch.object(dp_mod, "FEATURES_JSON_PATH", fjson_p), \
             patch.object(dp_mod, "EVALUATIONS_DIR", eval_dir), \
             patch.object(dp_mod, "PREDICTIONS_FILE", pred_p), \
             patch.object(dp_mod, "load_model_config", return_value=cfg), \
             patch.object(dp_mod, "fetch_weather_forecast", return_value=None):
            res = dp_mod.run_demand_prediction(as_of_date=date(2026, 11, 26), replace_existing=True)

        assert res["prediction_date"] == "2026-11-27"
        assert set(res["depot_predictions"].keys()) == TEST_DEPOTS
        # Predictions must be around ~1.2M, NOT contaminated by the 9e8 future rows on Nov 27-30
        for val in res["depot_predictions"].values():
            assert 500_000 < val < 5_000_000
