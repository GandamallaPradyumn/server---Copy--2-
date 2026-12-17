# TGSRTC AI Operations & Dynamic Scheduling Platform

An enterprise-grade AI, Analytics, and Dynamic Scheduling platform built for the **Telangana State Road Transport Corporation (TGSRTC)**. This system unifies multi-tier operational dashboards, real-time KPI ratio monitoring, automated machine learning forecasts, an AI-powered RAG assistant, an automated **T+1** dynamic bus scheduling engine, and end-to-end Playwright portal automation.

---

## 📌 Table of Contents
- [System Architecture](#-system-architecture)
- [Key Features](#-key-features)
  - [1. Role-Based Portals](#1-role-based-portals)
  - [2. Operational Analytics & The 8 Core Ratios](#2-operational-analytics--the-8-core-ratios)
  - [3. AI Dynamic Scheduling Engine](#3-ai-dynamic-scheduling-engine)
  - [4. RAG-Powered Conversational AI](#4-rag-powered-conversational-ai)
  - [5. Machine Learning & Forecasting Models](#5-machine-learning--forecasting-models)
  - [6. Security & Defense-in-Depth](#6-security--defense-in-depth)
  - [7. End-to-End Automation & Regional Reporting](#7-end-to-end-automation--regional-reporting)
- [Project Structure](#-project-structure)
- [Tech Stack](#-tech-stack)
- [Installation & Setup](#-installation--setup)
- [Configuration](#-configuration)
- [Running the Services](#-running-the-services)
- [End-to-End Dynamic Scheduling Automation](#-end-to-end-dynamic-scheduling-automation-tgsrtc_automation_agentpy)
- [Security Best Practices](#-security-best-practices)

---

## 🏛 System Architecture

```mermaid
flowchart TD
    subgraph Data Layer
        A0[TGSRTC Info Portal & Playwright Agent] --> A1[Daily Ops CSV / Service Excel]
        A1 --> T1[Shared Transformer & Validation]
        T1 --> B1[ETL Pipeline & Ingestion]
        B1 --> DB[(MySQL Database)]
        B1 --> Parquet[(Gold Parquet Lake)]
    end

    subgraph Intelligence & Analytics Layer
        Parquet --> C1[XGBoost T+1 Demand Forecaster]
        Parquet --> C2[Linear / Gradient Boost KMS & HRS Models]
        DB --> C3[8 Core Productivity Ratios Engine]
        DB --> C4[Action Plan Tracker]
        DB --> C5[Vector Ingestion / FAISS]
        C5 --> C6[Groq Llama-3.3-70B RAG]
    end

    subgraph Application & User Layer
        C1 --> D1[Dynamic Scheduling Policy Engine]
        D1 --> E1[Optimized Schedules & Regional Excel Reports]
        C3 & C4 & C2 --> E2[Streamlit Role-Based Dashboard]
        C6 --> E3[FastAPI Operational Insights AI]
        E2 --> F[Corporation / RM / DM / Admin Users]
    end
```

---

## 🚀 Key Features

### 1. Role-Based Portals
Multi-tenant architecture serving distinct organizational tiers with tailored access control:
- **Corporation Level (`Input_Data_tgsrtc.py`, `Action_plan_tgsrtc.py`, `Ratios_tgsrtc.py`)**: State-wide aggregation, macro KPIs, inter-regional comparisons.
- **Regional Manager (RM) (`Input_Data_RM.py`, `depot_dashboard_rm.py`, `driver_dashboard_RM.py`)**: Cross-depot regional supervision, performance anomalies, and resource allocation.
- **Depot Manager (DM) (`Input_Data_DM.py`, `depot_dashboard_dm.py`, `driver_dashboard_DM.py`)**: Daily vehicle and crew log entries, variance reports, and daily action planning.
- **Administrator (`admin.py`, `app_ui_admin.py`)**: User provisioning, role assignment, depot association, and access logs.

### 2. Operational Analytics & The 8 Core Ratios
Tracks operational health across key labor and fleet efficiency indices against Rural/Urban benchmarks:
- **Driver Schedule Ratio**: Target 2.18 (Rural) / 2.43 (Urban).
- **Weekly Off / National Off (%)**: Benchmark 14.0%.
- **Special Off (%)**: Night out / Inter-city allowance.
- **Spot Absenteeism & Long Leave (%)**: Real-time crew availability metrics.
- **Double Duty (%)** & **Off Cancellation (%)**: Driver workload balancing.
- **Fleet Utilization & Service Cut Analytics**: Analysis of predicted vs. actual cut services across depots and regions (`all_regions_cut_services_analysis.py`, `krmr_cut_services_analysis.py`, `cut.py`).

### 3. AI Dynamic Scheduling Engine
Located in `dynamic_scheduling_master/`:
- **Shared Transformation (`src/dynamic_scheduling/transformer.py`, `buttons.py`)**: Parses daily portal HTML/Excel/CSV reports, maps depot aliases against `depot_master.csv` and `service_master.csv`, and generates deterministic inbound CSVs.
- **Stage 1 (Data Ingestion - `data_pipeline.py`)**: Ingests raw depot and service CSVs, validates bounds, joins with holiday and Telugu festival calendars, and updates the GOLD Parquet layer.
- **Stage 2 (Demand Prediction - `demand_prediction.py`)**: Trains and executes an **XGBoost** model incorporating weather, calendar cycles, and historical lag features to forecast demand at **T+1** days (`forecast.horizon: 1`).
- **Stage 3 (Supply Scheduling - `supply_scheduling.py`)**: Executes policy-driven adjustments:
  - *Delta-KMs Engine*: Adjusts trip frequencies to optimize fuel and vehicle wear.
  - *EPK/OR Engine*: Uses Earnings Per Kilometer and Occupancy Ratio thresholds to cut unprofitable runs and add high-yield services.

### 4. RAG-Powered Conversational AI
- **FastAPI Engine (`app.py`)**: High-throughput REST API for querying operational intelligence.
- **Vector Search (`retriever.py`, `build_faiss_index.py`)**: Built on FAISS and Sentence-Transformers to retrieve depot data and operational guidelines.
- **LLM Reasoning**: Leverages **Groq** (`llama-3.3-70b-versatile`, `qwen/qwen3-32b`, `llama-3.1-8b-instant`) with domain-specific system prompts.

### 5. Machine Learning & Forecasting Models
- **KMs and Hours Forecaster (`kms_hrs.py`, `train_kms_hrs.py`)**: Predicts expected service kilometers and steering hours.
- **Operational Data Regression (`models_kms_hrs/`, `forecast.py`)**: Machine learning models predicting vehicle operational demands.

### 6. Security & Defense-in-Depth
- **Authentication & Auditing (`auth.py`)**: Salting and password hashing via **Bcrypt**, PBKDF2 fallback, and account lockout after repeated failed attempts.
- **Anti-Bot & Automation (`captcha_utils.py`)**: Visual CAPTCHA generation with EasyOCR / OpenCV validation.
- **HTTP Hardening (`security_headers.py`, `nginx_security.conf`)**: Enforces strict CSP, X-Frame-Options, HSTS, and rate-limiting rules.

### 7. End-to-End Automation & Regional Reporting
- **Playwright Automation Agent (`tgsrtc_automation_agent.py`, `run_tgsrtc_automation.bat`)**: Automates JN depot schedule-date lookup, TGSRTC Info Portal login, report downloads, date validation, AI Dashboard upload/transformation, inbound file routing, daily pipeline execution, and final JN verification with masked password logging (`PasswordMaskingFilter`).
- **All-Regions Prediction Reports (`all_regions_prediction.py`)**: Generates formatted multi-sheet Excel workbooks (`all_regions_prediction.xlsx`) comparing predicted vs. actual passenger-KMs and errors across all TGSRTC regions and depots.
- **Automated Test Suite (`tests/test_tgsrtc_automation.py`)**: Pytest suite covering transformation, data pipeline validation, demand prediction, catch-up, failure, and recovery scenarios in isolated temp directories.

---

## 📂 Project Structure

```
server/
├── app.py                             # FastAPI service for Groq LLM & RAG queries
├── login.py                           # Main Streamlit web dashboard entry point
├── auth.py                            # Authentication, session manager & password security
├── db_config.py                       # SQLAlchemy engine & MySQL connection pooling
├── config.json                        # Database, application & path configuration
├── .env.example                       # Environment template for automation & portal secrets
├── requirements.txt                   # Complete Python dependencies
│
├── tgsrtc_automation_agent.py         # End-to-end Playwright automation runner
├── run_tgsrtc_automation.bat          # Windows batch wrapper for scheduled automation
├── all_regions_prediction.py          # Region & depot prediction vs actual Excel generator
├── all_regions_cut_services_analysis.py # Region-wide cut services analysis workbook generator
├── krmr_cut_services_analysis.py      # Karimnagar region cut services analysis
├── cut.py                             # Depot cut services analysis & report helpers
│
├── dynamic_scheduling_master/         # AI-driven T+1 Dynamic Bus Scheduling System
│   ├── app.py                         # Dynamic Scheduling Streamlit UI
│   ├── buttons.py                     # Admin upload, transformation & pipeline UI controls
│   ├── src/dynamic_scheduling/        # Core pipeline: Transform -> Ingest -> Predict -> Schedule
│   │   ├── transformer.py             # Shared deterministic HTML/Excel/CSV report transformer
│   │   ├── data_pipeline.py           # Inbound validation & Gold Parquet builder
│   │   ├── demand_prediction.py       # XGBoost T+1 demand forecasting engine
│   │   ├── supply_scheduling.py       # EPK/OR dynamic supply scheduling engine
│   │   ├── ops_dashboard.py           # Scheduling & accuracy visualization helpers
│   │   └── prediction_vs_actual.py    # Prediction vs actual dashboard component
│   ├── data/                          # Master data, calendars, inbound, processed & feature parquets
│   └── model/xgb_v1/                  # Trained XGBoost model, features.json & config.yaml
│
├── Action_plan_*.py                   # DM, RM, and Corporation action plan modules
├── Input_Data_*.py                    # Multi-tier daily operational data forms
├── Ratios_*.py / eight_ratios_*.py    # 8 Core Operational Ratios computation
├── depot_dashboard_*.py               # Depot performance dashboards
├── driver_dashboard_*.py              # Driver crew utilization dashboards
│
├── Etl_main.py                        # Daily operational ETL processing
├── build_faiss_index.py               # Vector database creation script
├── create_rag_documents.py            # Preprocesses operational data for RAG
├── retriever.py                       # FAISS vector similarity retriever
├── captcha_utils.py                   # CAPTCHA generation and validation
├── security_headers.py                # HTTP security middleware headers
├── nginx_security.conf                # Nginx reverse proxy hardening configuration
│
├── tests/                             # Automated test suite (test_tgsrtc_automation.py)
├── downloads/                         # Portal downloaded CSV/Excel staging directory
├── logs/                              # Automation execution logs
└── screenshots/                       # Failure diagnostics screenshots from Playwright runs
```

---

## 🛠 Tech Stack

| Domain | Technologies |
|---|---|
| **Web Dashboard** | Streamlit, Streamlit-AgGrid, Altair, Plotly |
| **API Backend** | FastAPI, Uvicorn, Pydantic |
| **Database & ORM** | MySQL, SQLAlchemy, PyMySQL, mysql-connector-python |
| **Machine Learning** | XGBoost, Scikit-Learn, Joblib, Pandas, NumPy, PyArrow |
| **AI / RAG / LLM** | Groq API (Llama 3.3 70B), FAISS, Sentence Transformers |
| **Automation & Testing** | Playwright, BeautifulSoup4, RapidFuzz, Pytest, python-dotenv |
| **Reporting & Security** | OpenPyXL, XlsxWriter, PyYAML, Bcrypt, OpenCV, EasyOCR |

---

## ⚡ Installation & Setup

### 1. Prerequisites
- **Python 3.10+** (Python 3.11+ recommended)
- **MySQL Server 8.0+**
- **Git**

### 2. Clone the Repository
```bash
git clone https://github.com/GandamallaPradyumn/server---Copy--2-.git
cd server---Copy--2-
```

### 3. Create a Virtual Environment
```powershell
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux/macOS:
source .venv/bin/activate
```

### 4. Install Dependencies
```bash
pip install -r requirements.txt
# For Playwright browser automation:
playwright install chromium
```

---

## ⚙️ Configuration

Create or verify `config.json` in the root directory:

```json
{
  "db": {
    "host": "localhost",
    "user": "root",
    "password": "YOUR_MYSQL_PASSWORD",
    "database": "tgsrtc_new"
  },
  "logo_path": "LOGO.png"
}
```

### Environment Variables
Copy `.env.example` to `.env` and populate your environment-specific URLs, credentials, and directories for `tgsrtc_automation_agent.py`.

For the RAG and LLM API service, export your Groq API key:

```powershell
# Windows PowerShell
$env:GROQ_API_KEY="your-groq-api-key"

# Linux / Bash
export GROQ_API_KEY="your-groq-api-key"
```

---

## 🚀 Running the Services

### 1. Launch the Main Streamlit Dashboard
```bash
streamlit run login.py
```
Access the dashboard at `http://localhost:8501`.

### 2. Launch the AI RAG & Insights API
```bash
uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```
Interactive Swagger API docs will be available at `http://localhost:8000/docs`.

### 3. Rebuild FAISS Vector Index (Optional)
When new depot metrics or operational manuals are added:
```bash
python create_rag_documents.py
python build_faiss_index.py
```

### 4. Generate All-Regions Prediction vs Actual Report
```bash
python all_regions_prediction.py --region ALL --start-date 2026-11-01 --end-date 2026-11-09 --error-mode pct
```
Supports `--region`, `--start-date`, `--end-date`, `--output`, `--error-mode` (`pct` or `diff`), and `--predict-missing`.

### 5. Run the Automated Test Suite
```bash
pytest tests/test_tgsrtc_automation.py
```

---

## 🤖 End-to-End Dynamic Scheduling Automation (`tgsrtc_automation_agent.py`)

### Business Date Semantics (`Asia/Kolkata`)
- **Today**: current Indian calendar date (`IST`).
- **Yesterday**: `Today - 1 day` (maximum allowed operational `Upload Date`).
- **Upload Date (`T`)**: earliest pending/incomplete operational date.
- **Expected Prediction Date & Schedule Date**: `Upload Date + 1 day` (`T + 1`, configured in `dynamic_scheduling_master/model/xgb_v1/config.yaml` with `forecast.horizon: 1`).
- Future operational dates (`> Yesterday IST`) are strictly rejected.

### Execution (Windows & Linux)
All settings (`AI_DASHBOARD_URL`, `TGSRTC_INFO_URL`, credentials, `HEADLESS`, `BROWSER_TIMEOUT_MS`, `DOWNLOAD_DIR`, `INBOUND_FOLDER`, `LOG_DIR`, `SCREENSHOT_DIR`) are loaded from `.env` via `python-dotenv`:

```powershell
# Windows (direct or via run_tgsrtc_automation.bat)
python tgsrtc_automation_agent.py
run_tgsrtc_automation.bat
```

```bash
# Linux (headless mode)
HEADLESS=true /usr/bin/python3 /home/git/server/tgsrtc_automation_agent.py
```

### Rocky Linux 8.10 Deployment & Crontab Setup
1. Copy `.env.example` to `.env` in `/home/git/server/` and populate production credentials and paths (`INBOUND_FOLDER=/home/git/server/dynamic_scheduling_master/data/inbound_daily`, `HEADLESS=true`, etc.).
2. Install Python dependencies and Playwright Chromium system libraries:
   ```bash
   cd /home/git/server
   /usr/bin/python3 -m pip install -r requirements.txt
   /usr/bin/python3 -m playwright install chromium
   sudo /usr/bin/python3 -m playwright install-deps chromium
   ```
3. Configure crontab (every 15 minutes):
   ```cron
   */15 * * * * cd /home/git/server && HEADLESS=true /usr/bin/python3 /home/git/server/tgsrtc_automation_agent.py >> /home/git/server/logs/cron_automation.log 2>&1
   ```
   *(Review and install manually via `crontab -e` — do not modify production crontab blindly.)*

---

## 🔒 Security Best Practices
- Keep production database passwords, portal credentials, and `GROQ_API_KEY` in `.env` or environment variables—never commit `.env` to Git.
- `tgsrtc_automation_agent.py` applies `PasswordMaskingFilter` to redact configured secrets from log output.
- Large datasets (`ops_daily_service_raw.csv`, `*.zip`) and generated outputs (`dynamic_scheduling_master/output/`, `data/archive/`, `data/cache/`) are excluded via `.gitignore`.

