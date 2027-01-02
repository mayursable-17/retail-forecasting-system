"""
Tests for Data Cleaning, Anomaly Handling, and Quality Audit Reporting.
"""

import pytest
import pandas as pd
import numpy as np

from src.preprocessing.cleaning import DataCleaner


def test_clean_missing_and_unparseable_dates():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 5, "Price": 10.0, "Revenue": 50.0},
        {"Date": "", "Product": "P1", "Quantity": 2, "Price": 10.0, "Revenue": 20.0},  # Missing
        {"Date": "NOT_A_DATE", "Product": "P1", "Quantity": 3, "Price": 10.0, "Revenue": 30.0},  # Invalid
        {"Date": "2026-10-02", "Product": "P1", "Quantity": 4, "Price": 10.0, "Revenue": 40.0},
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 2
    assert report["missing_dates"] == 1
    assert report["excluded_rows"] == 2


def test_clean_negative_quantities_as_returns():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 10, "Price": 20.0, "Revenue": 200.0},
        {"Date": "2026-10-01", "Product": "P1", "Quantity": -2, "Price": 20.0, "Revenue": -40.0}, # Return
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    
    # 1. Allow returns
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw, allow_returns=True)
    assert len(clean_df) == 2
    assert report["negative_quantities"] == 1
    assert report["returns_policy"] == "Retained as Net Returns"

    # 2. Disallow returns
    cleaner2 = DataCleaner(mapping)
    clean_df2, report2 = cleaner2.clean_sales_data(df_raw, allow_returns=False)
    assert len(clean_df2) == 1
    assert report2["excluded_rows"] == 1


def test_clean_duplicate_transactions():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 5, "Price": 20.0, "Revenue": 100.0},
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 5, "Price": 20.0, "Revenue": 100.0}, # Exact duplicate
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 1
    assert report["duplicate_records"] == 1


def test_impute_missing_quantity_and_revenue():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product": "P1", "Quantity": None, "Price": 50.0, "Revenue": 250.0}, # Qty should be 5
        {"Date": "2026-10-02", "Product": "P1", "Quantity": 4, "Price": 50.0, "Revenue": None},      # Rev should be 200
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 2
    assert clean_df.iloc[0]["quantity"] == 5.0
    assert clean_df.iloc[1]["revenue"] == 200.0
    assert report["imputed_quantities"] == 1
    assert report["imputed_revenues"] == 1


def test_distinct_transaction_ids_not_dropped_as_duplicates():
    df_raw = pd.DataFrame([
        {"transaction_id": "TXN-1", "Date": "2026-10-01", "Product": "P1", "Quantity": 1, "Price": 20.0, "Revenue": 20.0},
        {"transaction_id": "TXN-2", "Date": "2026-10-01", "Product": "P1", "Quantity": 1, "Price": 20.0, "Revenue": 20.0},
        {"transaction_id": "TXN-2", "Date": "2026-10-01", "Product": "P1", "Quantity": 1, "Price": 20.0, "Revenue": 20.0},  # True dup
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 2
    assert report["duplicate_records"] == 1


def test_clean_inventory_sanitizes_blank_category_and_clamps_values():
    df_raw = pd.DataFrame([
        {"Product_ID": "P1", "Product_Name": None, "Category": None, "Stock": -3, "On_Order": -2, "Lead_Time": 0, "MOQ": 0, "Pack": 0},
    ])
    mapping = {
        "product_id": "Product_ID", "product_name": "Product_Name", "category": "Category",
        "stock": "Stock", "on_order": "On_Order", "lead_time": "Lead_Time",
        "min_order_qty": "MOQ", "case_pack": "Pack"
    }
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_inventory_data(df_raw)

    assert len(clean_df) == 1
    assert clean_df.iloc[0]["category"] == "General"
    assert clean_df.iloc[0]["product_name"] == "P1"
    assert clean_df.iloc[0]["stock"] == 0.0
    assert clean_df.iloc[0]["on_order"] == 0.0
    assert clean_df.iloc[0]["lead_time"] == 1
    assert clean_df.iloc[0]["min_order_qty"] == 1.0
    assert clean_df.iloc[0]["case_pack"] == 1.0


def test_clean_sales_blank_product_name_falls_back_to_id():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product_ID": "SKU-7", "Product_Name": None, "Quantity": 3, "Price": 10.0, "Revenue": 30.0},
        {"Date": "2026-10-02", "Product_ID": "SKU-8", "Product_Name": "   ", "Quantity": 2, "Price": 15.0, "Revenue": 30.0},
    ])
    mapping = {"date": "Date", "product_id": "Product_ID", "product_name": "Product_Name", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, _ = cleaner.clean_sales_data(df_raw)
    assert list(clean_df["product_name"]) == ["SKU-7", "SKU-8"]


def test_clean_sales_rejects_infinite_values():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product_ID": "P1", "Quantity": 5, "Price": 10.0, "Revenue": 50.0},
        {"Date": "2026-10-02", "Product_ID": "P1", "Quantity": np.inf, "Price": 10.0, "Revenue": 50.0},
    ])
    mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)
    assert len(clean_df) == 1
    assert report["excluded_rows"] == 1


