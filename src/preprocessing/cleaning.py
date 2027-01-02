"""
Data Cleaning & Quality Pipeline.
Validates, cleans, and audits raw retail records according to Module 4 specifications.
"""

import re
from datetime import date as _date, datetime as _datetime
from typing import Dict, List, Any, Tuple, Optional
import numpy as np
import pandas as pd


_ISO_DATE_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T\s].*)?$")
_SLASH_DASH_DATE_RE = re.compile(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}(?:\s.*)?$")
_CURRENCY_PREFIX_RE = re.compile(r"^(?:[₹$€£]|(?:rs|inr|re)\.?(?=\s|\d|[+-]))\s*", re.IGNORECASE)
_CURRENCY_SUFFIX_RE = re.compile(r"\s*(?:/-|[₹$€£]|(?:rs|inr|re)\.?)$", re.IGNORECASE)
_FORMATTED_NUM_RE = re.compile(r"^[+-]?(?:(?:\d{1,3}(?:,\d{2,3})+)|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?$")


def _parse_numeric_value(val: Any) -> float:
    """Parse formatted numbers and Indian currency strings such as '1,200', '₹10', 'Rs. 1,25,000'."""
    if val is None or isinstance(val, bool):
        return np.nan
    if isinstance(val, (int, float, np.integer, np.floating)):
        return float(val)
    s = str(val).strip()
    if not s:
        return np.nan

    # Extract optional leading sign before or after currency prefix (e.g., '-₹10', '₹-10', '-Rs. 100')
    sign = ""
    if s[0] in ("+", "-"):
        sign = s[0]
        s = s[1:].strip()

    s = _CURRENCY_PREFIX_RE.sub("", s).strip()
    if not sign and s and s[0] in ("+", "-"):
        sign = s[0]
        s = s[1:].strip()

    s = _CURRENCY_SUFFIX_RE.sub("", s).strip()
    if not s:
        return np.nan

    candidate = f"{sign}{s}"
    if candidate.lower() in ("inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        return float(candidate)
    if not _FORMATTED_NUM_RE.match(candidate):
        return np.nan
    try:
        return float(candidate.replace(",", ""))
    except ValueError:
        return np.nan


def _parse_numeric_series(series: pd.Series) -> pd.Series:
    """Vector-friendly wrapper that handles mixed formatted/currency numeric series."""
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    return series.map(_parse_numeric_value).astype(float)


def _normalize_date_format(date_format: Optional[str]) -> str:
    fmt = str(date_format or "auto").strip().lower()
    aliases = {
        "auto": "auto",
        "dmy": "dmy",
        "dd/mm/yyyy": "dmy",
        "dd-mm-yyyy": "dmy",
        "dayfirst": "dmy",
        "mdy": "mdy",
        "mm/dd/yyyy": "mdy",
        "mm-dd-yyyy": "mdy",
        "monthfirst": "mdy",
        "iso": "iso",
        "yyyy-mm-dd": "iso",
    }
    return aliases.get(fmt, "auto")


def _parse_dates(series: pd.Series, date_format: str = "auto") -> pd.Series:
    """
    Parse dates cleanly across mixed inputs:
    - Native date/datetime/Timestamp values pass straight through.
    - 'auto' (default): ISO (YYYY-MM-DD / YYYY/MM/DD) parsed as ISO (dayfirst=False);
      slash/dash dates (DD/MM/YYYY, DD-MM-YYYY) parsed as day-first (dayfirst=True).
    - 'dmy': day-first for slash/dash dates (ISO still parsed as ISO).
    - 'mdy': month-first for slash/dash dates (ISO still parsed as ISO).
    - 'iso': only ISO-shaped strings (and native date objects) are accepted.
    """
    mode = _normalize_date_format(date_format)
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")

    non_null_mask = series.notnull()
    if not non_null_mask.any():
        return result

    iso_indices = []
    delim_indices = []
    other_indices = []
    native_indices = []

    for idx, val in series[non_null_mask].items():
        if isinstance(val, (pd.Timestamp, _datetime, _date, np.datetime64)):
            native_indices.append(idx)
            continue
        s = str(val).strip()
        if not s:
            continue
        if _ISO_DATE_RE.match(s):
            iso_indices.append(idx)
        elif _SLASH_DASH_DATE_RE.match(s):
            delim_indices.append(idx)
        else:
            other_indices.append(idx)

    if native_indices:
        result.loc[native_indices] = pd.to_datetime(series.loc[native_indices], errors="coerce")

    if iso_indices:
        iso_vals = series.loc[iso_indices].astype(str).str.strip()
        result.loc[iso_indices] = pd.to_datetime(iso_vals, errors="coerce", format="mixed", dayfirst=False)

    if delim_indices and mode != "iso":
        delim_vals = series.loc[delim_indices].astype(str).str.strip()
        dayfirst = mode in ("auto", "dmy")
        result.loc[delim_indices] = pd.to_datetime(delim_vals, errors="coerce", format="mixed", dayfirst=dayfirst)

    if other_indices and mode != "iso":
        other_vals = series.loc[other_indices].astype(str).str.strip()
        dayfirst = mode in ("auto", "dmy")
        result.loc[other_indices] = pd.to_datetime(other_vals, errors="coerce", format="mixed", dayfirst=dayfirst)

    return result


class DataCleaner:
    def __init__(self, mapping: Dict[str, Optional[str]], date_format: str = "auto"):
        self.mapping = mapping
        self.date_format = _normalize_date_format(date_format)
        self.actions_taken: List[str] = []
        self.quality_report: Dict[str, Any] = {}

    def clean_sales_data(
        self,
        raw_df: pd.DataFrame,
        allow_returns: bool = True,
        date_format: Optional[str] = None
    ) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """
        Clean raw sales dataframe using user-confirmed column mappings.
        
        Parameters:
        - raw_df: Original input DataFrame (preserved untouched).
        - allow_returns: If True, negative quantities are interpreted as returns/refunds
          and deducted from net demand, rather than being discarded.
          
        Returns:
        - (cleaned_df, quality_report)
        """
        df = raw_df.copy()
        initial_count = len(df)
        self.actions_taken = []

        date_col = self.mapping.get("date")
        prod_id_col = self.mapping.get("product_id")
        prod_name_col = self.mapping.get("product_name")
        qty_col = self.mapping.get("quantity")
        price_col = self.mapping.get("unit_price")
        rev_col = self.mapping.get("revenue")
        cat_col = self.mapping.get("category")

        # Track audit metrics
        missing_dates = 0
        missing_products = 0
        duplicate_records = 0
        invalid_numbers = 0
        negative_qtys = 0
        negative_prices = 0
        flagged_count = 0
        excluded_count = 0

        # Rename mapped columns to standardized names without creating duplicate column names
        standard_cols_map = {}
        for std_key, orig_col in self.mapping.items():
            if orig_col and orig_col in df.columns:
                if std_key in df.columns and orig_col != std_key:
                    df = df.drop(columns=[std_key])
                standard_cols_map[orig_col] = std_key

        # Keep track of unmapped original columns
        df = df.rename(columns=standard_cols_map)

        # Detect optional transaction identifier column so distinct customer transactions
        # with identical (date, product_id, quantity, revenue) are NOT falsely dropped.
        txn_id_col = None
        std_keys_set = set(standard_cols_map.values())
        for c in df.columns:
            if c in std_keys_set:
                continue
            norm_c = str(c).lower().strip().replace(" ", "_").replace("-", "_")
            if norm_c in ("transaction_id", "txn_id", "invoice_id", "invoice_no", "order_id", "bill_no", "bill_id", "receipt_id", "receipt_no"):
                txn_id_col = c
                break

        # 1. Date Validation & Parsing
        if "date" in df.columns:
            effective_date_format = _normalize_date_format(date_format if date_format is not None else self.date_format)
            df["date"] = df["date"].replace(r"^\s*$", np.nan, regex=True)
            missing_dates = int(df["date"].isnull().sum())
            parsed_dates = _parse_dates(df["date"], date_format=effective_date_format)
            invalid_dates = int(parsed_dates.isnull().sum() - missing_dates)
            if invalid_dates > 0 or missing_dates > 0:
                self.actions_taken.append(
                    f"Identified {missing_dates} empty dates and {invalid_dates} unparseable date values."
                )
            df["date"] = parsed_dates
        else:
            raise ValueError("Date column is not mapped or missing.")

        # 2. Product Identifier Standardization
        # If product_id is missing but product_name exists, use product_name as product_id
        if "product_id" not in df.columns and "product_name" in df.columns:
            df["product_id"] = df["product_name"]
            self.actions_taken.append("Derived product_id from product_name column.")
        elif "product_name" not in df.columns and "product_id" in df.columns:
            df["product_name"] = df["product_id"]
            self.actions_taken.append("Derived product_name from product_id column.")

        df["product_id"] = df["product_id"].astype(str).str.strip()
        df["product_name"] = df["product_name"].fillna(df["product_id"]).astype(str).str.strip()
        df.loc[df["product_name"].isin(["nan", "None", "", "null", "N/A"]), "product_name"] = df["product_id"]

        # Check missing or invalid product identifiers
        invalid_pids = df["product_id"].isin(["nan", "None", "", "null", "N/A"])
        missing_products = int(invalid_pids.sum())
        if missing_products > 0:
            self.actions_taken.append(f"Flagged {missing_products} records with blank or null product IDs.")

        # Category standardisation
        if "category" not in df.columns:
            df["category"] = "General"
            self.actions_taken.append("Assigned default category 'General' to unmapped category records.")
        else:
            df["category"] = df["category"].fillna("General").astype(str).str.strip()
            df.loc[df["category"].isin(["nan", "None", ""]), "category"] = "General"

        # 3. Numeric conversions for Quantity, Unit Price, Revenue
        if "quantity" in df.columns:
            df["quantity"] = _parse_numeric_series(df["quantity"])
        else:
            df["quantity"] = np.nan

        if "unit_price" in df.columns:
            df["unit_price"] = _parse_numeric_series(df["unit_price"])
        else:
            df["unit_price"] = np.nan

        if "revenue" in df.columns:
            df["revenue"] = _parse_numeric_series(df["revenue"])
        else:
            df["revenue"] = np.nan

        # Deduce missing quantity or revenue if possible
        # Case A: Qty is missing, but Revenue and Unit Price are present
        qty_imputed = 0
        missing_qty_mask = df["quantity"].isnull() & df["revenue"].notnull() & df["unit_price"].notnull()
        if missing_qty_mask.sum() > 0:
            valid_price = df.loc[missing_qty_mask, "unit_price"] > 0
            df.loc[missing_qty_mask & valid_price, "quantity"] = (
                df.loc[missing_qty_mask & valid_price, "revenue"] / df.loc[missing_qty_mask & valid_price, "unit_price"]
            )
            qty_imputed = int((missing_qty_mask & valid_price).sum())
            self.actions_taken.append(f"Imputed {qty_imputed} quantity values from revenue / unit_price.")

        # Case B: Revenue is missing, but Quantity and Unit Price are present
        rev_imputed = 0
        missing_rev_mask = df["revenue"].isnull() & df["quantity"].notnull() & df["unit_price"].notnull() & (df["unit_price"] >= 0)
        if missing_rev_mask.sum() > 0:
            df.loc[missing_rev_mask, "revenue"] = (
                df.loc[missing_rev_mask, "quantity"] * df.loc[missing_rev_mask, "unit_price"]
            )
            rev_imputed = int(missing_rev_mask.sum())
            self.actions_taken.append(f"Calculated {rev_imputed} revenue values from quantity * unit_price.")

        # Case C: Unit Price is missing, but Revenue and Quantity are present
        price_imputed = 0
        missing_price_mask = df["unit_price"].isnull() & df["revenue"].notnull() & df["quantity"].notnull()
        if missing_price_mask.sum() > 0:
            valid_qty = df.loc[missing_price_mask, "quantity"] != 0
            df.loc[missing_price_mask & valid_qty, "unit_price"] = (
                df.loc[missing_price_mask & valid_qty, "revenue"] / df.loc[missing_price_mask & valid_qty, "quantity"]
            ).abs()
            price_imputed = int((missing_price_mask & valid_qty).sum())
            self.actions_taken.append(f"Imputed {price_imputed} unit prices from revenue / quantity.")

        # 4. Check for duplicates
        dup_subset = ["date", "product_id", "quantity", "revenue"]
        flagged_dup_mask = pd.Series(False, index=df.index)
        if txn_id_col and txn_id_col in df.columns:
            dup_subset = [txn_id_col] + dup_subset
            duplicate_records = int(df.duplicated(subset=dup_subset).sum())
            if duplicate_records > 0:
                self.actions_taken.append(
                    f"Identified {duplicate_records} duplicate transaction rows sharing the same transaction ID (kept first occurrence)."
                )
                df = df.drop_duplicates(subset=dup_subset, keep="first")
                flagged_dup_mask = pd.Series(False, index=df.index)
        else:
            flagged_dup_mask = df.duplicated(subset=dup_subset, keep="first")
            duplicate_records = int(flagged_dup_mask.sum())
            if duplicate_records > 0:
                self.actions_taken.append(
                    f"Flagged {duplicate_records} identical row(s) without a transaction ID (retained all rows to avoid dropping separate sales)."
                )

        # 5. Check negative values
        neg_qty_mask = df["quantity"] < 0
        negative_qtys = int(neg_qty_mask.sum())

        neg_price_mask = df["unit_price"] < 0
        negative_prices = int(neg_price_mask.sum())

        if negative_qtys > 0:
            if allow_returns:
                self.actions_taken.append(
                    f"Retained {negative_qtys} negative quantities as documented customer returns/refunds. "
                    "These will appropriately offset net demand during daily aggregation."
                )
            else:
                self.actions_taken.append(f"Flagged {negative_qtys} negative quantities for exclusion.")

        if negative_prices > 0:
            self.actions_taken.append(f"Flagged {negative_prices} negative price records as invalid.")

        # 6. Filtering & Inclusion/Exclusion Decisions
        # Required valid date and valid product_id
        valid_date_mask = df["date"].notnull()
        valid_prod_mask = ~df["product_id"].isin(["nan", "None", "", "null", "N/A"])
        valid_qty_mask = df["quantity"].notnull() & np.isfinite(df["quantity"])
        valid_price_mask = df["unit_price"].isnull() | (np.isfinite(df["unit_price"]) & (df["unit_price"] >= 0))
        valid_rev_mask = df["revenue"].isnull() | np.isfinite(df["revenue"])

        accepted_mask = valid_date_mask & valid_prod_mask & valid_qty_mask & valid_price_mask & valid_rev_mask
        if not allow_returns:
            accepted_mask = accepted_mask & (~neg_qty_mask)

        flagged_mask = (~accepted_mask) | (neg_qty_mask & allow_returns) | flagged_dup_mask
        flagged_count = int(flagged_mask.sum())
        excluded_count = int((~accepted_mask).sum())

        cleaned_df = df[accepted_mask].copy()

        # Ensure unit price is non-null default 0.0 if still missing
        cleaned_df["unit_price"] = cleaned_df["unit_price"].fillna(0.0)
        # Ensure revenue is calculated
        cleaned_df["revenue"] = cleaned_df["revenue"].fillna(cleaned_df["quantity"] * cleaned_df["unit_price"])

        accepted_count = len(cleaned_df)

        self.quality_report = {
            "initial_rows": initial_count,
            "accepted_rows": accepted_count,
            "flagged_rows": flagged_count,
            "excluded_rows": excluded_count,
            "missing_dates": int(missing_dates),
            "invalid_dates": int(invalid_dates),
            "missing_products": int(missing_products),
            "duplicate_records": int(duplicate_records),
            "negative_quantities": int(negative_qtys),
            "negative_prices": int(negative_prices),
            "imputed_quantities": int(qty_imputed),
            "imputed_revenues": int(rev_imputed),
            "imputed_prices": int(price_imputed),
            "returns_policy": "Retained as Net Returns" if allow_returns else "Excluded",
            "cleaning_actions": self.actions_taken
        }

        return cleaned_df, self.quality_report

    def clean_inventory_data(
        self,
        raw_df: pd.DataFrame
    ) -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """Clean uploaded inventory snapshot data."""
        df = raw_df.copy()
        initial_count = len(df)
        actions = []

        standard_cols_map = {}
        for std_key, orig_col in self.mapping.items():
            if orig_col and orig_col in df.columns:
                if std_key in df.columns and orig_col != std_key:
                    df = df.drop(columns=[std_key])
                standard_cols_map[orig_col] = std_key
        df = df.rename(columns=standard_cols_map)

        if "product_id" not in df.columns and "product_name" in df.columns:
            df["product_id"] = df["product_name"]
        elif "product_name" not in df.columns and "product_id" in df.columns:
            df["product_name"] = df["product_id"]

        df["product_id"] = df["product_id"].astype(str).str.strip()
        df["product_name"] = df["product_name"].fillna(df["product_id"]).astype(str).str.strip()
        df.loc[df["product_name"].isin(["nan", "None", "", "null", "N/A"]), "product_name"] = df["product_id"]

        if "category" not in df.columns:
            df["category"] = "General"
        else:
            df["category"] = df["category"].fillna("General").astype(str).str.strip()
            df.loc[df["category"].isin(["nan", "None", "", "null", "N/A"]), "category"] = "General"

        # Numerics (sanitize inf/-inf and NaN, accept commas and currency prefixes)
        def _clean_num(series, fill_val, lower=None):
            s = _parse_numeric_series(series).replace([np.inf, -np.inf], np.nan).fillna(fill_val)
            if lower is not None:
                s = s.clip(lower=lower)
            return s

        if "stock" in df.columns:
            df["stock"] = _clean_num(df["stock"], 0.0)
        else:
            df["stock"] = 0.0

        if "on_order" in df.columns:
            df["on_order"] = _clean_num(df["on_order"], 0.0, lower=0.0)
        else:
            df["on_order"] = 0.0

        if "lead_time" in df.columns:
            df["lead_time"] = _clean_num(df["lead_time"], 7.0, lower=1.0).astype(int)
        else:
            df["lead_time"] = 7

        if "min_order_qty" in df.columns:
            df["min_order_qty"] = _clean_num(df["min_order_qty"], 1.0, lower=1.0)
        else:
            df["min_order_qty"] = 1.0

        if "case_pack" in df.columns:
            df["case_pack"] = _clean_num(df["case_pack"], 1.0, lower=1.0)
        else:
            df["case_pack"] = 1.0

        # Flag negative stock
        neg_stock = int((df["stock"] < 0).sum())
        if neg_stock > 0:
            actions.append(f"Reset {neg_stock} negative stock values to 0.")
            df.loc[df["stock"] < 0, "stock"] = 0.0

        valid_mask = ~df["product_id"].isin(["nan", "None", "", "null", "N/A"])
        cleaned_df = df[valid_mask].copy()

        report = {
            "initial_rows": initial_count,
            "accepted_rows": len(cleaned_df),
            "flagged_rows": neg_stock,
            "excluded_rows": initial_count - len(cleaned_df),
            "negative_stock_fixed": neg_stock,
            "actions": actions,
            "cleaning_actions": actions if actions else ["All inventory snapshot records validated."]
        }

        return cleaned_df, report
