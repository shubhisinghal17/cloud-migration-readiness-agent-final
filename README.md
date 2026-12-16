# Cloud Migration Readiness Review Agent

An autonomous Sense-Think-Act agent that audits enterprise web applications across five deterministic gates (runtime/framework, dependencies, database compatibility, security posture, and cloud cost estimation) prior to cloud migration.

## Project Structure
- `data/inventory.json`: Portfolio inventory of 20 web applications (`APP-01` through `APP-20`) covering compliant stacks, single/multi-dimension blockers, empty manifests, partial missing metadata, and mixed blocker/missing-field precedence cases.
- `tools/inspection_tools.py`: Read-only inspection sensors, deterministic cloud cost estimator (`estimate_cloud_cost`), and ground-truth verifier (`compute_expected_ground_truth`).
- `tools/validator.py`: JSON schema and action allowlist guardrail.
- `agent/prompt.py`: Behavioral system prompt and classification rules.
- `agent/agent_loop.py`: Bounded Sense-Think-Act control loop with ground-truth stopping gates and step-streaming callbacks.
- `agent/mock_agent.py`: Deterministic walkthrough generator for offline evaluation and UI demos.
- `api.py`: FastAPI backend serving REST/SSE audit endpoints and the built React frontend.
- `frontend/`: React + Vite interactive web dashboard, trace inspector, cost breakdown viewer, and custom workload sandbox.
- `run_all_apps.py`: Audits all 20 applications and saves `full_migration_report.json`.
- `tests/test_extensions.py`: Automated verification suite covering scenarios, cost calculations, guardrails, and FastAPI endpoints.

## How to Run

1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Build the React frontend (one-time, or after UI edits):
   ```bash
   cd frontend
   npm install
   npm run build
   cd ..
   ```

3. Launch the FastAPI + React web app:
   ```bash
   uvicorn api:app --reload
   ```
   Open http://localhost:8000 (API docs at http://localhost:8000/docs).

4. Run CLI evaluations or tests:
   ```bash
   python run_all_apps.py
   python -m unittest discover -s tests -v
   ```
   Pass `--live` to `run_all_apps.py` (or toggle **Live qwen3:8b** in the UI) when local Ollama is running with `qwen3:8b`.