def test_clean_dates_iso_and_dayfirst_default():
    df_raw = pd.DataFrame([
        {"Date": "01/02/2026", "Product_ID": "P1", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
        {"Date": "01-02-2026", "Product_ID": "P2", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
        {"Date": "2026-02-01", "Product_ID": "P3", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
        {"Date": "2026-03-04", "Product_ID": "P4", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
        {"Date": "15/02/2026", "Product_ID": "P5", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
    ])
    mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 5
    by_pid = {row["product_id"]: row["date"].date().isoformat() for _, row in clean_df.iterrows()}
    assert by_pid["P1"] == "2026-02-01"
    assert by_pid["P2"] == "2026-02-01"
    assert by_pid["P3"] == "2026-02-01"
    assert by_pid["P4"] == "2026-03-04"
    assert by_pid["P5"] == "2026-02-15"
    assert report["invalid_dates"] == 0


def test_clean_dates_format_override_mdy_and_iso():
    df_raw = pd.DataFrame([
        {"Date": "01/02/2026", "Product_ID": "P1", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
        {"Date": "2026-03-04", "Product_ID": "P2", "Quantity": 1, "Price": 10.0, "Revenue": 10.0},
    ])
    mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}

    cleaner_mdy = DataCleaner(mapping, date_format="mdy")
    df_mdy, _ = cleaner_mdy.clean_sales_data(df_raw)
    by_pid_mdy = {row["product_id"]: row["date"].date().isoformat() for _, row in df_mdy.iterrows()}
    assert by_pid_mdy["P1"] == "2026-01-02"
    assert by_pid_mdy["P2"] == "2026-03-04"

    cleaner_iso = DataCleaner(mapping)
    df_iso, report_iso = cleaner_iso.clean_sales_data(df_raw, date_format="iso")
    by_pid_iso = {row["product_id"]: row["date"].date().isoformat() for _, row in df_iso.iterrows()}
    assert by_pid_iso["P2"] == "2026-03-04"
    assert "P1" not in by_pid_iso
    assert report_iso["invalid_dates"] == 1


def test_identical_rows_without_txn_id_kept_and_flagged():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 5, "Price": 20.0, "Revenue": 100.0},
        {"Date": "2026-10-01", "Product": "P1", "Quantity": 5, "Price": 20.0, "Revenue": 100.0},
    ])
    mapping = {"date": "Date", "product_id": "Product", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw)

    assert len(clean_df) == 2
    assert clean_df["quantity"].sum() == 10.0
    assert report["duplicate_records"] == 1
    assert report["flagged_rows"] >= 1


def test_clean_sales_parses_commas_and_indian_currency_numbers():
    df_raw = pd.DataFrame([
        {"Date": "2026-10-01", "Product_ID": "P1", "Quantity": "1,200", "Price": "₹10", "Revenue": "Rs. 12,000"},
        {"Date": "2026-10-02", "Product_ID": "P2", "Quantity": "5", "Price": "Rs. 25,000", "Revenue": "Rs. 1,25,000"},
        {"Date": "2026-10-03", "Product_ID": "P3", "Quantity": "-2", "Price": "INR 500/-", "Revenue": "-₹1,000"},
        {"Date": "2026-10-04", "Product_ID": "P4", "Quantity": "12abc", "Price": "₹10", "Revenue": ""},
    ])
    mapping = {"date": "Date", "product_id": "Product_ID", "quantity": "Quantity", "unit_price": "Price", "revenue": "Revenue"}
    cleaner = DataCleaner(mapping)
    clean_df, report = cleaner.clean_sales_data(df_raw, allow_returns=True)

    assert len(clean_df) == 3
    by_pid = {r["product_id"]: (r["quantity"], r["unit_price"], r["revenue"]) for _, r in clean_df.iterrows()}
    assert by_pid["P1"] == (1200.0, 10.0, 12000.0)
    assert by_pid["P2"] == (5.0, 25000.0, 125000.0)
    assert by_pid["P3"] == (-2.0, 500.0, -1000.0)
    assert report["excluded_rows"] == 1


def test_clean_inventory_parses_commas_in_numbers():
    df_raw = pd.DataFrame([
        {"Product_ID": "P1", "Stock": "1,200", "On_Order": "2,500", "Lead_Time": "7", "MOQ": "1,000", "Case_Pack": "12"},
    ])
    mapping = {
        "product_id": "Product_ID", "stock": "Stock", "on_order": "On_Order",
        "lead_time": "Lead_Time", "min_order_qty": "MOQ", "case_pack": "Case_Pack"
    }
    cleaner = DataCleaner(mapping)
    clean_df, _ = cleaner.clean_inventory_data(df_raw)
    assert clean_df.iloc[0]["stock"] == 1200.0
    assert clean_df.iloc[0]["on_order"] == 2500.0
    assert clean_df.iloc[0]["min_order_qty"] == 1000.0



