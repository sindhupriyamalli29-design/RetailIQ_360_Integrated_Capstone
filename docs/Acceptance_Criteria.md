
# RetailIQ 360 — Acceptance Criteria

## 1. Data Engineering (DE11)
- Ingest at least two independent data sources.
- Validate source schemas and required fields.
- Implement dbt dimensional models.
- Demonstrate incremental/idempotent processing.
- Implement orchestration with retry handling.
- Execute unit, data, and end-to-end tests.
- Document data lineage and PII handling.

## 2. Microsoft Fabric (FB11)
- Implement Bronze, Silver, and Gold layers.
- Automate ingestion and transformation pipelines.
- Run PySpark/SQL data quality checks.
- Build a star-schema semantic model.
- Validate Power BI DAX measures against Gold data.
- Implement and test row-level security.
- Document lineage, endorsement, and licensing.
- Record performance baselines and tuning results.

## 3. AI/ML (AI11)
- Implement a RAG assistant with source citations.
- Use structured outputs and input validation.
- Prepare a fixed evaluation dataset.
- Target retrieval Hit@3 >= 90%.
- Target answer correctness >= 85%.
- Target citation correctness >= 90%.
- Test prompt injection and unsafe requests.
- Implement tracing, latency, and cost monitoring.
- Deploy the application using Docker.
- Implement retries, timeouts, and fallback handling.

## 4. Common Foundation
- Follow specification-first development.
- Maintain Git version history.
- Record AI-assisted development activities.
- Verify AI-generated code and outputs manually.
- Document risks and responsible AI controls.

## 5. Final Integration
- Demonstrate data ingestion through analytics.
- Show consistent metrics across SQL and Power BI.
- Connect the AI assistant to approved project data
  or documents.
- Demonstrate the integrated workflow.
- Provide README, runbooks, tests, and evidence.

## 6. Completion Rule
A requirement is complete only after its
implementation and verification evidence exist.

AI evaluation percentages are project targets,
not claimed training-sheet thresholds.
