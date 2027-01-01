# Graph Report - retail-forecasting-system  (2027-01-01)

## Corpus Check
- 47 files · ~53,630 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 12 file(s) not represented in the graph (top: .csv 9, (none) 3)

## Summary
- 531 nodes · 1158 edges · 30 communities (17 shown, 13 thin omitted)
- Extraction: 93% EXTRACTED · 7% INFERRED · 0% AMBIGUOUS · INFERRED: 81 edges (avg confidence: 0.91)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `d0a7c037`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- test_forecasting.py
- Repository
- charts.py
- pandas
- test_upload.py
- test_inventory.py
- Retail Sales Forecasting & Inventory Optimization System Using Machine Learning
- 1. Database Schema Specifications
- 3. Step-by-Step Walkthrough
- index.py
- Retail Sales Forecasting & Inventory Optimization System
- validation.py
- VercelPathRewriteMiddleware
- test_api.py
- test_integration.py
- 2. Comprehensive Test Execution Matrix
- process_upload
- column_mapper.py
- vercel.json
- generate_samples.py
- Retail Sales Forecasting & Inventory Optimization System

## God Nodes (most connected - your core abstractions)
1. `Repository` - 36 edges
2. `2. Comprehensive Test Execution Matrix` - 33 edges
3. `get_repo()` - 25 edges
4. `get_db_context()` - 25 edges
5. `generate_mode_b_recommendations()` - 21 edges
6. `seed_kirana_demo()` - 20 edges
7. `DemandModelTrainer` - 17 edges
8. `read_uploaded_file()` - 17 edges
9. `DataCleaner` - 17 edges
10. `_sanitize_for_json()` - 16 edges

## Surprising Connections (you probably didn't know these)
- `2. Comprehensive Test Execution Matrix` --references--> `FileReadError`  [INFERRED]
  docs/test_plan.md → src/ingestion/file_reader.py
- `2. Comprehensive Test Execution Matrix` --references--> `test_aggregate_daily_sales_basic()`  [INFERRED]
  docs/test_plan.md → tests/test_aggregation.py
- `2. Comprehensive Test Execution Matrix` --references--> `test_net_demand_non_negativity_with_excess_returns()`  [INFERRED]
  docs/test_plan.md → tests/test_aggregation.py
- `2. Comprehensive Test Execution Matrix` --references--> `test_gap_filling_creates_zero_sales()`  [INFERRED]
  docs/test_plan.md → tests/test_aggregation.py
- `2. Comprehensive Test Execution Matrix` --references--> `test_clean_missing_and_unparseable_dates()`  [INFERRED]
  docs/test_plan.md → tests/test_cleaning.py

## Import Cycles
- None detected.

## Communities (30 total, 13 thin omitted)

### Community 0 - "test_forecasting.py"
Cohesion: 0.05
Nodes (22): CrostonIntermittentForecaster, ExponentialSmoothingForecaster, MovingAverageForecaster, NaiveForecaster, SeasonalNaiveForecaster, calculate_bias(), calculate_mae(), calculate_rmse() (+14 more)

### Community 1 - "Repository"
Cohesion: 0.06
Nodes (19): seed_kirana_demo(), _ensure_schema_migrations(), get_db_context(), get_engine(), get_session(), get_session_factory(), init_db(), ForecastResult (+11 more)

### Community 2 - "charts.py"
Cohesion: 0.22
Nodes (6): plot_category_distribution(), plot_forecast_vs_history(), plot_inventory_risk_pie(), plot_revenue_trend(), plot_top_products_bar(), plot_weekday_vs_weekend()

### Community 3 - "pandas"
Cohesion: 0.21
Nodes (9): DataCleaner, test_clean_duplicate_transactions(), test_clean_inventory_sanitizes_blank_category_and_clamps_values(), test_clean_missing_and_unparseable_dates(), test_clean_negative_quantities_as_returns(), test_clean_sales_blank_product_name_falls_back_to_id(), test_clean_sales_rejects_infinite_values(), test_distinct_transaction_ids_not_dropped_as_duplicates() (+1 more)

### Community 4 - "test_upload.py"
Cohesion: 0.18
Nodes (9): validate_mapping(), FileReadError, read_uploaded_file(), test_read_empty_csv(), test_read_valid_csv(), test_read_valid_xlsx(), test_unsupported_file_extension(), test_validate_mapping_missing_required() (+1 more)

### Community 5 - "test_inventory.py"
Cohesion: 0.11
Nodes (19): generate_mode_a_recommendations(), generate_mode_b_recommendations(), _safe_float(), apply_order_constraints(), calculate_inventory_position(), calculate_order_up_to_target(), calculate_preliminary_order_quantity(), calculate_reorder_point() (+11 more)

### Community 6 - "Retail Sales Forecasting & Inventory Optimization System Using Machine Learning"
Cohesion: 0.07
Nodes (28): 10.1 Vercel Serverless (Recommended), 10.2 Docker Containerization, 10. Deployment Guidelines, 11. Limitations & Future Work, 12. Academic Metadata, 1. Project Abstract, 2.1 The Problem, 2.2 Objectives (+20 more)

