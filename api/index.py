"""
FastAPI Full-Stack Application for Retail Forecasting & Inventory Optimization System.
Entry point for local execution and Vercel Serverless Function deployment.
"""

import sys
import os
import io
import json
import logging
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from typing import List, Dict, Any, Optional
from urllib.parse import unquote, parse_qs, urlencode, quote

logger = logging.getLogger(__name__)

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, Request, UploadFile, File, Form, Query, HTTPException, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from src.config import (
    DEFAULT_CURRENCY, DEFAULT_CURRENCY_CODE, ALLOWED_HORIZONS,
    SERVICE_LEVEL_Z_MAP, SAMPLE_DIR, TEMPLATE_DIR
)
from src.database.connection import init_db
from src.database.repository import Repository
from src.analytics.kpis import (
    compute_overview_kpis, get_top_and_bottom_products,
    compute_category_breakdown, compute_weekday_weekend_stats
)
from src.forecasting.train import DemandModelTrainer, get_available_models
from src.forecasting.predict import generate_future_forecast
from src.inventory.recommendations import (
    generate_mode_a_recommendations, generate_mode_b_recommendations
)
from src.ingestion.file_reader import read_uploaded_file, get_excel_sheet_names, FileReadError
from src.ingestion.column_mapper import auto_detect_columns, validate_mapping
from src.preprocessing.cleaning import DataCleaner
from src.preprocessing.aggregation import aggregate_daily_sales
from src.generate_samples import generate_all_samples
from src.exports.excel_report import generate_retail_master_excel, convert_df_to_csv_bytes

import pandas as pd
import numpy as np


def _sanitize_for_json(obj):
    """Recursively replace NaN/Infinity floats and numpy scalars with JSON-safe values."""
    if isinstance(obj, np.floating):
        val = float(obj)
        return None if (pd.isna(val) or np.isinf(val)) else val
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, float):
        if pd.isna(obj) or np.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_json(v) for v in obj]
    return obj


def _compute_po_summary(recs_df: pd.DataFrame) -> Dict[str, Any]:
    """Safely compute PO summary handling NaN or missing unit_price/suggested_qty."""
    if recs_df.empty:
        return {"order_items": 0, "total_units": 0.0, "total_cost": 0.0}
    qty_series = pd.to_numeric(recs_df["suggested_qty"], errors="coerce").fillna(0.0)
    price_series = (
        pd.to_numeric(recs_df["unit_price"], errors="coerce").fillna(0.0)
        if "unit_price" in recs_df.columns
        else pd.Series(0.0, index=recs_df.index)
    )
    po_mask = qty_series > 0
    return {
        "order_items": int(po_mask.sum()),
        "total_units": round(float(qty_series[po_mask].sum()), 1),
        "total_cost": round(float((qty_series[po_mask] * price_series[po_mask]).sum()), 2)
    }


