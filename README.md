# AutoFlow AI – Intelligent Task Automation Platform

## Overview

**AutoFlow AI** is an intermediate-level intelligent task automation platform designed to streamline repetitive document, data, and workflow operations through a modular web interface and REST API. Built with a clean separation between backend services, data models, automation modules, and a lightweight frontend, it provides a solid foundation for extensible file processing and task orchestration.

> **Project Status:** Initial project scaffolding and configuration only. Application logic has not been implemented yet.

## Features (Planned)

- **Document Processing:** Extract text, metadata, and structured content from PDF files using PyMuPDF.
- **Spreadsheet & Data Automation:** Parse, transform, clean, and export tabular data across CSV and Excel formats using pandas and openpyxl.
- **Modular Workflow Engine:** Run repeatable, configurable automation tasks with structured inputs and outputs.
- **RESTful API:** Fast, validated endpoints powered by FastAPI and Pydantic with automatic OpenAPI documentation.
- **Persistent Storage:** Track tasks, job metadata, and execution history in SQLite via SQLAlchemy.
- **File Management:** Handle file uploads and downloadable generated outputs cleanly via dedicated `uploads/` and `outputs/` directories.
- **Lightweight Web UI:** Responsive browser interface built with vanilla HTML, CSS, and JavaScript.
- **Automated Testing:** Unit and API endpoint tests using pytest and httpx.

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Backend** | Python, FastAPI, Uvicorn, Pydantic |
| **Database** | SQLite, SQLAlchemy |
| **Document & Data Processing** | PyMuPDF, pandas, openpyxl |
| **Frontend** | HTML, CSS, JavaScript |
| **Configuration & Utilities** | python-dotenv, python-multipart |
| **Testing** | pytest, httpx |

## Project Structure

```text
AutoFlow-AI/
├── backend/
│   ├── routes/        # API route handlers and endpoint definitions
│   ├── modules/       # Reusable automation and processing modules
│   ├── models/        # SQLAlchemy database models and schemas
│   └── tests/         # Unit and integration tests
├── frontend/
│   ├── css/           # Stylesheets
│   └── js/            # Client-side JavaScript
├── uploads/           # Temporary storage for uploaded files (git-ignored)
├── outputs/           # Generated output artifacts (git-ignored)
├── .env.example       # Safe placeholder environment configuration
├── .gitignore         # Git ignore rules
├── requirements.txt   # Python dependencies
└── README.md          # Project documentation
```

## Planned Modules

- **PDF Processor (`backend/modules/`):** Text extraction, page splitting/merging, and document summarization hooks.
- **Data Transformer (`backend/modules/`):** Spreadsheet ingestion, cleaning, filtering, aggregation, and Excel/CSV report export.
- **Task Manager (`backend/models/` & `backend/routes/`):** Job creation, status tracking, execution logs, and history persistence in SQLite.
- **File Service (`backend/modules/` & `backend/routes/`):** Upload validation, safe file storage in `uploads/`, and output retrieval from `outputs/`.
- **AI Integration Layer (`backend/modules/`):** Optional pluggable connector for AI-assisted classification, extraction, or summarization (configured via `.env`).
- **Frontend Dashboard (`frontend/`):** Task submission forms, job status views, and output download controls.
- **Test Suite (`backend/tests/`):** Automated validation of API endpoints, models, and processing modules.

## Local Setup (For Future Development)

1. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows (PowerShell)
   .venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   Copy `.env.example` to `.env` and update placeholder values locally as needed. Never commit real API keys or `.env` to version control.

4. **Next steps:**
   Implement the FastAPI entry point, SQLAlchemy models, automation modules, API routes, frontend assets, and pytest tests in their respective directories.
