"""
Data Repository: safe abstraction for CRUD and analytical queries.
Uses SQLAlchemy parameterization and session contexts.
"""

from datetime import datetime, date, timezone
from typing import List, Dict, Any, Optional
import pandas as pd
from sqlalchemy import func, desc
from sqlalchemy.orm import Session

from src.database.models import (
    Shop, Product, Upload, SaleDaily,
    InventorySnapshot, ForecastRun, ForecastResult, ReorderRecommendation
)
from src.database.connection import get_db_context


class Repository:
    def __init__(self, db_url: str = None):
        self.db_url = db_url

    def get_shop(self, shop_id: int = 1) -> Optional[Dict[str, Any]]:
        with get_db_context(self.db_url) as session:
            shop = session.query(Shop).filter(Shop.shop_id == shop_id).first()
            if not shop:
                return None
            return {
                "shop_id": shop.shop_id,
                "shop_name": shop.shop_name,
                "shop_type": shop.shop_type,
                "currency_symbol": shop.currency_symbol,
                "currency_code": shop.currency_code,
                "default_lead_time_days": shop.default_lead_time_days if getattr(shop, "default_lead_time_days", None) is not None else 7,
                "default_review_period_days": shop.default_review_period_days if getattr(shop, "default_review_period_days", None) is not None else 7,
                "default_service_level": shop.default_service_level if getattr(shop, "default_service_level", None) is not None else 0.95,
                "default_safety_stock_method": shop.default_safety_stock_method if getattr(shop, "default_safety_stock_method", None) else "variability",
                "default_replenishment_buffer_pct": shop.default_replenishment_buffer_pct if getattr(shop, "default_replenishment_buffer_pct", None) is not None else 0.20,
                "created_at": shop.created_at
            }

    def update_shop_settings(self, shop_id: int, name: str, shop_type: str, currency_symbol: str, currency_code: str):
        with get_db_context(self.db_url) as session:
            shop = session.query(Shop).filter(Shop.shop_id == shop_id).first()
            if shop:
                shop.shop_name = name
                shop.shop_type = shop_type
                shop.currency_symbol = currency_symbol
                shop.currency_code = currency_code
                return True
            return False

    def update_shop_operational_defaults(
        self,
        shop_id: int,
        lead_time_days: int,
        review_period_days: int,
        service_level: float,
        safety_stock_method: str,
        replenishment_buffer_pct: float
    ) -> bool:
        """Persist default operational & replenishment assumptions for this store."""
        with get_db_context(self.db_url) as session:
            shop = session.query(Shop).filter(Shop.shop_id == shop_id).first()
            if shop:
                shop.default_lead_time_days = int(lead_time_days)
                shop.default_review_period_days = int(review_period_days)
                shop.default_service_level = float(service_level)
                shop.default_safety_stock_method = str(safety_stock_method)
                shop.default_replenishment_buffer_pct = float(replenishment_buffer_pct)
                return True
            return False

    def upsert_products(self, shop_id: int, products_data: List[Dict[str, Any]]):
        """Insert or update products with high performance batch lookup."""
        if not products_data:
            return
        with get_db_context(self.db_url) as session:
            pids = [str(item["product_id"]) for item in products_data]
            existing_records = session.query(Product).filter(
                Product.shop_id == shop_id,
                Product.product_id.in_(pids)
            ).all()
            existing_map = {p.product_id: p for p in existing_records}

            for item in products_data:
                pid = str(item["product_id"])
                raw_name = item.get("product_name")
                clean_name = None if (raw_name is None or pd.isna(raw_name) or str(raw_name).strip().lower() in ("", "nan", "none", "null")) else str(raw_name).strip()
                raw_cat = item.get("category")
                clean_cat = None if (raw_cat is None or pd.isna(raw_cat) or str(raw_cat).strip().lower() in ("", "nan", "none", "null")) else str(raw_cat).strip()

                if pid in existing_map:
                    existing = existing_map[pid]
                    if clean_name is not None:
                        existing.product_name = clean_name
                    if clean_cat is not None:
                        existing.category = clean_cat
                    if "unit_price" in item and item["unit_price"] is not None:
                        price_val = pd.to_numeric(item["unit_price"], errors="coerce")
                        if pd.notna(price_val) and float(price_val) > 0:
                            existing.unit_price = float(price_val)
                    if "lead_time_days" in item and item["lead_time_days"] is not None:
                        lt_val = pd.to_numeric(item["lead_time_days"], errors="coerce")
                        if pd.notna(lt_val):
                            existing.lead_time_days = max(1, int(lt_val))
                    if "minimum_order_quantity" in item and item["minimum_order_quantity"] is not None:
                        moq_val = pd.to_numeric(item["minimum_order_quantity"], errors="coerce")
                        if pd.notna(moq_val):
                            existing.minimum_order_quantity = max(1.0, float(moq_val))
                    if "case_pack_size" in item and item["case_pack_size"] is not None:
                        pack_val = pd.to_numeric(item["case_pack_size"], errors="coerce")
                        if pd.notna(pack_val):
                            existing.case_pack_size = max(1.0, float(pack_val))
                    if "is_active" in item and item["is_active"] is not None:
                        existing.is_active = bool(item["is_active"])
                else:
                    price_val = pd.to_numeric(item.get("unit_price", 0.0), errors="coerce")
                    lt_val = pd.to_numeric(item.get("lead_time_days", 7), errors="coerce")
                    moq_val = pd.to_numeric(item.get("minimum_order_quantity", 1.0), errors="coerce")
                    pack_val = pd.to_numeric(item.get("case_pack_size", 1.0), errors="coerce")
                    new_prod = Product(
                        product_id=pid,
                        shop_id=shop_id,
                        sku=item.get("sku", pid),
                        product_name=clean_name if clean_name is not None else pid,
                        category=clean_cat if clean_cat is not None else "General",
                        unit_price=float(price_val) if pd.notna(price_val) and float(price_val) >= 0 else 0.0,
                        lead_time_days=max(1, int(lt_val)) if pd.notna(lt_val) else 7,
                        minimum_order_quantity=max(1.0, float(moq_val)) if pd.notna(moq_val) else 1.0,
                        case_pack_size=max(1.0, float(pack_val)) if pd.notna(pack_val) else 1.0,
                        is_active=bool(item.get("is_active", True))
                    )
                    session.add(new_prod)
                    existing_map[pid] = new_prod

    def batch_update_products(self, shop_id: int, products_list: List[Dict[str, Any]]) -> int:
        """Batch update catalog products from editable data grid and sync latest snapshot lead times."""
        if not products_list:
            return 0
        updated = 0
        with get_db_context(self.db_url) as session:
            pids = [str(p["product_id"]) for p in products_list if p.get("product_id") is not None]
            existing_records = session.query(Product).filter(
                Product.shop_id == shop_id,
                Product.product_id.in_(pids)
            ).all()
            existing_map = {p.product_id: p for p in existing_records}

            latest_snap_subq = session.query(
                InventorySnapshot.product_id,
                func.max(InventorySnapshot.snapshot_id).label("max_id")
            ).filter(
                InventorySnapshot.shop_id == shop_id,
                InventorySnapshot.product_id.in_(pids)
            ).group_by(InventorySnapshot.product_id).subquery()
            latest_snaps = session.query(InventorySnapshot).join(
                latest_snap_subq, InventorySnapshot.snapshot_id == latest_snap_subq.c.max_id
            ).all()
            latest_snap_map = {s.product_id: s for s in latest_snaps}

            for p in products_list:
                pid = str(p.get("product_id", "")).strip()
                if pid in existing_map:
                    rec = existing_map[pid]
                    if "product_name" in p and p["product_name"] is not None and str(p["product_name"]).strip():
                        rec.product_name = str(p["product_name"]).strip()
                    if "category" in p and p["category"] is not None and str(p["category"]).strip():
                        rec.category = str(p["category"]).strip()
                    if "unit_price" in p and p["unit_price"] is not None:
                        val = pd.to_numeric(p["unit_price"], errors="coerce")
                        if pd.notna(val) and float(val) >= 0:
                            rec.unit_price = float(val)
                    if "lead_time_days" in p and p["lead_time_days"] is not None:
                        val = pd.to_numeric(p["lead_time_days"], errors="coerce")
                        if pd.notna(val):
                            lead = max(1, int(val))
                            rec.lead_time_days = lead
                            if pid in latest_snap_map:
                                latest_snap_map[pid].lead_time_days = lead
                    if "minimum_order_quantity" in p and p["minimum_order_quantity"] is not None:
                        val = pd.to_numeric(p["minimum_order_quantity"], errors="coerce")
                        if pd.notna(val):
                            rec.minimum_order_quantity = max(1.0, float(val))
                    if "case_pack_size" in p and p["case_pack_size"] is not None:
                        val = pd.to_numeric(p["case_pack_size"], errors="coerce")
                        if pd.notna(val):
                            rec.case_pack_size = max(1.0, float(val))
                    if "is_active" in p and p["is_active"] is not None:
                        rec.is_active = bool(p["is_active"])
                    updated += 1
        return updated

    def get_products_df(self, shop_id: int = 1) -> pd.DataFrame:
        with get_db_context(self.db_url) as session:
            products = session.query(Product).filter(Product.shop_id == shop_id).all()
            if not products:
                return pd.DataFrame()
            return pd.DataFrame([
                {
                    "product_id": p.product_id,
                    "product_name": p.product_name,
                    "category": p.category,
                    "unit_price": p.unit_price,
                    "lead_time_days": p.lead_time_days,
                    "minimum_order_quantity": p.minimum_order_quantity,
                    "case_pack_size": p.case_pack_size,
                    "is_active": p.is_active
                }
                for p in products
            ])

    def create_upload_record(self, shop_id: int, file_name: str, file_hash: str,
                             upload_type: str, row_count: int, quality_summary: dict) -> int:
        with get_db_context(self.db_url) as session:
            upload = Upload(
                shop_id=shop_id,
                file_name=file_name,
                file_hash=file_hash,
                upload_type=upload_type,
                row_count=row_count,
                quality_summary=quality_summary,
                status="completed"
            )
            session.add(upload)
            session.flush()
            return upload.upload_id

    def get_upload_history(self, shop_id: int = 1) -> pd.DataFrame:
        with get_db_context(self.db_url) as session:
            uploads = session.query(Upload).filter(Upload.shop_id == shop_id).order_by(desc(Upload.uploaded_at)).all()
            if not uploads:
                return pd.DataFrame()
            return pd.DataFrame([
                {
                    "upload_id": u.upload_id,
                    "file_name": u.file_name,
                    "upload_type": u.upload_type,
                    "uploaded_at": u.uploaded_at.strftime("%Y-%m-%d %H:%M:%S"),
                    "row_count": u.row_count,
                    "status": u.status
                }
                for u in uploads
            ])

    def get_latest_upload(self, shop_id: int = 1) -> Optional[Dict[str, Any]]:
        """Retrieve the most recent upload record including quality summary."""
        with get_db_context(self.db_url) as session:
            u = (
                session.query(Upload)
                .filter(Upload.shop_id == shop_id)
                .order_by(desc(Upload.uploaded_at), desc(Upload.upload_id))
                .first()
            )
            if not u:
                return None
            return {
                "upload_id": u.upload_id,
                "file_name": u.file_name,
                "file_hash": u.file_hash,
                "upload_type": u.upload_type,
                "uploaded_at": u.uploaded_at.strftime("%Y-%m-%d %H:%M:%S"),
                "row_count": u.row_count,
                "status": u.status,
                "quality_summary": u.quality_summary
            }

    def save_daily_sales(self, shop_id: int, upload_id: int, df_daily: pd.DataFrame) -> int:
        """
        High-performance batch upsert for daily sales records.
        Minimizes database roundtrips by querying existing entries in a single pass.
        """
        if df_daily.empty:
            return 0

        with get_db_context(self.db_url) as session:
            min_dt = pd.to_datetime(df_daily["sale_date"]).min().date()
            max_dt = pd.to_datetime(df_daily["sale_date"]).max().date()
            pids = [str(x) for x in df_daily["product_id"].unique()]

            existing_records = session.query(SaleDaily).filter(
                SaleDaily.shop_id == shop_id,
                SaleDaily.product_id.in_(pids),
                SaleDaily.sale_date >= min_dt,
                SaleDaily.sale_date <= max_dt
            ).all()

            existing_map = {(r.product_id, r.sale_date): r for r in existing_records}
            count = 0

            has_gap_flag = "is_gap_filled" in df_daily.columns

            for _, row in df_daily.iterrows():
                dt = pd.to_datetime(row["sale_date"]).date()
                pid = str(row["product_id"])
                qty_val = pd.to_numeric(row["quantity_sold"], errors="coerce")
                rev_val = pd.to_numeric(row["revenue"], errors="coerce")
                qty = 0.0 if (pd.isna(qty_val) or qty_val == float("inf") or qty_val == float("-inf")) else max(0.0, float(qty_val))
                rev = 0.0 if (pd.isna(rev_val) or rev_val == float("inf") or rev_val == float("-inf")) else max(0.0, float(rev_val))
                is_gap = bool(row["is_gap_filled"]) if has_gap_flag and pd.notna(row["is_gap_filled"]) else False
                key = (pid, dt)

                if key in existing_map:
                    if is_gap:
                        continue
                    rec = existing_map[key]
                    rec.quantity_sold = qty
                    rec.revenue = rev
                    rec.upload_id = upload_id
                else:
                    new_sale = SaleDaily(
                        shop_id=shop_id,
                        product_id=pid,
                        sale_date=dt,
                        quantity_sold=qty,
                        revenue=rev,
                        upload_id=upload_id
                    )
                    session.add(new_sale)
                    existing_map[key] = new_sale
                count += 1

            return count

    def get_daily_sales_df(self, shop_id: int = 1, product_ids: List[str] = None,
                           start_date: date = None, end_date: date = None) -> pd.DataFrame:
        """Fetch daily sales merged with product metadata."""
        with get_db_context(self.db_url) as session:
            q = session.query(
                SaleDaily.sale_date,
                SaleDaily.product_id,
                Product.product_name,
                Product.category,
                SaleDaily.quantity_sold,
                SaleDaily.revenue
            ).join(
                Product,
                (SaleDaily.product_id == Product.product_id) & (SaleDaily.shop_id == Product.shop_id)
            ).filter(SaleDaily.shop_id == shop_id)

            if product_ids:
                q = q.filter(SaleDaily.product_id.in_(product_ids))
            if start_date:
                q = q.filter(SaleDaily.sale_date >= start_date)
            if end_date:
                q = q.filter(SaleDaily.sale_date <= end_date)

            q = q.order_by(SaleDaily.sale_date.asc(), SaleDaily.product_id.asc())
            rows = q.all()

            if not rows:
                return pd.DataFrame(columns=["sale_date", "product_id", "product_name", "category", "quantity_sold", "revenue"])

            return pd.DataFrame([
                {
                    "sale_date": pd.to_datetime(r[0]),
                    "product_id": r[1],
                    "product_name": r[2],
                    "category": r[3],
                    "quantity_sold": r[4],
                    "revenue": r[5]
                }
                for r in rows
            ])

    def save_inventory_snapshot(self, shop_id: int, snapshots: List[Dict[str, Any]]):
        with get_db_context(self.db_url) as session:
            now = datetime.now(timezone.utc)
            for s in snapshots:
                def _num(val, default=0.0, min_val=0.0):
                    v = pd.to_numeric(val, errors="coerce")
                    if pd.isna(v) or v == float("inf") or v == float("-inf"):
                        return default
                    return max(min_val, float(v))

                snap = InventorySnapshot(
                    shop_id=shop_id,
                    product_id=str(s["product_id"]).strip(),
                    snapshot_date=now,
                    on_hand_qty=_num(s.get("on_hand_qty", 0.0), 0.0, 0.0),
                    on_order_qty=_num(s.get("on_order_qty", 0.0), 0.0, 0.0),
                    backorders=_num(s.get("backorders", 0.0), 0.0, 0.0),
                    lead_time_days=max(1, int(_num(s.get("lead_time_days", 7), 7.0, 1.0)))
                )
                session.add(snap)

    def get_latest_inventory_snapshots(self, shop_id: int = 1) -> pd.DataFrame:
        """Fetch latest snapshot per product (tie-broken by snapshot_id)."""
        with get_db_context(self.db_url) as session:
            subquery = session.query(
                InventorySnapshot.product_id,
                func.max(InventorySnapshot.snapshot_id).label("max_id")
            ).filter(InventorySnapshot.shop_id == shop_id).group_by(InventorySnapshot.product_id).subquery()

            q = session.query(
                InventorySnapshot.product_id,
                Product.product_name,
                Product.category,
                InventorySnapshot.on_hand_qty,
                InventorySnapshot.on_order_qty,
                InventorySnapshot.backorders,
                InventorySnapshot.lead_time_days,
                Product.minimum_order_quantity,
                Product.case_pack_size,
                InventorySnapshot.snapshot_date
            ).join(
                subquery,
                InventorySnapshot.snapshot_id == subquery.c.max_id
            ).join(
                Product,
                (InventorySnapshot.product_id == Product.product_id) &
                (InventorySnapshot.shop_id == Product.shop_id)
            ).filter(InventorySnapshot.shop_id == shop_id)

            rows = q.all()
            if not rows:
                return pd.DataFrame()

            return pd.DataFrame([
                {
                    "product_id": r[0],
                    "product_name": r[1],
                    "category": r[2],
                    "on_hand_qty": r[3],
                    "on_order_qty": r[4],
                    "backorders": r[5],
                    "lead_time_days": r[6],
                    "minimum_order_quantity": r[7],
                    "case_pack_size": r[8],
                    "snapshot_date": r[9]
                }
                for r in rows
            ])

    def save_forecast_run(self, shop_id: int, model_name: str, horizon_days: int,
                          validation_metrics: dict, config: dict,
                          forecast_rows: List[Dict[str, Any]], upload_id: int = None) -> int:
        with get_db_context(self.db_url) as session:
            run = ForecastRun(
                shop_id=shop_id,
                upload_id=upload_id,
                model_name=model_name,
                model_version="1.0.0",
                horizon_days=horizon_days,
                created_at=datetime.now(timezone.utc),
                validation_metrics=validation_metrics,
                configuration=config
            )
            session.add(run)
            session.flush()

            for fr in forecast_rows:
                dt = pd.to_datetime(fr["forecast_date"]).date()
                res = ForecastResult(
                    run_id=run.run_id,
                    product_id=str(fr["product_id"]),
                    forecast_date=dt,
                    predicted_demand=float(fr["predicted_demand"]),
                    lower_bound=float(fr.get("lower_bound", 0.0)),
                    upper_bound=float(fr.get("upper_bound", 0.0))
                )
                session.add(res)

            return run.run_id

    def get_latest_forecast_run(self, shop_id: int = 1, prefer_batch: bool = False) -> Optional[Dict[str, Any]]:
        with get_db_context(self.db_url) as session:
            q = (
                session.query(ForecastRun)
                .filter(ForecastRun.shop_id == shop_id)
                .order_by(desc(ForecastRun.created_at), desc(ForecastRun.run_id))
            )
            run = None
            if prefer_batch:
                for candidate in q.all():
                    cfg = candidate.configuration or {}
                    if isinstance(cfg, dict) and cfg.get("batch"):
                        run = candidate
                        break
            if not run:
                run = q.first()
            if not run:
                return None
            return {
                "run_id": run.run_id,
                "model_name": run.model_name,
                "model_version": run.model_version,
                "horizon_days": run.horizon_days,
                "created_at": run.created_at,
                "validation_metrics": run.validation_metrics,
                "configuration": run.configuration
            }

    def get_forecast_results_df(self, run_id: int) -> pd.DataFrame:
        with get_db_context(self.db_url) as session:
            rows = session.query(
                ForecastResult.forecast_date,
                ForecastResult.product_id,
                Product.product_name,
                Product.category,
                ForecastResult.predicted_demand,
                ForecastResult.lower_bound,
                ForecastResult.upper_bound
            ).outerjoin(
                Product,
                ForecastResult.product_id == Product.product_id
            ).filter(ForecastResult.run_id == run_id).order_by(ForecastResult.forecast_date.asc()).all()

            if not rows:
                return pd.DataFrame()

            return pd.DataFrame([
                {
                    "forecast_date": pd.to_datetime(r[0]),
                    "product_id": r[1],
                    "product_name": r[2] or r[1],
                    "category": r[3] or "General",
                    "predicted_demand": r[4],
                    "lower_bound": r[5],
                    "upper_bound": r[6]
                }
                for r in rows
            ])

    def save_recommendations(self, run_id: int, recommendations: List[Dict[str, Any]]):
        with get_db_context(self.db_url) as session:
            # Delete old recommendations for this run if any
            session.query(ReorderRecommendation).filter(ReorderRecommendation.run_id == run_id).delete()
            for rec in recommendations:
                r = ReorderRecommendation(
                    run_id=run_id,
                    product_id=str(rec["product_id"]),
                    current_stock=rec.get("current_stock"),
                    inventory_position=rec.get("inventory_position"),
                    reorder_point=rec.get("reorder_point"),
                    safety_stock=rec.get("safety_stock"),
                    expected_lead_time_demand=rec.get("expected_lead_time_demand"),
                    order_up_to_target=rec.get("order_up_to_target"),
                    suggested_qty=float(rec.get("suggested_qty", 0.0)),
                    risk_status=rec.get("risk_status", "Insufficient Inventory Information"),
                    inventory_mode=rec.get("inventory_mode", "estimated_mode"),
                    explanation=rec.get("explanation", ""),
                    created_at=datetime.now(timezone.utc)
                )
                session.add(r)

    def update_recommendations_overrides(self, run_id: int, overrides: Dict[str, float]) -> int:
        """Update user-edited suggested order quantities in the database."""
        if not overrides:
            return 0
        updated = 0
        with get_db_context(self.db_url) as session:
            recs = session.query(ReorderRecommendation).filter(ReorderRecommendation.run_id == run_id).all()
            for r in recs:
                if r.product_id in overrides:
                    val = pd.to_numeric(overrides[r.product_id], errors="coerce")
                    if pd.isna(val) or val == float("inf") or val == float("-inf"):
                        continue
                    r.suggested_qty = max(0.0, float(val))
                    updated += 1
        return updated

    def get_recommendations_df(self, run_id: int) -> pd.DataFrame:
        with get_db_context(self.db_url) as session:
            rows = session.query(
                ReorderRecommendation.recommendation_id,
                ReorderRecommendation.product_id,
                Product.product_name,
                Product.category,
                ReorderRecommendation.current_stock,
                ReorderRecommendation.inventory_position,
                ReorderRecommendation.reorder_point,
                ReorderRecommendation.safety_stock,
                ReorderRecommendation.expected_lead_time_demand,
                ReorderRecommendation.order_up_to_target,
                ReorderRecommendation.suggested_qty,
                ReorderRecommendation.risk_status,
                ReorderRecommendation.inventory_mode,
                ReorderRecommendation.explanation,
                ReorderRecommendation.created_at,
                Product.unit_price
            ).outerjoin(
                Product,
                ReorderRecommendation.product_id == Product.product_id
            ).filter(ReorderRecommendation.run_id == run_id).all()

            if not rows:
                return pd.DataFrame()

            return pd.DataFrame([
                {
                    "recommendation_id": r[0],
                    "product_id": r[1],
                    "product_name": r[2] or r[1],
                    "category": r[3] or "General",
                    "current_stock": r[4],
                    "inventory_position": r[5],
                    "reorder_point": r[6],
                    "safety_stock": r[7],
                    "expected_lead_time_demand": r[8],
                    "order_up_to_target": r[9],
                    "suggested_qty": r[10],
                    "risk_status": r[11],
                    "inventory_mode": r[12],
                    "explanation": r[13],
                    "created_at": r[14],
                    "unit_price": r[15] if len(r) > 15 and r[15] is not None else 0.0
                }
                for r in rows
            ])

    def get_stock_alerts_summary(self, shop_id: int = 1) -> Dict[str, Any]:
        """Get summary of inventory risks and products needing immediate replenishment."""
        latest_run = self.get_latest_forecast_run(shop_id=shop_id, prefer_batch=True)
        if not latest_run:
            return {"has_forecast": False, "stock_risk": 0, "reorder_review": 0, "adequate": 0, "total_items": 0}

        recs_df = self.get_recommendations_df(latest_run["run_id"])
        if recs_df.empty:
            return {"has_forecast": True, "stock_risk": 0, "reorder_review": 0, "adequate": 0, "total_items": 0}

        counts = recs_df["risk_status"].value_counts().to_dict()
        critical_items = recs_df[recs_df["risk_status"].isin(["Stock Risk", "Reorder Review"])][["product_name", "risk_status", "suggested_qty"]].to_dict(orient="records")

        return {
            "has_forecast": True,
            "stock_risk": counts.get("Stock Risk", 0),
            "reorder_review": counts.get("Reorder Review", 0),
            "adequate": counts.get("Adequate Stock", 0),
            "excess": counts.get("Potential Excess Stock", 0),
            "info_needed": counts.get("Insufficient Inventory Information", 0),
            "total_items": len(recs_df),
            "critical_items": critical_items
        }

    def clear_all_data(self, shop_id: int = 1):
        with get_db_context(self.db_url) as session:
            run_ids = [
                r[0] for r in session.query(ForecastRun.run_id).filter(ForecastRun.shop_id == shop_id).all()
            ]
            if run_ids:
                session.query(ReorderRecommendation).filter(ReorderRecommendation.run_id.in_(run_ids)).delete(synchronize_session=False)
                session.query(ForecastResult).filter(ForecastResult.run_id.in_(run_ids)).delete(synchronize_session=False)
            session.query(ForecastRun).filter(ForecastRun.shop_id == shop_id).delete(synchronize_session=False)
            session.query(InventorySnapshot).filter(InventorySnapshot.shop_id == shop_id).delete(synchronize_session=False)
            session.query(SaleDaily).filter(SaleDaily.shop_id == shop_id).delete(synchronize_session=False)
            session.query(Upload).filter(Upload.shop_id == shop_id).delete(synchronize_session=False)
            session.query(Product).filter(Product.shop_id == shop_id).delete(synchronize_session=False)

    def is_demo_only(self, shop_id: int = 1) -> bool:
        """Return True if the shop currently holds only synthetic demo upload records."""
        with get_db_context(self.db_url) as session:
            uploads = session.query(Upload.file_hash).filter(Upload.shop_id == shop_id).all()
            if not uploads:
                return False
            hashes = [u[0] for u in uploads]
            has_demo = any(h == "demo_hash" for h in hashes)
            has_real = any(h != "demo_hash" for h in hashes)
            return has_demo and not has_real