class VercelPathRewriteMiddleware:
    """
    On Vercel, a rewrite in vercel.json ({'source': '/(.*)', 'destination': '/api/index.py?__vercel_path__=/$1'})
    passes the actual requested client path in the '__vercel_path__' query parameter.
    This middleware detects '__vercel_path__', restores the real client path into scope['path'],
    and removes '__vercel_path__' from scope['query_string'] so application endpoints work cleanly.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            query_bytes = scope.get("query_string", b"")
            if b"__vercel_path__" in query_bytes:
                qs = parse_qs(query_bytes.decode("latin1", errors="replace"), keep_blank_values=True)
                if "__vercel_path__" in qs and qs["__vercel_path__"]:
                    real_path = qs["__vercel_path__"][0].split("?")[0]
                    if not real_path.startswith("/"):
                        real_path = "/" + real_path
                    while real_path.startswith("//"):
                        real_path = real_path[1:]
                    if real_path and real_path not in ("/api/index.py", "/api/index"):
                        scope["path"] = real_path
                        scope["raw_path"] = quote(real_path, safe="/").encode("ascii")
                    del qs["__vercel_path__"]
                    scope["query_string"] = urlencode(qs, doseq=True).encode("ascii")
            elif scope.get("path") in ("/api/index.py", "/api/index", "api/index.py", "api/index"):
                headers = dict(scope.get("headers", []))
                matched_header = (
                    headers.get(b"x-matched-path")
                    or headers.get(b"x-forwarded-uri")
                    or headers.get(b"x-invoke-path")
                    or headers.get(b"x-original-uri")
                )
                if matched_header:
                    real_path = unquote(matched_header.decode("utf-8", errors="replace")).split("?")[0]
                    if not real_path.startswith("/"):
                        real_path = "/" + real_path
                    while real_path.startswith("//"):
                        real_path = real_path[1:]
                    if real_path and real_path not in ("/api/index.py", "/api/index"):
                        scope["path"] = real_path
                        scope["raw_path"] = quote(real_path, safe="/").encode("ascii")
        await self.app(scope, receive, send)


app = FastAPI(
    title="Retail Sales Forecasting & Inventory System",
    description="Intelligent Demand Prediction & Supply Chain Optimization for Small Retailers",
    version="2.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(VercelPathRewriteMiddleware)

def get_repo(auto_seed: bool = True) -> Repository:
    created_default_shop = init_db()
    repo = Repository()
    # Auto-seed demo data ONLY on a brand-new database (first boot / fresh Vercel /tmp).
    # Never resurrect demo data after the user explicitly purges all records.
    if auto_seed and created_default_shop:
        try:
            seed_kirana_demo(repo, 1)
        except Exception:
            logger.exception("Failed to auto-seed initial Kirana demo dataset")
    return repo


def seed_kirana_demo(repo: Repository, shop_id: int = 1):
    """Seed synthetic Kirana retail data."""
    if not (SAMPLE_DIR / "sample_daily_sales.csv").exists():
        generate_all_samples()

    df_sample_daily = pd.read_csv(SAMPLE_DIR / "sample_daily_sales.csv")
    df_sample_inv = pd.read_csv(SAMPLE_DIR / "sample_inventory.csv")

    prods_data = []
    for _, r in df_sample_inv.iterrows():
        prods_data.append({
            "product_id": str(r["product_id"]),
            "product_name": str(r["product_name"]),
            "category": str(r["category"]),
            "unit_price": float(df_sample_daily[df_sample_daily["product_id"] == r["product_id"]]["revenue"].sum() /
                                max(1, df_sample_daily[df_sample_daily["product_id"] == r["product_id"]]["quantity_sold"].sum())),
            "lead_time_days": int(r["lead_time_days"]),
            "minimum_order_quantity": float(r["min_order_qty"]),
            "case_pack_size": float(r["case_pack_size"])
        })
    repo.upsert_products(shop_id, prods_data)

    upload_id = repo.create_upload_record(
        shop_id=shop_id,
        file_name="sample_daily_sales.csv",
        file_hash="demo_hash",
        upload_type="combined",
        row_count=len(df_sample_daily),
        quality_summary={
            "initial_rows": len(df_sample_daily),
            "accepted_rows": len(df_sample_daily),
            "flagged_rows": 0,
            "excluded_rows": 0,
            "missing_dates": 0,
            "missing_products": 0,
            "duplicate_records": 0,
            "negative_quantities": 0,
            "negative_prices": 0,
            "imputed_quantities": 0,
            "imputed_revenues": 0,
            "imputed_prices": 0,
            "returns_policy": "Retained as Net Returns",
            "cleaning_actions": [
                "Demo dataset loaded with 12 staple grocery products.",
                "Generated 90 days of synthetic daily sales records."
            ]
        }
    )

    repo.save_daily_sales(shop_id, upload_id, df_sample_daily)

    inv_snapshots = []
    for _, r in df_sample_inv.iterrows():
        inv_snapshots.append({
            "product_id": str(r["product_id"]),
            "on_hand_qty": float(r["current_stock"]),
            "on_order_qty": float(r["on_order"]),
            "backorders": 0.0,
            "lead_time_days": int(r["lead_time_days"])
        })
    repo.save_inventory_snapshot(shop_id, inv_snapshots)

    # Automatically generate baseline forecast and replenishment recommendations for out-of-the-box demo
    try:
        sales_df = repo.get_daily_sales_df(shop_id)
        if not sales_df.empty:
            trainer = DemandModelTrainer(val_days=10)
            products_list = sales_df[["product_id", "product_name"]].drop_duplicates()
            all_rows = []
            batch_models = {}

            for _, r in products_list.iterrows():
                pid = r["product_id"]
                p_daily = sales_df[sales_df["product_id"] == pid].sort_values(by="sale_date").reset_index(drop=True)
                res = trainer.train_and_evaluate(p_daily, model_preference="Best Model (Auto-select)")
                f_df = generate_future_forecast(res, product_id=pid, horizon_days=15)
                all_rows.extend(f_df.to_dict(orient="records"))
                m = res["selected_model_name"]
                batch_models[m] = batch_models.get(m, 0) + 1

            run_id = repo.save_forecast_run(
                shop_id=shop_id,
                model_name=f"Batch Portfolio ({len(products_list)} Products)",
                horizon_days=15,
                validation_metrics={"models_used": batch_models},
                config={"model_preference": "Best Model (Auto-select)", "batch": True},
                forecast_rows=all_rows
            )

            # Generate mode B recommendations
            f_results_df = repo.get_forecast_results_df(run_id)
            snaps_df = repo.get_latest_inventory_snapshots(shop_id)
            recs = generate_mode_b_recommendations(
                forecast_results_df=f_results_df,
                inventory_snapshots_df=snaps_df,
                historical_daily_sales_df=sales_df,
                review_period_days=7,
                safety_stock_method="variability",
                service_level=0.95,
                buffer_percentage=0.20
            )
            repo.save_recommendations(run_id, recs)
    except Exception:
        logger.exception("Failed to generate initial demo forecast/recommendations")


# ---------------- API ROUTES ----------------

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "retail-forecasting-api", "version": "2.0.0"}


@app.get("/api/shop")
def get_shop_info():
    repo = get_repo()
    shop = repo.get_shop(1)
    if not shop:
        shop = {
            "shop_id": 1,
            "shop_name": "Kirana & Retail Hub",
            "shop_type": "Grocery & FMCG Retail",
            "currency_symbol": DEFAULT_CURRENCY,
            "currency_code": DEFAULT_CURRENCY_CODE,
            "default_lead_time_days": 7,
            "default_review_period_days": 7,
            "default_service_level": 0.95,
            "default_safety_stock_method": "variability",
            "default_replenishment_buffer_pct": 0.20
        }
    shop["is_demo_data"] = repo.is_demo_only(1)
    return shop


class ShopProfileUpdate(BaseModel):
    shop_name: str = Field(..., min_length=1, max_length=150)
    shop_type: str = Field(..., min_length=1, max_length=80)
    currency_symbol: str = Field(..., min_length=1, max_length=10)
    currency_code: str = Field(..., min_length=1, max_length=10)


@app.post("/api/shop")
def update_shop_profile(data: ShopProfileUpdate):
    repo = get_repo()
    success = repo.update_shop_settings(
        1,
        data.shop_name.strip(),
        data.shop_type.strip(),
        data.currency_symbol.strip(),
        data.currency_code.strip().upper()
    )
    return {"success": success}


class OperationalDefaultsUpdate(BaseModel):
    lead_time_days: int = Field(..., ge=1, le=365)
    review_period_days: int = Field(..., ge=1, le=180)
    service_level: float = Field(..., gt=0.0, lt=1.0)
    safety_stock_method: str
    replenishment_buffer_pct: float = Field(..., ge=0.0, le=5.0)


@app.post("/api/shop/defaults")
def update_operational_defaults(data: OperationalDefaultsUpdate):
    method = data.safety_stock_method if data.safety_stock_method in ("variability", "buffer") else "variability"
    repo = get_repo()
    success = repo.update_shop_operational_defaults(
        1, data.lead_time_days, data.review_period_days,
        data.service_level, method, data.replenishment_buffer_pct
    )
    return {"success": success}


@app.get("/api/dashboard")
def get_dashboard_data(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    categories: Optional[str] = None
):
    repo = get_repo()
    shop = repo.get_shop(1) or {}
    cur = shop.get("currency_symbol", "₹")

    is_demo = repo.is_demo_only(1)
    shop["is_demo_data"] = is_demo

    sales_df = repo.get_daily_sales_df(1)
    if sales_df.empty:
        return {
            "has_data": False,
            "is_demo_data": is_demo,
            "shop": shop,
            "alerts": {"stock_risk": 0, "reorder_review": 0, "total_items": 0}
        }

    # Date filter
    filtered_df = sales_df.copy()
    filtered_df["dt"] = pd.to_datetime(filtered_df["sale_date"]).dt.date

    if start_date:
        try:
            s_d = pd.to_datetime(start_date).date()
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid start_date format: '{start_date}'. Expected YYYY-MM-DD.")
        filtered_df = filtered_df[filtered_df["dt"] >= s_d]
    if end_date:
        try:
            e_d = pd.to_datetime(end_date).date()
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid end_date format: '{end_date}'. Expected YYYY-MM-DD.")
        filtered_df = filtered_df[filtered_df["dt"] <= e_d]

    # Category filter
    all_categories = sorted(sales_df["category"].unique().tolist())
    if categories:
        cat_list = [c.strip() for c in categories.split(",") if c.strip()]
        if cat_list:
            filtered_df = filtered_df[filtered_df["category"].isin(cat_list)]

    kpis = compute_overview_kpis(filtered_df)
    alerts = repo.get_stock_alerts_summary(1)

    # Calculate period growth
    daily_rev = filtered_df.groupby("dt")["revenue"].sum().sort_index()
    if len(daily_rev) >= 4:
        half_pt = len(daily_rev) // 2
        rev_first = daily_rev.iloc[:half_pt].mean()
        rev_second = daily_rev.iloc[half_pt:].mean()
        growth_pct = round(((rev_second - rev_first) / rev_first * 100.0), 1) if rev_first > 0 else 0.0
    else:
        growth_pct = 0.0

    # Daily revenue trend
    daily_trend = filtered_df.groupby("dt").agg(
        revenue=("revenue", "sum"),
        units=("quantity_sold", "sum")
    ).reset_index()
    daily_trend["rolling_7_rev"] = daily_trend["revenue"].rolling(7, min_periods=1).mean().round(2)
    daily_trend["rolling_7_units"] = daily_trend["units"].rolling(7, min_periods=1).mean().round(1)
    daily_trend["date_str"] = daily_trend["dt"].astype(str)

    # Category breakdown
    cat_df = compute_category_breakdown(filtered_df)

    # Day of week stats
    day_stats = compute_weekday_weekend_stats(filtered_df)

    # Top & Bottom products
    top_p, bot_p = get_top_and_bottom_products(filtered_df, top_n=5)
    tot_rev = max(1.0, float(filtered_df["revenue"].sum()))
    if not top_p.empty:
        top_p["share_pct"] = (top_p["revenue"] / tot_rev * 100).round(1)
    if not bot_p.empty:
        bot_p["share_pct"] = (bot_p["revenue"] / tot_rev * 100).round(1)

    min_date_str = str(sales_df["sale_date"].min().date())
    max_date_str = str(sales_df["sale_date"].max().date())

    return _sanitize_for_json({
        "has_data": True,
        "is_demo_data": is_demo,
        "shop": shop,
        "kpis": kpis,
        "growth_pct": growth_pct,
        "alerts": alerts,
        "all_categories": all_categories,
        "date_bounds": {"min_date": min_date_str, "max_date": max_date_str},
        "daily_trend": daily_trend.to_dict(orient="records"),
        "category_breakdown": cat_df.to_dict(orient="records"),
        "day_stats": day_stats.to_dict(orient="records"),
        "top_products": top_p.to_dict(orient="records") if not top_p.empty else [],
        "bottom_products": bot_p.to_dict(orient="records") if not bot_p.empty else []
    })


@app.get("/api/analytics")
def get_analytics_data(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    categories: Optional[str] = None,
    products: Optional[str] = None
):
    repo = get_repo()
    sales_df = repo.get_daily_sales_df(1)
    if sales_df.empty:
        return {"has_data": False}

    all_categories = sorted(sales_df["category"].unique().tolist())
    min_date_str = str(sales_df["sale_date"].min().date())
    max_date_str = str(sales_df["sale_date"].max().date())

    df = sales_df.copy()
    df["dt"] = pd.to_datetime(df["sale_date"]).dt.date

    if start_date:
        try:
            df = df[df["dt"] >= pd.to_datetime(start_date).date()]
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid start_date format: '{start_date}'. Expected YYYY-MM-DD.")
    if end_date:
        try:
            df = df[df["dt"] <= pd.to_datetime(end_date).date()]
        except Exception:
            raise HTTPException(status_code=400, detail=f"Invalid end_date format: '{end_date}'. Expected YYYY-MM-DD.")
    if categories:
        cat_list = [c.strip() for c in categories.split(",") if c.strip()]
        if cat_list:
            df = df[df["category"].isin(cat_list)]
    if products:
        prod_list = [p.strip() for p in products.split(",") if p.strip()]
        if prod_list:
            df = df[df["product_name"].isin(prod_list)]

    if df.empty:
        return {
            "has_data": True,
            "is_empty": True,
            "all_categories": all_categories,
            "date_bounds": {"min_date": min_date_str, "max_date": max_date_str}
        }

    # Summary numbers
    f_rev = float(df["revenue"].sum())
    f_units = float(df["quantity_sold"].sum())
    f_days = int(df["dt"].nunique())
    f_asp = round((f_rev / f_units), 2) if f_units > 0 else 0.0

    # Pareto ABC
    prod_agg = df.groupby(["product_id", "product_name", "category"]).agg(
        revenue=("revenue", "sum"),
        units=("quantity_sold", "sum")
    ).reset_index().sort_values(by="revenue", ascending=False).reset_index(drop=True)

    tot_rev = max(1.0, float(prod_agg["revenue"].sum()))
    prod_agg["cum_revenue"] = prod_agg["revenue"].cumsum()
    prod_agg["cum_share_pct"] = (prod_agg["cum_revenue"] / tot_rev * 100).round(2)

    def get_abc(row):
        if row["cum_share_pct"] <= 80.0 or row.name == 0:
            return "Class A (Top 80%)"
        elif row["cum_share_pct"] <= 95.0:
            return "Class B (Next 15%)"
        else:
            return "Class C (Bottom 5%)"

    prod_agg["abc_class"] = prod_agg.apply(get_abc, axis=1)

    # Monthly performance
    df["year_month"] = pd.to_datetime(df["sale_date"]).dt.to_period("M").astype(str)
    monthly_agg = df.groupby("year_month").agg(
        total_rev=("revenue", "sum"),
        total_units=("quantity_sold", "sum"),
        active_days=("dt", "nunique")
    ).reset_index()
    monthly_agg["avg_daily_rev"] = (monthly_agg["total_rev"] / monthly_agg["active_days"]).round(2)

    # Day of week breakdown
    df["dow_num"] = pd.to_datetime(df["sale_date"]).dt.dayofweek
    df["dow_name"] = pd.to_datetime(df["sale_date"]).dt.day_name()
    dow_df = df.groupby(["dow_num", "dow_name"]).agg(
        total_rev=("revenue", "sum"),
        total_units=("quantity_sold", "sum"),
        day_count=("dt", "nunique")
    ).reset_index().sort_values(by="dow_num")
    dow_df["avg_rev"] = (dow_df["total_rev"] / dow_df["day_count"]).round(2)
    dow_df["avg_units"] = (dow_df["total_units"] / dow_df["day_count"]).round(1)

    # Heatmap category x day
    heat_pivot = df.pivot_table(index="category", columns="dow_name", values="revenue", aggfunc="mean").fillna(0).round(2)
    day_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    avail_days = [d for d in day_order if d in heat_pivot.columns]
    heat_pivot = heat_pivot[avail_days]

    heatmap_data = {
        "categories": heat_pivot.index.tolist(),
        "days": avail_days,
        "values": heat_pivot.values.tolist()
    }

    return _sanitize_for_json({
        "has_data": True,
        "is_empty": False,
        "all_categories": all_categories,
        "date_bounds": {"min_date": min_date_str, "max_date": max_date_str},
        "summary": {
            "revenue": round(f_rev, 2),
            "units": round(f_units, 1),
            "asp": f_asp,
            "active_days": f_days
        },
        "pareto_products": prod_agg.to_dict(orient="records"),
        "monthly_agg": monthly_agg.to_dict(orient="records"),
        "dow_stats": dow_df.to_dict(orient="records"),
        "heatmap": heatmap_data
    })


@app.get("/api/products")
def get_products():
    repo = get_repo()
    prods_df = repo.get_products_df(1)
    if prods_df.empty:
        return []
    return _sanitize_for_json(prods_df.to_dict(orient="records"))


class ProductBatchUpdate(BaseModel):
    products: List[Dict[str, Any]]


@app.post("/api/products/batch")
def batch_update_products(data: ProductBatchUpdate):
    repo = get_repo()
    count = repo.batch_update_products(1, data.products)
    return {"updated": count}


class ProductAdd(BaseModel):
    product_id: str = Field(..., min_length=1, max_length=100)
    product_name: str = Field(..., min_length=1, max_length=255)
    category: str = "General"
    unit_price: float = Field(0.0, ge=0.0)
    lead_time_days: int = Field(7, ge=1, le=365)
    minimum_order_quantity: float = Field(1.0, ge=1.0)
    case_pack_size: float = Field(1.0, ge=1.0)
    initial_stock: Optional[float] = Field(None, ge=0.0)


@app.post("/api/products/add")
def add_product(data: ProductAdd):
    pid = data.product_id.strip()
    pname = data.product_name.strip()
    if not pid or not pname:
        raise HTTPException(status_code=400, detail="Product ID and Product Name cannot be empty.")
    repo = get_repo()
    repo.upsert_products(1, [{
        "product_id": pid,
        "product_name": pname,
        "category": (data.category or "General").strip() or "General",
        "unit_price": data.unit_price,
        "lead_time_days": data.lead_time_days,
        "minimum_order_quantity": data.minimum_order_quantity,
        "case_pack_size": data.case_pack_size
    }])
    if data.initial_stock is not None:
        repo.save_inventory_snapshot(1, [{
            "product_id": pid,
            "on_hand_qty": data.initial_stock,
            "on_order_qty": 0.0,
            "backorders": 0.0,
            "lead_time_days": data.lead_time_days
        }])
    return {"success": True}


class InventorySnapshotItem(BaseModel):
    product_id: str = Field(..., min_length=1, max_length=100)
    on_hand_qty: float = Field(0.0, ge=0.0, allow_inf_nan=False)
    on_order_qty: float = Field(0.0, ge=0.0, allow_inf_nan=False)
    backorders: float = Field(0.0, ge=0.0, allow_inf_nan=False)
    lead_time_days: int = Field(7, ge=1, le=365)

    @field_validator("product_id")
    @classmethod
    def product_id_not_blank(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("product_id cannot be blank")
        return cleaned


class InventorySnapshotUpdate(BaseModel):
    snapshots: List[InventorySnapshotItem]


@app.post("/api/inventory/snapshot")
def save_inventory_snapshot(data: InventorySnapshotUpdate):
    repo = get_repo()
    payload = [item.model_dump() for item in data.snapshots]
    repo.save_inventory_snapshot(1, payload)
    return {"saved": len(payload)}


@app.get("/api/inventory/snapshots")
def get_inventory_snapshots():
    repo = get_repo()
    snaps = repo.get_latest_inventory_snapshots(1)
    if snaps.empty:
        return []
    snaps["snapshot_date_str"] = pd.to_datetime(snaps["snapshot_date"]).dt.strftime("%Y-%m-%d %H:%M:%S")
    return _sanitize_for_json(snaps.to_dict(orient="records"))


@app.post("/api/demo/seed")
def reload_demo_data():
    repo = get_repo(auto_seed=False)
    repo.clear_all_data(1)
    generate_all_samples()
    seed_kirana_demo(repo, 1)
    return {"success": True, "message": "Built-in Kirana Store demo dataset successfully populated."}


@app.post("/api/data/clear")
def clear_all_data():
    repo = get_repo(auto_seed=False)
    repo.clear_all_data(1)
    return {"success": True, "message": "All database records have been purged."}


@app.get("/api/quality/latest")
def get_latest_quality_report():
    repo = get_repo()
    upload = repo.get_latest_upload(1)
    if not upload or not upload.get("quality_summary"):
        return {
            "has_report": False,
            "message": "No upload audit report available yet."
        }
    return {
        "has_report": True,
        "file_name": upload.get("file_name"),
        "upload_type": upload.get("upload_type", "sales"),
        "uploaded_at": upload.get("uploaded_at"),
        "quality_report": upload["quality_summary"]
    }


# ---------------- FORECASTING & INVENTORY ----------------

@app.get("/api/forecast/models")
def list_forecast_models():
    """Return available forecasting algorithms and runtime dependency status."""
    return {"models": get_available_models()}


class ForecastRequest(BaseModel):
    product_id: Optional[str] = None
    horizon_days: int = 15
    model_preference: str = "Best Model (Auto-select)"
    is_batch: bool = False
    persist: bool = True


@app.post("/api/forecast/run")
def run_forecast(data: ForecastRequest):
    repo = get_repo()
    sales_df = repo.get_daily_sales_df(1)
    if sales_df.empty:
        raise HTTPException(status_code=400, detail="No sales records in database. Please upload or seed data first.")

    horizon = max(1, min(90, int(data.horizon_days)))
    trainer = DemandModelTrainer(val_days=min(14, max(4, int(horizon * 0.7))))

    if not data.is_batch:
        pid = data.product_id
        if not pid:
            pid = sales_df["product_id"].iloc[0]

        prod_daily = sales_df[sales_df["product_id"] == pid].sort_values(by="sale_date").reset_index(drop=True)
        if prod_daily.empty:
            raise HTTPException(
                status_code=400,
                detail=f"No historical sales records found for product '{pid}'. Upload sales data for this product before forecasting."
            )
        pname = prod_daily["product_name"].iloc[0] if "product_name" in prod_daily else pid

        train_res = trainer.train_and_evaluate(
            prod_daily,
            model_preference=data.model_preference,
            target_col="quantity_sold"
        )
        forecast_df = generate_future_forecast(
            train_res,
            product_id=pid,
            horizon_days=horizon
        )

        run_id = None
        if data.persist:
            run_id = repo.save_forecast_run(
                shop_id=1,
                model_name=train_res["selected_model_name"],
                horizon_days=horizon,
                validation_metrics=train_res["val_metrics"],
                config={"model_preference": data.model_preference, "product_id": pid, "batch": False},
                forecast_rows=forecast_df.to_dict(orient="records")
            )

        # Prepare payload
        forecast_df["forecast_date_str"] = pd.to_datetime(forecast_df["forecast_date"]).dt.strftime("%A, %b %d, %Y")
        hist_recent = prod_daily.tail(60).copy()
        hist_recent["date_str"] = pd.to_datetime(hist_recent["sale_date"]).dt.strftime("%Y-%m-%d")

        return _sanitize_for_json({
            "run_id": run_id,
            "persisted": bool(data.persist),
            "product_id": pid,
            "product_name": pname,
            "selected_model": train_res["selected_model_name"],
            "val_metrics": train_res["val_metrics"],
            "data_notes": train_res.get("data_notes", "Standard"),
            "candidate_evaluations": train_res.get("candidate_evaluations", {}),
            "forecast": forecast_df.to_dict(orient="records"),
            "history": hist_recent[["date_str", "quantity_sold"]].to_dict(orient="records"),
            "val_dates": train_res.get("val_dates", []),
            "val_predictions": train_res.get("val_predictions", [])
        })

    else:
        # Batch forecast
        products_list = sales_df[["product_id", "product_name"]].drop_duplicates()
        all_rows = []
        batch_models = {}

        for _, r in products_list.iterrows():
            pid = r["product_id"]
            p_daily = sales_df[sales_df["product_id"] == pid].sort_values(by="sale_date").reset_index(drop=True)
            if p_daily.empty:
                continue
            res = trainer.train_and_evaluate(p_daily, model_preference=data.model_preference)
            f_df = generate_future_forecast(res, product_id=pid, horizon_days=horizon)
            all_rows.extend(f_df.to_dict(orient="records"))
            m = res["selected_model_name"]
            batch_models[m] = batch_models.get(m, 0) + 1

        run_id = repo.save_forecast_run(
            shop_id=1,
            model_name=f"Batch Portfolio ({len(products_list)} Products)",
            horizon_days=horizon,
            validation_metrics={"models_used": batch_models},
            config={"model_preference": data.model_preference, "batch": True},
            forecast_rows=all_rows
        )

        return _sanitize_for_json({
            "run_id": run_id,
            "is_batch": True,
            "total_products": len(products_list),
            "models_used": batch_models
        })


@app.get("/api/forecast/latest")
def get_latest_forecast(product_id: Optional[str] = None):
    repo = get_repo()
    latest_run = repo.get_latest_forecast_run(1, prefer_batch=True)
    if not latest_run:
        return {"has_forecast": False}

    forecast_results = repo.get_forecast_results_df(latest_run["run_id"])
    if forecast_results.empty:
        return {"has_forecast": False}

    if product_id:
        forecast_results = forecast_results[forecast_results["product_id"] == product_id]
        if forecast_results.empty:
            return {"has_forecast": False}

    forecast_results["forecast_date_str"] = pd.to_datetime(forecast_results["forecast_date"]).dt.strftime("%A, %b %d, %Y")

    return _sanitize_for_json({
        "has_forecast": True,
        "run": latest_run,
        "forecast_results": forecast_results.to_dict(orient="records")
    })


class OptimizationRequest(BaseModel):
    mode: str = "Workflow B"  # "Workflow B" or "Workflow A"
    review_period_days: int = Field(7, ge=1, le=180)
    safety_stock_method: str = "variability"
    service_level: float = Field(0.95, gt=0.0, lt=1.0)
    buffer_percentage: float = Field(0.20, ge=0.0, le=5.0)
    planning_period_days: int = Field(15, ge=1, le=180)


@app.post("/api/inventory/optimize")
def run_optimization(data: OptimizationRequest):
    repo = get_repo()
    latest_run = repo.get_latest_forecast_run(1, prefer_batch=True)
    if not latest_run:
        raise HTTPException(status_code=400, detail="No demand forecast found. Please run a forecast before optimizing inventory.")

    forecast_results_df = repo.get_forecast_results_df(latest_run["run_id"])
    if forecast_results_df.empty:
        raise HTTPException(status_code=400, detail="Forecast run contains zero prediction records.")

    is_mode_b = "Workflow B" in data.mode
    snapshots_df = repo.get_latest_inventory_snapshots(1)

    if is_mode_b:
        sales_daily_df = repo.get_daily_sales_df(1)
        recs = generate_mode_b_recommendations(
            forecast_results_df=forecast_results_df,
            inventory_snapshots_df=snapshots_df,
            historical_daily_sales_df=sales_daily_df,
            review_period_days=data.review_period_days,
            safety_stock_method=data.safety_stock_method,
            service_level=data.service_level,
            buffer_percentage=data.buffer_percentage
        )
    else:
        prods_df = repo.get_products_df(1)
        recs = generate_mode_a_recommendations(
            forecast_results_df=forecast_results_df,
            products_df=prods_df,
            planning_period_days=data.planning_period_days,
            replenishment_buffer_pct=data.buffer_percentage
        )

    repo.save_recommendations(latest_run["run_id"], recs)
    saved_recs_df = repo.get_recommendations_df(latest_run["run_id"])

    po_summary = _compute_po_summary(saved_recs_df)
    counts = saved_recs_df["risk_status"].value_counts().to_dict() if not saved_recs_df.empty else {}

    return _sanitize_for_json({
        "success": True,
        "run_id": latest_run["run_id"],
        "mode": "Workflow B" if is_mode_b else "Workflow A",
        "total_items": len(saved_recs_df),
        "status_counts": counts,
        "po_summary": po_summary,
        "recommendations": saved_recs_df.to_dict(orient="records")
    })


@app.get("/api/inventory/recommendations")
def get_recommendations():
    repo = get_repo()
    latest_run = repo.get_latest_forecast_run(1, prefer_batch=True)
    if not latest_run:
        return {"has_recommendations": False}

    recs_df = repo.get_recommendations_df(latest_run["run_id"])
    if recs_df.empty:
        return {"has_recommendations": False}

    counts = recs_df["risk_status"].value_counts().to_dict()
    po_summary = _compute_po_summary(recs_df)

    return _sanitize_for_json({
        "has_recommendations": True,
        "run_id": latest_run["run_id"],
        "status_counts": counts,
        "po_summary": po_summary,
        "recommendations": recs_df.to_dict(orient="records")
    })


class OverridesUpdate(BaseModel):
    overrides: Dict[str, float]


@app.post("/api/inventory/overrides")
def update_recommendations_overrides(data: OverridesUpdate):
    repo = get_repo()
    latest_run = repo.get_latest_forecast_run(1, prefer_batch=True)
    if not latest_run:
        raise HTTPException(status_code=400, detail="No active forecast run.")
    count = repo.update_recommendations_overrides(latest_run["run_id"], data.overrides)
    return {"saved": count}


# ---------------- UPLOADS & FILE INGESTION ----------------

@app.post("/api/upload/preview")
async def preview_upload(
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Form(None)
):
    contents = await file.read()
    try:
        raw_df, meta = read_uploaded_file(contents, file.filename, sheet_name=sheet_name)
        detected_map = auto_detect_columns(list(raw_df.columns))
        sample_rows = raw_df.head(10).where(raw_df.head(10).notna(), None).to_dict(orient="records")
        return _sanitize_for_json({
            "success": True,
            "meta": meta,
            "detected_mapping": detected_map,
            "sample_rows": sample_rows,
            "all_columns": list(raw_df.columns)
        })
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/upload/process")
async def process_upload(
    file: UploadFile = File(...),
    dataset_type: str = Form("sales"),
    allow_returns: bool = Form(True),
    mapping_json: str = Form(...),
    sheet_name: Optional[str] = Form(None),
    date_format: str = Form("auto")
):
    repo = get_repo(auto_seed=False)
    shop = repo.get_shop(1) or {}
    contents = await file.read()

    try:
        raw_df, meta = read_uploaded_file(contents, file.filename, sheet_name=sheet_name)
        confirmed_mapping = json.loads(mapping_json)

        clean_mapping = {
            k: (v if v and v != "-- None / Not Present --" else None)
            for k, v in confirmed_mapping.items()
        }

        req_type = "sales" if dataset_type == "sales" else "inventory"
        is_valid, validation_errors = validate_mapping(clean_mapping, upload_type=req_type)
        if not is_valid:
            raise HTTPException(status_code=400, detail="; ".join(validation_errors))

        cleaner = DataCleaner(clean_mapping)

        if req_type == "sales":
            cleaned_df, quality_report = cleaner.clean_sales_data(raw_df, allow_returns=allow_returns, date_format=date_format)
            if cleaned_df.empty:
                raise HTTPException(
                    status_code=400,
                    detail="No valid sales rows remained after data cleaning. Please verify your column mappings and date/quantity formats."
                )
            df_daily = aggregate_daily_sales(cleaned_df, shop_id=1, fill_gaps_with_zeros=True)

            # Never mix synthetic demo data with real user uploads
            demo_data_removed = False
            if repo.is_demo_only(1):
                repo.clear_all_data(1)
                demo_data_removed = True

            def _has_raw_val(val) -> bool:
                if val is None or (isinstance(val, float) and pd.isna(val)):
                    return False
                try:
                    if pd.isna(val):
                        return False
                except Exception:
                    pass
                return str(val).strip().lower() not in ("", "nan", "none", "null", "n/a")

            pname_src = clean_mapping.get("product_name")
            cat_src = clean_mapping.get("category")

            prods_to_upsert = []
            for pid, pgroup in cleaned_df.groupby("product_id"):
                prod_payload: Dict[str, Any] = {"product_id": str(pid)}

                if pname_src and pname_src in raw_df.columns:
                    raw_names = raw_df.loc[pgroup.index, pname_src]
                    non_blank = [str(v).strip() for v in raw_names if _has_raw_val(v)]
                    if non_blank:
                        prod_payload["product_name"] = non_blank[0]

                if cat_src and cat_src in raw_df.columns:
                    raw_cats = raw_df.loc[pgroup.index, cat_src]
                    non_blank = [str(v).strip() for v in raw_cats if _has_raw_val(v)]
                    if non_blank:
                        prod_payload["category"] = non_blank[0]

                med_price = pgroup["unit_price"].loc[pgroup["unit_price"] > 0].median()
                if pd.notna(med_price) and float(med_price) > 0:
                    prod_payload["unit_price"] = float(med_price)

                prods_to_upsert.append(prod_payload)
            repo.upsert_products(1, prods_to_upsert)

            upload_id = repo.create_upload_record(
                shop_id=1,
                file_name=file.filename,
                file_hash=meta["file_hash"],
                upload_type="sales",
                row_count=len(raw_df),
                quality_summary=quality_report
            )
            rows_saved = repo.save_daily_sales(1, upload_id, df_daily)

            return _sanitize_for_json({
                "success": True,
                "upload_id": upload_id,
                "file_name": file.filename,
                "upload_type": "sales",
                "rows_cleaned": len(cleaned_df),
                "daily_records_saved": rows_saved,
                "products_count": len(prods_to_upsert),
                "demo_data_removed": demo_data_removed,
                "quality_report": quality_report
            })
        else:
            cleaned_inv, inv_report = cleaner.clean_inventory_data(raw_df)
            if cleaned_inv.empty:
                raise HTTPException(
                    status_code=400,
                    detail="No valid inventory rows remained after data cleaning. Please verify your column mappings."
                )

            # Never mix synthetic demo data with real user uploads
            demo_data_removed = False
            if repo.is_demo_only(1):
                repo.clear_all_data(1)
                demo_data_removed = True

            def _has_raw_val(val) -> bool:
                if val is None:
                    return False
                try:
                    if pd.isna(val):
                        return False
                except Exception:
                    pass
                return str(val).strip().lower() not in ("", "nan", "none", "null", "n/a")

            pname_src = clean_mapping.get("product_name")
            cat_src = clean_mapping.get("category")
            lead_src = clean_mapping.get("lead_time")
            moq_src = clean_mapping.get("min_order_qty")
            pack_src = clean_mapping.get("case_pack")

            existing_prods_df = repo.get_products_df(1)
            existing_lead_map = (
                {str(r["product_id"]): int(r["lead_time_days"]) for _, r in existing_prods_df.iterrows() if pd.notna(r["lead_time_days"])}
                if not existing_prods_df.empty else {}
            )

            prods_to_upsert = []
            snapshots = []
            for row_idx, row in cleaned_inv.iterrows():
                pid = str(row["product_id"]).strip()
                raw_row = raw_df.loc[row_idx]
                prod_payload: Dict[str, Any] = {"product_id": pid}

                if pname_src and pname_src in raw_df.columns and _has_raw_val(raw_row[pname_src]):
                    prod_payload["product_name"] = str(raw_row[pname_src]).strip()
                if cat_src and cat_src in raw_df.columns and _has_raw_val(raw_row[cat_src]):
                    prod_payload["category"] = str(raw_row[cat_src]).strip()

                has_lead = bool(lead_src and lead_src in raw_df.columns and _has_raw_val(raw_row[lead_src]))
                if has_lead:
                    lead = max(1, int(row.get("lead_time", 7)))
                    prod_payload["lead_time_days"] = lead
                else:
                    lead = max(1, existing_lead_map.get(pid, 7))

                if moq_src and moq_src in raw_df.columns and _has_raw_val(raw_row[moq_src]):
                    prod_payload["minimum_order_quantity"] = max(1.0, float(row.get("min_order_qty", 1.0)))
                if pack_src and pack_src in raw_df.columns and _has_raw_val(raw_row[pack_src]):
                    prod_payload["case_pack_size"] = max(1.0, float(row.get("case_pack", 1.0)))

                prods_to_upsert.append(prod_payload)
                snapshots.append({
                    "product_id": pid,
                    "on_hand_qty": float(row.get("stock", 0.0)),
                    "on_order_qty": float(row.get("on_order", 0.0)),
                    "backorders": 0.0,
                    "lead_time_days": lead
                })

            repo.upsert_products(1, prods_to_upsert)
            repo.save_inventory_snapshot(1, snapshots)
            upload_id = repo.create_upload_record(
                shop_id=1,
                file_name=file.filename,
                file_hash=meta["file_hash"],
                upload_type="inventory",
                row_count=len(raw_df),
                quality_summary=inv_report
            )
            return _sanitize_for_json({
                "success": True,
                "upload_id": upload_id,
                "file_name": file.filename,
                "upload_type": "inventory",
                "products_count": len(snapshots),
                "demo_data_removed": demo_data_removed,
                "quality_report": inv_report
            })
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------- EXPORT REPORTS ----------------

@app.get("/api/reports/excel")
def download_excel_report():
    repo = get_repo()
    shop = repo.get_shop(1) or {}
    sales_df = repo.get_daily_sales_df(1)
    if sales_df.empty:
        raise HTTPException(status_code=400, detail="No data available to generate report.")

    kpis = compute_overview_kpis(sales_df)
    products_df = repo.get_products_df(1)
    latest_run = repo.get_latest_forecast_run(1, prefer_batch=True)
    forecast_df = repo.get_forecast_results_df(latest_run["run_id"]) if latest_run else pd.DataFrame()
    recs_df = repo.get_recommendations_df(latest_run["run_id"]) if latest_run else pd.DataFrame()
    latest_upload = repo.get_latest_upload(1)
    quality_report = latest_upload.get("quality_summary") if latest_upload else None

    inv_mode = recs_df["inventory_mode"].iloc[0] if not recs_df.empty else "inventory_mode"
    val_metrics = latest_run["validation_metrics"] if latest_run else None

    excel_bytes = generate_retail_master_excel(
        shop_info=shop,
        kpis=kpis,
        cleaned_sales_df=sales_df,
        quality_report=quality_report,
        product_analytics_df=products_df,
        forecast_results_df=forecast_df,
        validation_metrics=val_metrics,
        recommendations_df=recs_df,
        inventory_mode=inv_mode,
        model_name=latest_run.get("model_name") if latest_run else None
    )

    safe_name = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in shop.get("shop_name", "Retail"))
    filename = f"{safe_name}_Full_Report.xlsx"
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.get("/api/reports/csv/{report_type}")
def download_csv_report(report_type: str):
    repo = get_repo()
    if report_type == "sales":
        df = repo.get_daily_sales_df(1)
        filename = "daily_sales.csv"
    elif report_type == "products":
        df = repo.get_products_df(1)
        filename = "products_catalog.csv"
    elif report_type == "forecast":
        latest = repo.get_latest_forecast_run(1, prefer_batch=True)
        df = repo.get_forecast_results_df(latest["run_id"]) if latest else pd.DataFrame()
        filename = "demand_forecast.csv"
    elif report_type == "recommendations":
        latest = repo.get_latest_forecast_run(1, prefer_batch=True)
        df = repo.get_recommendations_df(latest["run_id"]) if latest else pd.DataFrame()
        filename = "inventory_recommendations.csv"
    elif report_type == "purchase_order":
        latest = repo.get_latest_forecast_run(1, prefer_batch=True)
        if latest:
            recs = repo.get_recommendations_df(latest["run_id"])
            if not recs.empty:
                qty_s = pd.to_numeric(recs["suggested_qty"], errors="coerce").fillna(0.0)
                price_s = pd.to_numeric(recs["unit_price"], errors="coerce").fillna(0.0)
                df = recs[qty_s > 0].copy()
                if not df.empty:
                    df["total_cost"] = (qty_s[qty_s > 0] * price_s[qty_s > 0]).round(2)
            else:
                df = pd.DataFrame()
        else:
            df = pd.DataFrame()
        filename = "confirmed_purchase_order.csv"
    else:
        raise HTTPException(status_code=404, detail="Invalid report type.")

    if df.empty:
        raise HTTPException(status_code=400, detail="No data available for this section.")

    csv_bytes = convert_df_to_csv_bytes(df)
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


# ---------------- SPA FRONTEND ROUTE ----------------

def get_index_html() -> str:
    """Resolve and read the SPA index.html across local and Vercel serverless environments."""
    candidate_paths = [
        Path(__file__).resolve().parent / "templates" / "index.html",
        PROJECT_ROOT / "templates" / "index.html",
        Path("templates/index.html"),
        Path("api/templates/index.html"),
        Path("/var/task/templates/index.html"),
        Path("/var/task/api/templates/index.html"),
    ]
    for p in candidate_paths:
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    return f.read()
            except Exception:
                pass
    return "<h1>Retail Pulse AI System Running</h1><p>FastAPI serverless backend is live.</p>"


@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
@app.get("/api/index", response_class=HTMLResponse)
@app.get("/api/index.py", response_class=HTMLResponse)
def serve_root(request: Request):
    return HTMLResponse(content=get_index_html())


@app.get("/{full_path:path}", response_class=HTMLResponse)
async def serve_spa(request: Request, full_path: str):
    clean_path = full_path.strip("/")

    # If root, index, or Vercel serverless rewrite entrypoint, return HTML SPA
    if clean_path in ("", "index.py", "index", "api/index", "api/index.py", "index.html"):
        return serve_root(request)

    # Don't intercept unrecognized /api/* calls (let client see 404 for bad API calls)
    if clean_path.startswith("api/"):
        raise HTTPException(status_code=404, detail=f"API endpoint '/{clean_path}' not found.")

    return serve_root(request)
