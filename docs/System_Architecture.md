
# RetailIQ 360 — System Architecture

## 1. Architecture Overview

RetailIQ 360 integrates Data Engineering,
Microsoft Fabric, and AI/ML into one platform.

## 2. Data Sources

1. Retail sales CSV files.
2. Inventory data stored in a SQL database.
3. Retail business documents for RAG retrieval.

All demonstration data will be synthetic.

## 3. Data Engineering Layer (DE11)

- Python-based data ingestion.
- Schema and data quality validation.
- SQL and dbt transformations.
- Dimensional modeling.
- Orchestration, retries, and logging.
- Automated testing and lineage documentation.

## 4. Microsoft Fabric Layer (FB11)

- Bronze: Raw source data in Delta tables.
- Silver: Cleaned and validated records.
- Gold: Analytics-ready fact and dimension tables.
- Semantic model with verified DAX measures.
- Power BI reports and row-level security.
- Lineage, governance, and performance monitoring.

## 5. AI/ML Layer (AI11)

- RAG document ingestion and chunking.
- Embedding generation and vector retrieval.
- Gemini-based grounded answer generation.
- Structured responses with citations.
- Retrieval and answer quality evaluation.
- Security tests and prompt-injection protection.
- FastAPI application with Docker deployment.
- Tracing, cost, latency, and reliability controls.

## 6. Integration Design

1. Data Engineering ingests and validates source data.
2. Validated data is transferred into Microsoft Fabric.
3. Fabric processes the data into Gold analytics tables.
4. Power BI reads the verified semantic model.
5. The AI assistant retrieves approved business
   documents and verified analytics information.
6. Users receive grounded answers with citations.

## 7. Common Foundation

- Specification-first development.
- AI-assisted coding with human verification.
- Responsible AI and data privacy.
- Git version control.
- Documented testing and evaluation.

## 8. Final Execution Workflow

1. Run the Data Engineering pipeline.
2. Verify data quality and dbt tests.
3. Execute the Fabric transformation pipeline.
4. Verify Gold tables and Power BI metrics.
5. Start the AI assistant.
6. Ask a retail business question.
7. Verify the answer against source evidence.

## 9. Architecture Status

Design proposed.
Implementation and integration pending verification.
