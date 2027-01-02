"""
Tests for FastAPI application endpoints (api/index.py) used in Vercel deployment.
"""

import json
import pytest
from fastapi.testclient import TestClient

@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import src.config as cfg
    import src.database.connection as db_conn
    import api.index as api_mod

    tmp_dir = tmp_path_factory.mktemp("api_db")
    test_db_url = f"sqlite:///{(tmp_dir / 'test_api.db').as_posix()}"

    orig_cfg_url = cfg.DATABASE_URL
    orig_conn_url = db_conn.DATABASE_URL
    orig_engine = db_conn._engine
    orig_factory = db_conn._SessionFactory

    cfg.DATABASE_URL = test_db_url
    db_conn.DATABASE_URL = test_db_url
    db_conn._engine = None
    db_conn._SessionFactory = None

    try:
        with TestClient(api_mod.app) as test_client:
            yield test_client
    finally:
        if db_conn._engine is not None:
            db_conn._engine.dispose()
        cfg.DATABASE_URL = orig_cfg_url
        db_conn.DATABASE_URL = orig_conn_url
        db_conn._engine = orig_engine
        db_conn._SessionFactory = orig_factory

def test_root_serves_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "Retail Sales Forecasting" in response.text

def test_vercel_rewrite_paths_serve_html(client):
    for path in ["/api/index.py", "/api/index", "/index.html", "/inventory"]:
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "Retail Sales Forecasting" in resp.text

def test_unknown_api_endpoint_returns_404(client):
    resp = client.get("/api/unknown_route_123")
    assert resp.status_code == 404
    assert "not found" in resp.text.lower()

def test_api_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["service"] == "retail-forecasting-api"
    assert "version" in data

def test_api_shop(client):
    response = client.get("/api/shop")
    assert response.status_code == 200
    data = response.json()
    assert "shop_id" in data
    assert data["shop_id"] == 1
    assert "shop_name" in data

def test_api_dashboard(client):
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    data = response.json()
    assert data["has_data"] is True
    assert "kpis" in data
    assert "daily_trend" in data
    assert "category_breakdown" in data
    assert "alerts" in data

def test_api_products(client):
    response = client.get("/api/products")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    assert "product_id" in data[0]

def test_api_inventory_recommendations_endpoint(client):
    response = client.get("/api/inventory/recommendations")
    assert response.status_code == 200
    data = response.json()
    assert "has_recommendations" in data

def test_api_csv_export(client):
    for rtype in ["sales", "products", "forecast", "purchase_order"]:
        response = client.get(f"/api/reports/csv/{rtype}")
        assert response.status_code == 200
        assert "text/csv" in response.headers.get("content-type", "")

def test_api_excel_export(client):
    response = client.get("/api/reports/excel")
    assert response.status_code == 200
    assert "openxmlformats" in response.headers.get("content-type", "")
    assert len(response.content) > 0

def test_api_products_add_and_batch(client):
    add_payload = {
        "product_id": "TEST-SKU-99",
        "product_name": "Test SKU Item",
        "category": "Snacks",
        "unit_price": 50.0,
        "lead_time_days": 5,
        "minimum_order_quantity": 10.0,
        "case_pack_size": 2.0,
        "initial_stock": 25.0
    }
    res = client.post("/api/products/add", json=add_payload)
    assert res.status_code == 200
    assert res.json()["success"] is True

    # Check that product is present
    prods = client.get("/api/products").json()
    assert any(p["product_id"] == "TEST-SKU-99" for p in prods)

    # Batch update
    batch_payload = {
        "products": [
            {
                "product_id": "TEST-SKU-99",
                "unit_price": 55.0,
                "lead_time_days": 6,
                "minimum_order_quantity": 12.0,
                "case_pack_size": 3.0
            }
        ]
    }
    b_res = client.post("/api/products/batch", json=batch_payload)
    assert b_res.status_code == 200
    assert b_res.json()["updated"] >= 1