### Community 7 - "1. Database Schema Specifications"
Cohesion: 0.14
Nodes (13): 1. Database Schema Specifications, 2. Standard Column Mapping Synonyms Catalog, 3. Inventory Alert Status Definitions, Data Dictionary & Schema Specification, Retail Sales Forecasting & Inventory Optimization System, Table 1: `shops`, Table 2: `products`, Table 3: `uploads` (+5 more)

### Community 8 - "3. Step-by-Step Walkthrough"
Cohesion: 0.15
Nodes (12): 1. Introduction, 2. Navigating the Application, 3. Step-by-Step Walkthrough, Retail Sales Forecasting & Inventory Optimization System, Step 1: Loading Initial Data, Step 2: Uploading Your Own Spreadsheet, Step 3: Understanding Customer Returns & Data Health, Step 4: Generating Demand Forecasts (+4 more)

### Community 9 - "index.py"
Cohesion: 0.06
Nodes (43): add_product(), batch_update_products(), clear_all_data(), _compute_po_summary(), download_csv_report(), download_excel_report(), ForecastRequest, get_analytics_data() (+35 more)

### Community 10 - "Retail Sales Forecasting & Inventory Optimization System"
Cohesion: 0.22
Nodes (8): 1. Architectural Overview, 2. Dual Inventory Workflow Architecture, 3. Database Entity Relationship (ER) Model, 4. Machine Learning & Forecasting Pipeline Details, 5. Inventory Optimization & Periodic Review Formulation, 6. Security & Safe Data Handling, Retail Sales Forecasting & Inventory Optimization System, System Architecture & Technical Design

### Community 22 - "test_api.py"
Cohesion: 0.06
Nodes (4): client(), test_inventory_upload_blank_category_defaults_to_general(), test_sales_upload_all_invalid_rows_returns_400(), test_workflow_b_mixed_missing_inventory_no_nan_500()

### Community 23 - "test_integration.py"
Cohesion: 0.13
Nodes (6): format_excel_sheet(), generate_retail_master_excel(), _strip_excel_tz(), compute_file_hash(), get_excel_sheet_names(), test_full_pipeline_integration()

### Community 24 - "2. Comprehensive Test Execution Matrix"
Cohesion: 0.27
Nodes (5): 2. Comprehensive Test Execution Matrix, test_forecast_and_recommendations_persistence(), test_inventory_snapshot_latest_query(), test_sales_daily_operations(), test_shop_and_products_operations()

### Community 25 - "process_upload"
Cohesion: 0.23
Nodes (5): process_upload(), aggregate_daily_sales(), test_aggregate_daily_sales_basic(), test_gap_filling_creates_zero_sales(), test_net_demand_non_negativity_with_excess_returns()

### Community 26 - "column_mapper.py"
Cohesion: 0.28
Nodes (4): auto_detect_columns(), normalize_col_name(), test_column_auto_detection(), test_column_auto_detection_ignores_short_ambiguous_headers()

### Community 29 - "Retail Sales Forecasting & Inventory Optimization System"
Cohesion: 0.40
Nodes (4): 1. Test Strategy & Objectives, 3. Execution Verification Record, Retail Sales Forecasting & Inventory Optimization System, Software Test Plan & Verification Matrix

## Knowledge Gaps
- **13 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Repository` connect `Repository` to `index.py`?**
  _High betweenness centrality (0.073) - this node is a cross-community bridge._
- **Are the 10 inferred relationships involving `Repository` (e.g. with `seed_kirana_demo()` and `ForecastResult`) actually correct?**
  _`Repository` has 10 INFERRED edges - model-reasoned connections that need verification._
- **Should `test_forecasting.py` be split into smaller, more focused modules?**
  _Cohesion score 0.050200803212851405 - nodes in this community are weakly interconnected._
- **Why does `seed_kirana_demo()` connect `Repository` to `test_forecasting.py`, `pandas`, `test_inventory.py`, `index.py`, `generate_samples.py`?**
  _High betweenness centrality (0.051) - this node is a cross-community bridge._
- **Are the 32 inferred relationships involving `2. Comprehensive Test Execution Matrix` (e.g. with `FileReadError` and `test_aggregate_daily_sales_basic()`) actually correct?**
  _`2. Comprehensive Test Execution Matrix` has 32 INFERRED edges - model-reasoned connections that need verification._
- **Should `Repository` be split into smaller, more focused modules?**
  _Cohesion score 0.05960705960705961 - nodes in this community are weakly interconnected._
- **Why does `2. Comprehensive Test Execution Matrix` connect `2. Comprehensive Test Execution Matrix` to `test_forecasting.py`, `pandas`, `test_upload.py`, `test_inventory.py`, `test_integration.py`, `process_upload`, `column_mapper.py`, `Retail Sales Forecasting & Inventory Optimization System`?**
  _High betweenness centrality (0.031) - this node is a cross-community bridge._