def test_api_shop_defaults_update(client):
    payload = {
        "lead_time_days": 4,
        "review_period_days": 7,
        "service_level": 0.95,
        "safety_stock_method": "variability",
        "replenishment_buffer_pct": 0.20
    }
    response = client.post("/api/shop/defaults", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True

    # Verify updated values in get_shop
    shop_resp = client.get("/api/shop")
    assert shop_resp.json()["default_lead_time_days"] == 4


def test_api_demo_seed(client):
    response = client.post("/api/demo/seed")
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "demo dataset" in data["message"].lower()

    # Verify dashboard and alerts are populated after demo seed
    dash_resp = client.get("/api/dashboard")
    assert dash_resp.status_code == 200
    dash_data = dash_resp.json()
    assert dash_data["has_data"] is True
    assert dash_data["kpis"]["total_products"] > 0
    assert dash_data["alerts"]["has_forecast"] is True


def test_api_upload_preview_with_nan(client):
    # CSV with missing values which causes NaN in pandas
    csv_content = b"Date,Product_ID,Quantity,Revenue\n2026-10-01,P1,,500.0\n2026-10-02,P2,10,\n"
    response = client.post(
        "/api/upload/preview",
        files={"file": ("test_nan.csv", csv_content, "text/csv")}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "detected_mapping" in data
    assert "sample_rows" in data
    assert len(data["sample_rows"]) == 2
    # Ensure NaN values are serialized cleanly as None / null in JSON
    assert data["sample_rows"][0]["Quantity"] is None
    assert data["sample_rows"][1]["Revenue"] is None


def test_api_upload_process_sales(client):
    import json
    csv_content = (
        b"Date,Product_ID,Product_Name,Category,Quantity,Unit_Price,Revenue\n"
        b"2026-10-01,SKU-1,Item 1,Groceries,10,50,500\n"
        b"2026-10-02,SKU-1,Item 1,Groceries,12,50,600\n"
    )
    mapping = {
        "date": "Date",
        "product_id": "Product_ID",
        "product_name": "Product_Name",
        "category": "Category",
        "quantity": "Quantity",
        "unit_price": "Unit_Price",
        "revenue": "Revenue"
    }
    response = client.post(
        "/api/upload/process",
        files={"file": ("sales_test.csv", csv_content, "text/csv")},
        data={
            "dataset_type": "sales",
            "allow_returns": "true",
            "mapping_json": json.dumps(mapping)
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["rows_cleaned"] == 2


def test_api_upload_process_inventory(client):
    import json
    csv_content = (
        b"Product_ID,Product_Name,Stock,On_Order,Lead_Time\n"
        b"SKU-1,Item 1,50,10,5\n"
    )
    mapping = {
        "product_id": "Product_ID",
        "product_name": "Product_Name",
        "stock": "Stock",
        "on_order": "On_Order",
        "lead_time": "Lead_Time"
    }
    response = client.post(
        "/api/upload/process",
        files={"file": ("inventory_test.csv", csv_content, "text/csv")},
        data={
            "dataset_type": "inventory",
            "allow_returns": "true",
            "mapping_json": json.dumps(mapping)
        }
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["products_count"] == 1


def test_vercel_rewrite_middleware(client):
    # 1. Test via query parameter __vercel_path__ (configured in vercel.json)
    res_qp_get = client.get("/api/index.py?__vercel_path__=/api/health")
    assert res_qp_get.status_code == 200
    assert res_qp_get.json()["status"] == "healthy"

    res_qp_post = client.post("/api/index.py?__vercel_path__=/api/demo/seed")
    assert res_qp_post.status_code == 200
    assert res_qp_post.json()["success"] is True

    # 2. Test via x-matched-path header fallback
    res_get = client.get("/api/index.py", headers={"x-matched-path": "/api/health"})
    assert res_get.status_code == 200
    assert res_get.json()["status"] == "healthy"

    res_post = client.post("/api/index.py", headers={"x-matched-path": "/api/demo/seed"})
    assert res_post.status_code == 200
    assert res_post.json()["success"] is True


def test_clear_data_stays_empty(client):
    res_clear = client.post("/api/data/clear")
    assert res_clear.status_code == 200
    assert res_clear.json()["success"] is True

    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert dash.json()["has_data"] is False

    # Re-seed for clean subsequent tests
    assert client.post("/api/demo/seed").status_code == 200


def test_forecast_no_sales_product_returns_400(client):
    client.post("/api/products/add", json={
        "product_id": "ZERO-SALES-1",
        "product_name": "Brand New Item",
        "category": "Test",
        "unit_price": 25.0
    })
    res = client.post("/api/forecast/run", json={
        "product_id": "ZERO-SALES-1",
        "horizon_days": 15,
        "model_preference": "Best Model (Auto-select)",
        "is_batch": False,
        "persist": False
    })
    assert res.status_code == 400
    assert "no historical sales" in res.json()["detail"].lower()


def test_single_preview_forecast_does_not_clobber_batch(client):
    client.post("/api/demo/seed")
    before_recs = client.get("/api/inventory/recommendations").json()
    assert len(before_recs["recommendations"]) == 12

    prev = client.post("/api/forecast/run", json={
        "product_id": "PROD-001",
        "horizon_days": 15,
        "is_batch": False,
        "persist": False
    })
    assert prev.status_code == 200
    assert prev.json()["run_id"] is None
    assert prev.json()["persisted"] is False

    opt = client.post("/api/inventory/optimize", json={
        "mode": "Workflow B",
        "review_period_days": 7,
        "safety_stock_method": "variability",
        "service_level": 0.95,
        "buffer_percentage": 0.20,
        "planning_period_days": 7
    })
    assert opt.status_code == 200
    assert len(opt.json()["recommendations"]) == 12


def test_workflow_b_mixed_missing_inventory_no_nan_500(client):
    client.post("/api/demo/seed")
    csv_content = (
        b"Date,Product_ID,Product_Name,Category,Quantity,Unit_Price,Revenue\n"
        b"2026-12-01,NO-INV-99,No Inv Item,Test,5,10,50\n"
        b"2026-12-02,NO-INV-99,No Inv Item,Test,7,10,70\n"
    )
    mapping = {
        "date": "Date", "product_id": "Product_ID", "product_name": "Product_Name",
        "category": "Category", "quantity": "Quantity", "unit_price": "Unit_Price", "revenue": "Revenue"
    }
    up = client.post(
        "/api/upload/process",
        files={"file": ("noinv.csv", csv_content, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(mapping)}
    )
    assert up.status_code == 200

    b_res = client.post("/api/forecast/run", json={"horizon_days": 15, "is_batch": True})
    assert b_res.status_code == 200

    opt = client.post("/api/inventory/optimize", json={
        "mode": "Workflow B", "review_period_days": 7, "safety_stock_method": "variability",
        "service_level": 0.95, "buffer_percentage": 0.20, "planning_period_days": 7
    })
    assert opt.status_code == 200
    recs = opt.json()["recommendations"]
    no_inv = [r for r in recs if r["product_id"] == "NO-INV-99"]
    assert len(no_inv) == 1
    assert no_inv[0]["current_stock"] is None
    assert no_inv[0]["risk_status"] == "Insufficient Inventory Information"

    get_recs = client.get("/api/inventory/recommendations")
    assert get_recs.status_code == 200


def test_workflow_a_optimize_and_fetch(client):
    client.post("/api/demo/seed")
    opt = client.post("/api/inventory/optimize", json={
        "mode": "Workflow A", "review_period_days": 7, "safety_stock_method": "variability",
        "service_level": 0.95, "buffer_percentage": 0.20, "planning_period_days": 15
    })
    assert opt.status_code == 200
    recs = opt.json()["recommendations"]
    assert len(recs) > 0
    assert recs[0]["current_stock"] is None

    get_recs = client.get("/api/inventory/recommendations")
    assert get_recs.status_code == 200


def test_inventory_upload_blank_category_defaults_to_general(client):
    inv_csv = b"Product_ID,Product_Name,Category,Stock\nINV-BLANK,Blank Cat Item,,15\n"
    mapping = {"product_id": "Product_ID", "product_name": "Product_Name", "category": "Category", "stock": "Stock"}
    res = client.post(
        "/api/upload/process",
        files={"file": ("inv_blank.csv", inv_csv, "text/csv")},
        data={"dataset_type": "inventory", "allow_returns": "true", "mapping_json": json.dumps(mapping)}
    )
    assert res.status_code == 200
    prods = [p for p in client.get("/api/products").json() if p["product_id"] == "INV-BLANK"]
    assert len(prods) == 1
    assert prods[0]["category"] == "General"


def test_operational_defaults_zero_buffer_persists(client):
    payload = {
        "lead_time_days": 5,
        "review_period_days": 7,
        "service_level": 0.95,
        "safety_stock_method": "buffer",
        "replenishment_buffer_pct": 0.0
    }
    res = client.post("/api/shop/defaults", json=payload)
    assert res.status_code == 200
    shop = client.get("/api/shop").json()
    assert shop["default_replenishment_buffer_pct"] == 0.0


def test_catalog_lead_time_syncs_to_inventory_snapshot(client):
    client.post("/api/demo/seed")
    b_res = client.post("/api/products/batch", json={
        "products": [{"product_id": "PROD-001", "lead_time_days": 11}]
    })
    assert b_res.status_code == 200
    snaps = client.get("/api/inventory/snapshots").json()
    p1_snap = [s for s in snaps if s["product_id"] == "PROD-001"]
    assert len(p1_snap) == 1
    assert p1_snap[0]["lead_time_days"] == 11


def test_invalid_date_filter_returns_400(client):
    assert client.get("/api/dashboard?start_date=not-a-date").status_code == 400
    assert client.get("/api/analytics?end_date=bad-date").status_code == 400


def test_forecast_models_endpoint(client):
    res = client.get("/api/forecast/models")
    assert res.status_code == 200
    models = res.json()["models"]
    ids = [m["id"] for m in models]
    assert "Best Model (Auto-select)" in ids
    assert "Croston Intermittent" in ids


def test_sales_upload_all_invalid_rows_returns_400(client):
    bad_csv = b"Date,Product_ID,Quantity,Revenue\nBAD_DATE,SKU-X,5,50\n"
    mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "revenue": "Revenue"}
    res = client.post(
        "/api/upload/process",
        files={"file": ("bad_sales.csv", bad_csv, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(mapping)}
    )
    assert res.status_code == 400
    assert "no valid sales rows" in res.json()["detail"].lower()


def test_add_product_zero_initial_stock_creates_snapshot(client):
    res = client.post("/api/products/add", json={
        "product_id": "ZERO-STK-1",
        "product_name": "Zero Stock Item",
        "category": "Test",
        "unit_price": 40.0,
        "initial_stock": 0.0
    })
    assert res.status_code == 200
    snaps = client.get("/api/inventory/snapshots").json()
    match = [s for s in snaps if s["product_id"] == "ZERO-STK-1"]
    assert len(match) == 1
    assert match[0]["on_hand_qty"] == 0.0


def test_upload_sales_respects_dayfirst_and_date_format_override(client):
    client.post("/api/data/clear")
    csv_content = (
        b"Date,Product_ID,Product_Name,Quantity,Unit_Price,Revenue\n"
        b"01/02/2026,DATE-SKU-1,Date Item,2,10,20\n"
    )
    mapping = {
        "date": "Date", "product_id": "Product_ID", "product_name": "Product_Name",
        "quantity": "Quantity", "unit_price": "Unit_Price", "revenue": "Revenue"
    }
    res_auto = client.post(
        "/api/upload/process",
        files={"file": ("dmy.csv", csv_content, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(mapping)}
    )
    assert res_auto.status_code == 200
    dash = client.get("/api/dashboard").json()
    assert dash["date_bounds"]["min_date"] == "2026-02-01"
    assert dash["date_bounds"]["max_date"] == "2026-02-01"

    client.post("/api/data/clear")
    res_mdy = client.post(
        "/api/upload/process",
        files={"file": ("mdy.csv", csv_content, "text/csv")},
        data={
            "dataset_type": "sales",
            "allow_returns": "true",
            "mapping_json": json.dumps(mapping),
            "date_format": "mdy"
        }
    )
    assert res_mdy.status_code == 200
    dash_mdy = client.get("/api/dashboard").json()
    assert dash_mdy["date_bounds"]["min_date"] == "2026-01-02"
    assert dash_mdy["date_bounds"]["max_date"] == "2026-01-02"


def test_uploads_preserve_existing_product_metadata(client):
    client.post("/api/data/clear")
    client.post("/api/products/add", json={
        "product_id": "META-1",
        "product_name": "Organic Toor Dal 1kg",
        "category": "Pulses",
        "unit_price": 180.0,
        "lead_time_days": 14,
        "minimum_order_quantity": 20.0,
        "case_pack_size": 10.0,
        "initial_stock": 50.0
    })

    # Sales upload with ONLY date, product_id, quantity (no name, category, price, lead time, moq, case pack)
    sales_csv = b"Date,Product_ID,Quantity\n2026-10-01,META-1,5\n"
    sales_mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity"}
    res_sales = client.post(
        "/api/upload/process",
        files={"file": ("sales_min.csv", sales_csv, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(sales_mapping)}
    )
    assert res_sales.status_code == 200

    p = [x for x in client.get("/api/products").json() if x["product_id"] == "META-1"][0]
    assert p["product_name"] == "Organic Toor Dal 1kg"
    assert p["category"] == "Pulses"
    assert p["unit_price"] == 180.0
    assert p["lead_time_days"] == 14
    assert p["minimum_order_quantity"] == 20.0
    assert p["case_pack_size"] == 10.0

    # Inventory upload with ONLY product_id and stock (no name, category, lead_time, moq, case_pack)
    inv_csv = b"Product_ID,Stock\nMETA-1,35\n"
    inv_mapping = {"product_id": "Product_ID", "stock": "Stock"}
    res_inv = client.post(
        "/api/upload/process",
        files={"file": ("inv_min.csv", inv_csv, "text/csv")},
        data={"dataset_type": "inventory", "allow_returns": "true", "mapping_json": json.dumps(inv_mapping)}
    )
    assert res_inv.status_code == 200

    p2 = [x for x in client.get("/api/products").json() if x["product_id"] == "META-1"][0]
    assert p2["product_name"] == "Organic Toor Dal 1kg"
    assert p2["category"] == "Pulses"
    assert p2["unit_price"] == 180.0
    assert p2["lead_time_days"] == 14
    assert p2["minimum_order_quantity"] == 20.0
    assert p2["case_pack_size"] == 10.0

    snap = [s for s in client.get("/api/inventory/snapshots").json() if s["product_id"] == "META-1"][0]
    assert snap["on_hand_qty"] == 35.0
    assert snap["lead_time_days"] == 14

    # Inventory upload with mapped columns that have blank cells for META-1
    inv_blank_csv = b"Product_ID,Product_Name,Category,Stock,Lead_Time,MOQ,Case_Pack\nMETA-1,,,30,,,\n"
    inv_full_mapping = {
        "product_id": "Product_ID", "product_name": "Product_Name", "category": "Category",
        "stock": "Stock", "lead_time": "Lead_Time", "min_order_qty": "MOQ", "case_pack": "Case_Pack"
    }
    res_inv_blank = client.post(
        "/api/upload/process",
        files={"file": ("inv_blanks.csv", inv_blank_csv, "text/csv")},
        data={"dataset_type": "inventory", "allow_returns": "true", "mapping_json": json.dumps(inv_full_mapping)}
    )
    assert res_inv_blank.status_code == 200

    p3 = [x for x in client.get("/api/products").json() if x["product_id"] == "META-1"][0]
    assert p3["product_name"] == "Organic Toor Dal 1kg"
    assert p3["category"] == "Pulses"
    assert p3["lead_time_days"] == 14
    assert p3["minimum_order_quantity"] == 20.0
    assert p3["case_pack_size"] == 10.0


def test_inventory_snapshot_validation_returns_422(client):
    invalid_payloads = [
        {"snapshots": [{}]},  # missing product_id
        {"snapshots": [{"product_id": "   ", "on_hand_qty": 10}]},  # blank product_id
        {"snapshots": [{"product_id": "P1", "on_hand_qty": -5}]},  # negative stock
        {"snapshots": [{"product_id": "P1", "on_order_qty": "abc"}]},  # invalid number
        {"snapshots": [{"product_id": "P1", "lead_time_days": 0}]},  # invalid lead time
    ]
    for payload in invalid_payloads:
        res = client.post("/api/inventory/snapshot", json=payload)
        assert res.status_code == 422, f"Expected 422 for {payload}, got {res.status_code}"


def test_demo_data_labeled_and_removed_on_first_real_upload(client):
    assert client.post("/api/demo/seed").status_code == 200
    assert client.get("/api/shop").json().get("is_demo_data") is True
    assert client.get("/api/dashboard").json().get("is_demo_data") is True
    demo_prods = client.get("/api/products").json()
    assert any(p["product_id"] == "PROD-001" for p in demo_prods)

    # Invalid upload must NOT wipe demo data
    bad_csv = b"Date,Product_ID,Quantity,Revenue\nBAD_DATE,SKU-BAD,5,50\n"
    bad_map = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "revenue": "Revenue"}
    res_bad = client.post(
        "/api/upload/process",
        files={"file": ("bad.csv", bad_csv, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(bad_map)}
    )
    assert res_bad.status_code == 400
    assert client.get("/api/dashboard").json().get("is_demo_data") is True

    # First real upload removes demo data completely
    real_csv = (
        b"Date,Product_ID,Product_Name,Category,Quantity,Unit_Price,Revenue\n"
        b"2026-10-01,REAL-1,Real Rice,Grains,10,60,600\n"
    )
    real_map = {
        "date": "Date", "product_id": "Product_ID", "product_name": "Product_Name",
        "category": "Category", "quantity": "Quantity", "unit_price": "Unit_Price", "revenue": "Revenue"
    }
    res_real = client.post(
        "/api/upload/process",
        files={"file": ("real1.csv", real_csv, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(real_map)}
    )
    assert res_real.status_code == 200
    assert res_real.json().get("demo_data_removed") is True
    assert client.get("/api/shop").json().get("is_demo_data") is False
    assert client.get("/api/dashboard").json().get("is_demo_data") is False

    pids_after_1 = {p["product_id"] for p in client.get("/api/products").json()}
    assert pids_after_1 == {"REAL-1"}

    # Second real upload keeps REAL-1 and adds REAL-2
    real_csv_2 = (
        b"Date,Product_ID,Product_Name,Category,Quantity,Unit_Price,Revenue\n"
        b"2026-10-02,REAL-2,Real Dal,Pulses,4,120,480\n"
    )
    res_real_2 = client.post(
        "/api/upload/process",
        files={"file": ("real2.csv", real_csv_2, "text/csv")},
        data={"dataset_type": "sales", "allow_returns": "true", "mapping_json": json.dumps(real_map)}
    )
    assert res_real_2.status_code == 200
    assert res_real_2.json().get("demo_data_removed") is False
    pids_after_2 = {p["product_id"] for p in client.get("/api/products").json()}
    assert pids_after_2 == {"REAL-1", "REAL-2"}

    # First real inventory upload also removes demo data
    assert client.post("/api/demo/seed").status_code == 200
    assert client.get("/api/shop").json().get("is_demo_data") is True
    inv_csv = b"Product_ID,Product_Name,Stock\nREAL-INV-1,Real Oil,25\n"
    inv_map = {"product_id": "Product_ID", "product_name": "Product_Name", "stock": "Stock"}
    res_inv = client.post(
        "/api/upload/process",
        files={"file": ("inv_real.csv", inv_csv, "text/csv")},
        data={"dataset_type": "inventory", "allow_returns": "true", "mapping_json": json.dumps(inv_map)}
    )
    assert res_inv.status_code == 200
    assert res_inv.json().get("demo_data_removed") is True
    assert {p["product_id"] for p in client.get("/api/products").json()} == {"REAL-INV-1"}


def test_devcontainer_uses_uvicorn_not_streamlit():
    import re
    from pathlib import Path
    raw = (Path(__file__).resolve().parent.parent / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    stripped = re.sub(r"^\s*//.*$", "", raw, flags=re.MULTILINE)
    cfg = json.loads(stripped)

    assert "streamlit" not in raw.lower()
    assert "uvicorn api.index:app" in cfg["postAttachCommand"]["server"]
    assert 8000 in cfg["forwardPorts"]
    assert "8000" in cfg["portsAttributes"]
    assert "api/index.py" in cfg["customizations"]["codespaces"]["openFiles"]





