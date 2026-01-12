"""
Profitability Processing Logic
Adapted from your Jupyter notebook
"""

import pandas as pd
import numpy as np
import os
from pathlib import Path


def classify(df_name):
    """Classify dataset type based on filename"""
    name = df_name.lower()
    if "invoice" in name:
        return "invoice"
    elif "bill" in name:
        return "bill"
    elif "credit_note" in name or ("credit" in name and "vendor" not in name):
        return "credit_note"
    elif "vendor" in name or "vendor_credit" in name:
        return "vendor_credit"
    else:
        return "unknown"
        
def filter_invoice(df):
    """Filter invoices - exclude Sustainability and keep valid Bill Status only"""
    required_cols = {"Account", "Invoice Status"}
    missing = required_cols - set(df.columns)
    if missing:
        print(f"⚠ Invoice file missing columns {missing}, skipping filter.")
        return df
    valid_statuses = {
        "Open",
        "Closed",
        "PartiallyPaid",
        "Overdue",
        "Paid"
    }
    return df[
        (~df["Account"].str.contains("Sustainability", case=False, na=False)) &
        (df["Invoice Status"].isin(valid_statuses))
    ]


def filter_bill(df):
    """Filter bills - keep only Marketplace Purchases / Logistics and valid Bill Status"""
    required_cols = {"Account", "Bill Status"}
    missing = required_cols - set(df.columns)
    if missing:
        print(f"⚠ Bill file missing columns {missing}, skipping filter.")
        return df
    keep_keywords = ("Marketplace Purchases", "Marketplace Logistics")
    valid_statuses = {
        "Open",
        "Closed",
        "PartiallyPaid",
        "Overdue",
        "Paid"
    }
    return df[
        df["Account"].str.startswith(keep_keywords, na=False) &
        df["Bill Status"].isin(valid_statuses)
    ]

def cn_provision(row):
    """Calculate CN provision based on material type"""
    mat = str(row["Material-Short Form"]).lower()
    if "metal" in mat:
        return 0.0455 * row["Amount"]
    elif "plastic" in mat:
        return 0.025 * row["Amount"]
    else:
        return 0


def fiscal_quarter(date):
    """Calculate fiscal quarter (Apr-Mar)"""
    if pd.isna(date):
        return pd.NA
    month = date.month
    if month >= 4:
        q = (month - 4)//3 + 1
    else:
        q = ((month + 12) - 4)//3 + 1
    return f"Q{q}"


def week_number(date):
    """Calculate week number in fiscal year"""
    if pd.isna(date):
        return pd.NA
    fy_start = pd.Timestamp(year=date.year if date.month>=4 else date.year-1, month=4, day=1)
    return int(((date - fy_start).days)//7 + 1)


def margin_bucket(x):
    """Categorize margin percentage"""
    if x < 0.01:
        return "<1%"
    elif x <= 0.02:
        return "1%-2%"
    else:
        return ">2%"


def load_datasets(historical_dir, current_dir):
    """Load and combine historical (Part1) and current (Part2) datasets"""
    
    print("\n📂 Loading historical Apr-Sep data...")
    batch1_data = {}
    for filename in os.listdir(historical_dir):
        if filename.endswith(('.xlsx', '.xls', '.csv')):
            filepath = os.path.join(historical_dir, filename)
            
            # Clean filename for key
            cleaned_name = filename.split("(")[0].strip().split(".")[0]
            final_key = f"{cleaned_name}_part1"
            
            # Load file
            try:
                if filename.endswith('.csv'):
                    df = pd.read_csv(filepath)
                else:
                    df = pd.read_excel(filepath)
                batch1_data[final_key] = df
                print(f"✓ Loaded: {filename} → {final_key} ({df.shape[0]} rows)")
            except Exception as e:
                print(f"❌ Failed to load {filename}: {e}")
    
    print("\n📂 Loading Oct-Current data...")
    batch2_data = {}
    no_dns_df = None
    
    for filename in os.listdir(current_dir):
        if filename.endswith(('.xlsx', '.xls', '.csv')):
            filepath = os.path.join(current_dir, filename)
            
            # Load file
            try:
                if filename.endswith('.csv'):
                    df = pd.read_csv(filepath)
                else:
                    df = pd.read_excel(filepath)
                
                # Check if NO_DNs file
                if "no_dns" in filename.lower():
                    no_dns_df = df
                    print(f"📌 Special File → NO_DNs loaded ({df.shape[0]} rows)")
                else:
                    cleaned_name = filename.split("(")[0].strip().split(".")[0]
                    final_key = f"{cleaned_name}_part2"
                    batch2_data[final_key] = df
                    print(f"✓ Loaded: {filename} → {final_key} ({df.shape[0]} rows)")
            except Exception as e:
                print(f"❌ Failed to load {filename}: {e}")
    
    # Categorize and merge datasets
    print("\n📗 Combining datasets...")
    master = {
        "invoice": [],
        "bill": [],
        "credit_note": [],
        "vendor_credit": []
    }
    
    for batch in [batch1_data, batch2_data]:
        for name, df in batch.items():
            category = classify(name)
            if category != "unknown":
                master[category].append(df)
                print(f"📌 Categorized: {name} → {category} ({df.shape[0]} rows)")
    
    # Merge datasets
    combined = {}
    for key in master.keys():
        if len(master[key]) > 0:
            merged_df = pd.concat(master[key], ignore_index=True).reindex(
                columns=sorted(set().union(*[df.columns for df in master[key]]))
            )
            combined[key] = merged_df
            print(f"✓ {key.title()} merged → {merged_df.shape[0]} rows | {merged_df.shape[1]} columns")
        else:
            print(f"⚠️ No files found for: {key}")
    
    return combined, no_dns_df


def apply_filters(combined):
    """Apply business filtering rules"""
    print("\n🧹 Applying business filters...")
    
    for key in combined:
        original_rows = combined[key].shape[0]
        
        if key == "invoice":
            combined[key] = filter_invoice(combined[key])
        elif key == "bill":
            combined[key] = filter_bill(combined[key])
        
        filtered_rows = combined[key].shape[0]
        print(f"✓ {key} filtered → {filtered_rows} rows (removed {original_rows - filtered_rows})")
    
    return combined

# Filtering for CN & DN
def deduplicate_cn_dn(combined):
    """Filter & remove duplicate entries in CN & DN"""
    print("\n🧽 Filtering & removing duplicate entries in CN & DN...")
    valid_statuses = {
        "Open",
        "Closed",
        "PartiallyPaid",
        "Overdue",
        "Paid"
    }
    # Vendor Credit (Debit Notes)
    if "vendor_credit" in combined:
        vc_df = combined["vendor_credit"]

        if "Vendor Credit Status" in vc_df.columns:
            vc_df = vc_df[vc_df["Vendor Credit Status"].isin(valid_statuses)]
            print(f"✓ Vendor Credit (DN) filtered → {vc_df.shape[0]} rows")
        combined["vendor_credit"] = vc_df
    # Credit Notes
    if "credit_note" in combined:
        cn_df = combined["credit_note"]

        if "Credit Note Status" in cn_df.columns:
            cn_df = cn_df[cn_df["Credit Note Status"].isin(valid_statuses)]
            print(f"✓ Credit Notes (CN) filtered → {cn_df.shape[0]} rows")
        combined["credit_note"] = cn_df

    return combined

def build_profitability_from_bills(combined):
    """Build initial profitability dataframe from bills"""
    print("\n🔨 Building profitability dataframe from bills...")
    
    bill_df = combined["bill"].copy()
    bill_filtered = bill_df[
        bill_df["Account"].str.startswith("Marketplace Purchases", na=False)
    ].copy()
    print(f"📌 Bills selected for profitability: {bill_filtered.shape[0]} rows")
    
    # Create merge key
    bill_filtered["merge_key"] = (
        bill_filtered["CF.SO Number"].astype(str).str.strip() + "_" +
        bill_filtered["Item Name"].astype(str).str.strip() + "_" +
        bill_filtered["Bill Number"].astype(str).str.strip()+ "_" +
        bill_filtered["Quantity"].astype(str).str.strip()
    )
    
    # Aggregation logic
    aggregation_logic = {
        "Quantity": "sum",
        "CF.SO Number": "first",
        "Rate": "first",
        "Item Total": "sum" if "Item Total" in bill_filtered.columns else "first",
        "SubTotal": "sum" if "SubTotal" in bill_filtered.columns else "first",
        "Bill Date": "first",
        "Vendor Name": "first",
        "GST Identification Number (GSTIN)": "first",
        "Bill Number": "first",
        "CF.Supplier Invoice Date": "first",
        "CF.Purchase": "first",
        "CF.Voucher Date": "first",
        "Source of Supply": "first",
        "CF.Vehicle No": "first",
        "Item Name": "first",
        "Branch Name": "first"
    }
    
    bill_grouped = bill_filtered.groupby("merge_key", as_index=False).agg(aggregation_logic)
    print(f"📦 After aggregation: {bill_grouped.shape[0]} unique billing rows")
    
    # Recreate merge key without Bill Number for profitability
    bill_grouped["merge_key"] = (
        bill_filtered["CF.SO Number"].astype(str).str.strip() + "_" +
        bill_filtered["Item Name"].astype(str).str.strip()
    )

    # Map bill columns to profitability format
    mapping = {
        "Date": "Bill Date",
        "Shipment ID": "CF.SO Number",
        "Supplier Name": "Vendor Name",
        "GST Reg No.": "GST Identification Number (GSTIN)",
        "Vendor Invoice No.": "Bill Number",
        "Vendor Invoice Date": "CF.Supplier Invoice Date",
        "P V No.": "CF.Purchase",
        "P V Date": "CF.Voucher Date",
        "State (Origin)": "Source of Supply",
        "Vehicle No.": "CF.Vehicle No",
        "Material": "Item Name",
        "Qty (Kg)": "Quantity",
        "Price/Kg": "Rate",
        "Bill Branch": "Branch Name"
    }
    
    profitability_df = pd.DataFrame({
        final_col: bill_grouped[source_col] if source_col in bill_grouped.columns else None
        for final_col, source_col in mapping.items()
    })
    
    # Compute Purchase Price
    profitability_df["Purchase Price"] = (
        profitability_df["Qty (Kg)"].fillna(0) * profitability_df["Price/Kg"].fillna(0)
    )
    
    # Keep merge_key
    profitability_df["merge_key"] = bill_grouped["merge_key"]
    
    print(f"✅ Profitability dataframe created: {profitability_df.shape}")
    return profitability_df


def add_logistics_data(profitability_df, combined):
    """Add logistics data to profitability"""
    print("\n🚚 Adding logistics data...")
    
    logistics_df = combined["bill"].copy()
    logistics_filtered = logistics_df[
        logistics_df["Account"].str.startswith("Marketplace Logistics", na=False)
    ].copy()
    print(f"📌 Marketplace Logistics rows: {logistics_filtered.shape[0]}")
    
    # Create merge key
    logistics_filtered["merge_key"] = logistics_filtered["CF.SO Number"].astype(str).str.strip()
    logistics_unique = logistics_filtered.drop_duplicates(subset="merge_key", keep="first").copy()
    
    # Map logistics fields
    logistics_mapping = {
        "Transporter Name": "Vendor Name",
        "LR NO/BILL NO": "Bill Number",
        "J V No.": "CF.Purchase",
        "JV Date": "CF.Voucher Date",
        "Logistics cost": "SubTotal"
    }
    
    logistics_temp = pd.DataFrame()
    logistics_temp["merge_key"] = logistics_unique["merge_key"]
    
    for final_col, source_col in logistics_mapping.items():
        logistics_temp[final_col] = (
            logistics_unique[source_col] if source_col in logistics_unique.columns else None
        )
    
    # Prepare merge key in profitability
    profitability_df["merge_key"] = profitability_df["Shipment ID"].astype(str).str.strip()
    
    # Merge logistics info
    profitability_df = profitability_df.merge(
        logistics_temp,
        on="merge_key",
        how="left",
        suffixes=("", "_log")
    )
    
    # Update blanks
    for col in logistics_mapping.keys():
        if col in profitability_df.columns and f"{col}_log" in profitability_df.columns:
            mask = profitability_df[col].isna() | (profitability_df[col].astype(str).str.strip() == "")
            profitability_df.loc[mask, col] = profitability_df.loc[mask, f"{col}_log"]
    
    # Cleanup
    drop_cols = [c for c in profitability_df.columns if c.endswith("_log")] + ["merge_key"]
    profitability_df.drop(columns=drop_cols, inplace=True, errors="ignore")
    
    print(f"✅ Logistics info merged: {profitability_df.shape}")
    return profitability_df

def add_invoice_data(profitability_df, combined):
    """Optimized version - 10-50x faster by vectorizing the expansion logic"""
    print("\n📄 Adding invoice data (resell-aware, OPTIMIZED)...")

    invoice_df = combined.get("invoice", pd.DataFrame()).copy()
    print(f"📌 Invoices available: {invoice_df.shape[0]} rows")

    if invoice_df.empty:
        return profitability_df, invoice_df

    # Standardize columns
    invoice_df.columns = invoice_df.columns.str.strip()
    profitability_df.columns = profitability_df.columns.str.strip()

    # Base merge keys
    invoice_df["merge_key"] = (
        invoice_df["CF.SO Number"].astype(str).str.strip() + "_" +
        invoice_df["Item Name"].astype(str).str.strip()
    )

    profitability_df["merge_key"] = (
        profitability_df["Shipment ID"].astype(str).str.strip() + "_" +
        profitability_df["Material"].astype(str).str.strip()
    )

    # Sort invoices by date
    invoice_df["Invoice Date"] = pd.to_datetime(
        invoice_df["Invoice Date"], errors="coerce"
    )
    invoice_df = invoice_df.sort_values(
        by=["merge_key", "Invoice Date"],
        ascending=[True, True]
    )

    # Create ordered row index per merge key
    invoice_df["_row_idx"] = (
        invoice_df.groupby("merge_key").cumcount().add(1).astype(str)
    )
    invoice_df["super_merge_key"] = (
        invoice_df["merge_key"] + "_" + invoice_df["_row_idx"]
    )

    # Count /INV invoices
    invoice_counts = (
        invoice_df[
            invoice_df["Invoice Number"]
            .astype(str)
            .str.contains("/INV", case=False, na=False)
        ]
        .groupby("merge_key")["Invoice Number"]
        .nunique()
        .to_dict()
    )
    
    print(f"📊 Invoice distribution (only /INV):")
    print(f"   - Single invoice: {sum(1 for v in invoice_counts.values() if v == 1)}")
    print(f"   - Multiple invoices (resells): {sum(1 for v in invoice_counts.values() if v > 1)}")

    # ============================================================
    # VECTORIZED EXPANSION LOGIC (THE KEY OPTIMIZATION)
    # ============================================================
    
    # Count rows per merge_key for both dataframes
    bill_counts = profitability_df.groupby("merge_key").size()
    invoice_row_counts = invoice_df.groupby("merge_key").size()
    
    # Add row indices within each merge_key group
    profitability_df["_bill_row_idx"] = (
        profitability_df.groupby("merge_key").cumcount() + 1
    )
    
    # Map counts to each row
    profitability_df["_bill_count"] = profitability_df["merge_key"].map(bill_counts)
    profitability_df["_invoice_count"] = profitability_df["merge_key"].map(invoice_row_counts).fillna(1).astype(int)
    profitability_df["_required_rows"] = profitability_df[["_bill_count", "_invoice_count"]].max(axis=1)
    
    # Generate all required super_merge_keys vectorially
    def generate_super_keys(row):
        """Generate super merge keys for this bill row"""
        base_key = row["merge_key"]
        bill_idx = row["_bill_row_idx"]
        bill_count = row["_bill_count"]
        required = row["_required_rows"]
        
        # Generate indices: bill_idx, bill_idx+bill_count, bill_idx+2*bill_count, ...
        indices = range(bill_idx, required + 1, bill_count)
        return [f"{base_key}_{i}" for i in indices]
    
    # Apply vectorially
    profitability_df["_super_keys"] = profitability_df.apply(generate_super_keys, axis=1)
    
    # Explode to create multiple rows
    profitability_expanded = profitability_df.explode("_super_keys").copy()
    profitability_expanded["super_merge_key"] = profitability_expanded["_super_keys"]
    profitability_expanded["Resell Line No"] = 0  # technical only
    
    # Cleanup temporary columns
    profitability_expanded.drop(
        columns=["_bill_row_idx", "_bill_count", "_invoice_count", "_required_rows", "_super_keys"],
        inplace=True
    )
    
    print(f"📈 Profitability rows: {profitability_df.shape[0]} → {profitability_expanded.shape[0]}")
    print(f"   - Rows added (resells): {profitability_expanded.shape[0] - profitability_df.shape[0]}")

    # Rename invoice columns
    invoice_rename_mapping = {
        "CF.Estimated Logistics Cost": "Logistics Provision",
        "Invoice Date": "Inv. Date",
        "Invoice Number": "Inv. No.",
        "Customer ID": "Customer ID",
        "Customer Name": "Buyer Name",
        "GST Identification Number (GSTIN)": "Buyer GST Number",
        "CF.Dispatch From": "Location (Origin)",
        "Shipping City": "Location (Destination)",
        "Shipping State": "State (Destination)",
        "Quantity": "Qty(Kg)",
        "Item Price": "Rate/Kg"
    }

    invoice_clean = invoice_df[
        list(invoice_rename_mapping.keys()) + ["super_merge_key"]
    ].copy()
    invoice_clean.rename(columns=invoice_rename_mapping, inplace=True)

    # Merge using super merge key
    profitability_df = profitability_expanded.merge(
        invoice_clean,
        on="super_merge_key",
        how="left",
        suffixes=("", "_inv")
    )
    
    # Logistics Provision logic
    provision_col = "Logistics Provision"
    actual_col = "Logistics cost"

    if provision_col in profitability_df.columns:
        profitability_df[provision_col] = pd.to_numeric(
            profitability_df[provision_col], errors="coerce"
        ).fillna(0)
        
        profitability_df[actual_col] = pd.to_numeric(
            profitability_df.get(actual_col, 0), errors="coerce"
        ).fillna(0)

        shipments_with_real_logistics = (
            profitability_df.groupby("Shipment ID")[actual_col].transform("max") > 0
        )

        profitability_df.loc[shipments_with_real_logistics, provision_col] = 0

        profitability_df[provision_col] = (
            profitability_df
            .groupby("Shipment ID")[provision_col]
            .transform(lambda x: x.iloc[0] / len(x) if pd.notna(x.iloc[0]) and x.iloc[0] != 0 else 0)
        )

    # ---------------- Actual Resell Marking ----------------
    inv_col = "Inv. No."

    profitability_df["Actual Resell Line No"] = 0
    profitability_df["Excess QTY"] = 0  # NEW COLUMN

    # Identify real invoices (/INV)
    profitability_df["_is_real_invoice"] = (
        profitability_df[inv_col]
        .astype(str)
        .str.contains("/INV", case=False, na=False)
    )

    # Identify DN invoices (/DN)
    profitability_df["_is_dn_invoice"] = (
        profitability_df[inv_col]
        .astype(str)
        .str.contains("/DN", case=False, na=False)
    )

    # ---------------- Excess QTY marking ----------------
    # Any shipment having at least one DN → mark all its lines
    shipment_has_dn = (
        profitability_df.groupby("Shipment ID")["_is_dn_invoice"]
        .any()
    )

    profitability_df["Excess QTY"] = (
        profitability_df["Shipment ID"]
        .map(shipment_has_dn)
        .fillna(False)
        .astype(int)
    )

    # ---------------- Resell line numbering ----------------
    # Count UNIQUE real invoice numbers per shipment
    shipment_inv_counts = (
        profitability_df[profitability_df["_is_real_invoice"]]
        .groupby("Shipment ID")[inv_col]
        .nunique()
    )

    # Map counts back
    profitability_df["_inv_count_per_shipment"] = (
        profitability_df["Shipment ID"]
        .map(shipment_inv_counts)
        .fillna(0)
    )

    # Apply numbering ONLY if shipment has >1 unique invoice
    mask = (
        profitability_df["_is_real_invoice"] &
        (profitability_df["_inv_count_per_shipment"] > 1)
    )

    profitability_df.loc[mask, "Actual Resell Line No"] = (
        profitability_df.loc[mask]
        .groupby("Shipment ID")
        .cumcount()
        .add(1)
    )

    # ---------------- Cleanup ----------------
    profitability_df.drop(
        columns=[
            "_is_real_invoice",
            "_is_dn_invoice",
            "_inv_count_per_shipment"
        ],
        inplace=True
    )
    
    # Append missing invoice-only rows
    expanded_keys = set(profitability_expanded["super_merge_key"].dropna())
    missing_invoice_rows = invoice_clean[
        ~invoice_clean["super_merge_key"].isin(expanded_keys)
    ].copy()

    if not missing_invoice_rows.empty:
        print(f"➕ Appending {missing_invoice_rows.shape[0]} invoice-only rows")

        # Vectorized key parsing
        missing_invoice_rows[["Shipment ID", "Material"]] = (
            missing_invoice_rows["super_merge_key"]
            .str.rsplit("_", n=1, expand=True)[0]
            .str.split("_", n=1, expand=True)
        )

        missing_invoice_rows["Resell Line No"] = (
            missing_invoice_rows["super_merge_key"]
            .str.rsplit("_", n=1, expand=True)[1]
            .astype(int)
        )

        # ✅ Set Date from Invoice Date
        missing_invoice_rows["Date"] = pd.to_datetime(
            missing_invoice_rows["Inv. Date"],
            errors="coerce"
        )

        # Add missing columns with 0
        for col in profitability_df.columns:
            if col not in missing_invoice_rows.columns:
                missing_invoice_rows[col] = 0

        profitability_df = pd.concat(
            [profitability_df, missing_invoice_rows],
            ignore_index=True
        )

    # Cleanup
    profitability_df.drop(
        columns=["merge_key", "super_merge_key"],
        inplace=True,
        errors="ignore"
    )

    print(f"✅ Invoice info merged (resell-safe): {profitability_df.shape}")
    
    # Show resell statistics
    resell_counts = profitability_df["Resell Line No"].value_counts().sort_index()
    print(f"📊 Final resell distribution:")
    print(f"   - Original sales (0): {resell_counts.get(0, 0)}")
    for i in range(1, min(6, resell_counts.index.max() + 1 if len(resell_counts) > 0 else 1)):
        if i in resell_counts.index:
            print(f"   - Resell line {i}: {resell_counts.get(i, 0)}")
    
    return profitability_df, invoice_df

def add_cn_dn_data(profitability_df, combined):
    """Add CN and DN data with buyer-aware CN logic"""

    print("\n📋 Adding CNs and DNs (Reference + Buyer aware)...")

    dn_df = combined.get("vendor_credit", pd.DataFrame()).copy()
    cn_df = combined.get("credit_note", pd.DataFrame()).copy()

    # -----------------------------
    # Debit Notes (SubTotal handeling for IGST/TDS)
    # -----------------------------
    def normalize_dn_subtotal(dn_df: pd.DataFrame) -> pd.DataFrame:
        """
        Normalize SubTotal per Vendor Credit Number by reversing GST and TDS effects.

        TAX REVERSAL:
        - IGST                           -> /1.18
        - CGST only                      -> /1.09
        - SGST only                      -> /1.09
        - CGST + SGST                    -> /1.18

        TDS REVERSAL:
        - IGST TDS (2%)                  -> /0.98
        - CGST TDS (1%)                  -> /0.99
        - SGST TDS (1%)                  -> /0.99
        - CGST + SGST TDS (2%)           -> /0.98
        """

        df = dn_df.copy()
        # ---------------- Normalize Account text ----------------
        df["_acct"] = df["Account"].astype(str).str.lower().str.strip()
        # ---------------- Detect tax / TDS presence ----------------
        flags = (
            df.groupby("Vendor Credit Number")["_acct"]
            .agg(
                has_igst=lambda x: x.str.contains("input igst suspense account").any(),
                has_cgst=lambda x: x.str.contains("input cgst suspense account").any(),
                has_sgst=lambda x: x.str.contains("input sgst suspense account").any(),
                has_igst_tds=lambda x: x.str.contains("igst tds payable").any(),
                has_cgst_tds=lambda x: x.str.contains("cgst tds payable").any(),
                has_sgst_tds=lambda x: x.str.contains("sgst tds payable").any(),
            )
            .reset_index()
        )

        # ---------------- Safety checks (important) ----------------
        invalid_tax = flags["has_igst"] & (flags["has_cgst"] | flags["has_sgst"])
        if invalid_tax.any():
            raise ValueError(
                "Invalid Vendor Credit detected: IGST and CGST/SGST present together"
            )

        # ---------------- TAX factor ----------------
        flags["tax_factor"] = np.select(
            [
                flags["has_igst"],
                flags["has_cgst"] & flags["has_sgst"],
                flags["has_cgst"],
                flags["has_sgst"],
            ],
            [
                1.18,  # IGST
                1.18,  # CGST + SGST
                1.09,  # CGST only
                1.09,  # SGST only
            ],
            default=1.0
        )

        # ---------------- TDS factor ----------------
        flags["tds_factor"] = np.select(
            [
                flags["has_igst_tds"],
                flags["has_cgst_tds"] & flags["has_sgst_tds"],
                flags["has_cgst_tds"],
                flags["has_sgst_tds"],
            ],
            [
                0.98,  # IGST TDS (2%)
                0.98,  # CGST + SGST TDS (2%)
                0.99,  # CGST TDS (1%)
                0.99,  # SGST TDS (1%)
            ],
            default=1.0
        )

        # ---------------- Combine factors ----------------
        flags["final_factor"] = flags["tax_factor"] * flags["tds_factor"]

        # ---------------- Merge & adjust ----------------
        df = df.merge(
            flags[["Vendor Credit Number", "final_factor"]],
            on="Vendor Credit Number",
            how="left"
        )

        df["SubTotal"] = df["SubTotal"].astype(float) / df["final_factor"]

        # ---------------- Cleanup ----------------
        df.drop(columns=["_acct", "final_factor"], inplace=True)

        return df


    dn_df = normalize_dn_subtotal(dn_df)


    # -----------------------------
    # Debit Notes (UNCHANGED)
    # -----------------------------
    dn_purchases = dn_df[
        dn_df["Account"].str.startswith("Marketplace Purchases", na=False)
    ].copy()
    
    if "Vendor Credit Number" in dn_purchases.columns:
            before = dn_purchases.shape[0]
            dn_purchases = dn_purchases.drop_duplicates(
                subset=["Vendor Credit Number"], keep="first"
            )
            after = dn_purchases.shape[0]
            print(f"✓ DN Purchases deduplicated: {after} rows (removed {before-after})")

    dn_logistics = dn_df[
        dn_df["Account"].str.startswith("Marketplace Logistics", na=False)
    ].copy()

    print(f"📌 Marketplace Purchases DNs: {dn_purchases.shape[0]}")
    print(f"📌 Marketplace Logistics DNs: {dn_logistics.shape[0]}")
    print(f"📌 CNs: {cn_df.shape[0]}")

    # ---- Purchase DN details (first 2 per shipment) ----
    dn_sorted = dn_purchases.sort_values(["Reference#", "Vendor Credit Date"])
    dn_first2 = dn_sorted.groupby("Reference#", group_keys=False).head(2)

    dn_pivot = (
        dn_first2
        .groupby("Reference#", as_index=False)
        .agg(
            **{
                "Debit Note No.": ("Vendor Credit Number", "first"),
                "Debit Note Date.": ("Vendor Credit Date", "first"),
                "Debit Note No. 2": ("Vendor Credit Number", lambda x: x.iloc[1] if len(x) > 1 else None),
                "Debit Note Date. 2": ("Vendor Credit Date", lambda x: x.iloc[1] if len(x) > 1 else None),
            }
        )
    )

    dn_actual = (
        dn_purchases
        .groupby("Reference#", as_index=False)["SubTotal"]
        .sum()
        .assign(**{"Actual DN": lambda df: df["SubTotal"]})
        .drop(columns=["SubTotal"])
    )
    
    dn_logistics_sum = (
        dn_logistics
        .groupby("Reference#", as_index=False)["SubTotal"]
        .sum()
        .assign(**{"Debit note on logistic cost": lambda df: df["SubTotal"]})
        .drop(columns=["SubTotal"])
    )
    
    # -----------------------------
    # Credit Notes (Buyer aware)
    # -----------------------------
    cn_df = cn_df[
        cn_df["Account"].str.startswith("Marketplace Sales", na=False)
    ].copy()
    
    if "Credit Note Number" in cn_df.columns:
            before = cn_df.shape[0]
            cn_df = cn_df.drop_duplicates(
                subset=["Credit Note Number"], keep="first"
            )
            after = cn_df.shape[0]
            print(f"✓ Credit Notes (CN) deduplicated: {after} rows (removed {before-after})")

    cn_df["Reference#"] = cn_df["Reference#"].astype(str).str.strip()
    cn_df["Customer Name"] = cn_df["Customer Name"].astype(str).str.strip()

    cn_sorted = cn_df.sort_values(["Reference#", "Customer Name", "Credit Note Date"])
    cn_first2 = cn_sorted.groupby(
        ["Reference#", "Customer Name"], group_keys=False
    ).head(2)

    cn_pivot = (
        cn_first2
        .groupby(["Reference#", "Customer Name"], as_index=False)
        .agg(
            **{
                "Credit Note No:1": ("Credit Note Number", "first"),
                "CN Date. No:1": ("Credit Note Date", "first"),
                "Credit Note No:2": ("Credit Note Number", lambda x: x.iloc[1] if len(x) > 1 else None),
                "CN Date. No:2": ("Credit Note Date", lambda x: x.iloc[1] if len(x) > 1 else None),
                "Actual Credit Note": ("SubTotal", "sum"),
                "CN QTY"  : ("Quantity", "max")
            }
        )
    )
    
    # -----------------------------
    # Standardize profitability keys
    # -----------------------------
    profitability_df["Shipment ID"] = profitability_df["Shipment ID"].astype(str).str.strip()
    profitability_df["Buyer Name"] = profitability_df["Buyer Name"].astype(str).str.strip()

    # -----------------------------
    # Rename Reference# → Shipment ID
    # -----------------------------
    def clean_ref(df):
        df = df.copy()
        df.rename(columns={"Reference#": "Shipment ID"}, inplace=True)
        return df

    dn_pivot = clean_ref(dn_pivot)
    dn_actual = clean_ref(dn_actual)
    dn_logistics_sum = clean_ref(dn_logistics_sum)

    cn_pivot = cn_pivot.rename(
        columns={"Customer Name": "Buyer Name", "Reference#": "Shipment ID"}
    )

    # -----------------------------
    # FIRST ROW FLAGS
    # -----------------------------
    profitability_df["_is_first_row_shipment"] = (
        profitability_df.groupby("Shipment ID").cumcount() == 0
    )

    profitability_df["_is_first_row_buyer"] = (
        profitability_df.groupby(["Shipment ID", "Buyer Name"]).cumcount() == 0
    )
    
    # -----------------------------
    # Merge DN (Shipment only)
    # -----------------------------
    for df_to_merge in [dn_pivot, dn_actual, dn_logistics_sum]:
        if df_to_merge is not None and not df_to_merge.empty:
            profitability_df = profitability_df.merge(
                df_to_merge,
                on="Shipment ID",
                how="left"
            )
    
    # -----------------------------
    # Merge CN (Shipment + Buyer)
    # -----------------------------
    if not cn_pivot.empty:
        profitability_df = profitability_df.merge(
            cn_pivot,
            on=["Shipment ID", "Buyer Name"],
            how="left"
        )
    
    # -----------------------------
    # Zero-out logic
    # -----------------------------
    dn_numeric_cols = [
        "Actual DN",
        "Debit note on logistic cost",
        "Logistics cost",
        "Logistics Provision"
    ]

    dn_date_cols = [
        "Debit Note Date.",
        "Debit Note Date. 2",
        "JV Date"
    ]

    dn_text_cols = [
        "Debit Note No.",
        "Debit Note No. 2",
        "Transporter Name",
        "LR NO/BILL NO",
        "J V No."
    ]

    cn_numeric_cols = [
        "Actual Credit Note"
    ]

    cn_date_cols = [
        "CN Date. No:1",
        "CN Date. No:2"
    ]

    cn_text_cols = [
        "Credit Note No:1",
        "Credit Note No:2"
    ]

    # DN — shipment-level first row
    for col in dn_numeric_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_shipment"], col] = 0.1

    for col in dn_date_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_shipment"], col] = pd.NaT

    for col in dn_text_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_shipment"], col] = None

    # CN — buyer-level first row
    for col in cn_numeric_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_buyer"], col] = 0.1

    for col in cn_date_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_buyer"], col] = pd.NaT

    for col in cn_text_cols:
        if col in profitability_df.columns:
            profitability_df.loc[~profitability_df["_is_first_row_buyer"], col] = None

    # -----------------------------
    # Cleanup
    # -----------------------------
    profitability_df.drop(
        columns=["_is_first_row_shipment", "_is_first_row_buyer"],
        inplace=True,
        errors="ignore"
    )
    
    for col in ["Actual DN", "Debit note on logistic cost", "Actual Credit Note"]:
        if col in profitability_df.columns:
            profitability_df[col] = (
                pd.to_numeric(profitability_df[col], errors="coerce")
                .fillna(0)
            )

    print(f"✅ CN & DN merged (buyer-aware): {profitability_df.shape}")

    return profitability_df


def add_derived_columns(profitability_df, invoice_df,no_dns_df,combined):
    """Add all derived/calculated columns"""
    print("\n🧮 Adding derived columns...")
    
    bill_df = combined.get("bill", pd.DataFrame()).copy()

    # Ensure numeric columns
    numeric_cols = [
        "Qty (Kg)", "Return Qty", "Logistics cost", "Debit note on logistic cost",
        "Logistics Provision", "Price/Kg", "Rate/Kg", "Full Credit Notes",
        "Basic Customs Duty", "Divertion/Internal", "Actual DN", "Full Debit Note",
        "Actual Credit Note", "Provision for DN", "Provision for CN", "CN QTY","Qty(Kg)"
    ]
    
    for col in numeric_cols:
        if col in profitability_df.columns:
            profitability_df[col] = pd.to_numeric(
                profitability_df[col].astype(str).str.replace(",", ""), errors="coerce"
            ).fillna(0)
    
    # -----------------------------
    # Prevent Purchase Price duplication (FINAL & CORRECT)
    # -----------------------------
    if "Purchase Price" in profitability_df.columns:
        profitability_df["Purchase Price"] = pd.to_numeric(
            profitability_df["Purchase Price"], errors="coerce"
        )

        # Mask: rows where we SHOULD apply the zeroing logic
        mask = profitability_df["Actual Resell Line No"] != 2

        profitability_df.loc[mask, "Purchase Price"] = (
            profitability_df[mask]
            .groupby(
                ["Shipment ID", "Material", "Vendor Invoice No.", "Qty (Kg)"]
            )["Purchase Price"]
            .transform(lambda x: [x.iloc[0]] + [0] * (len(x) - 1))
        )

    # fill Inv. Date
    profitability_df["Inv. Date"].fillna(profitability_df["Date"], inplace=True)
    
    # Quarter
    profitability_df["Quarter"] = pd.to_datetime(
        profitability_df["Inv. Date"], errors="coerce"
    ).apply(fiscal_quarter)
    
    # Month
    profitability_df["Month"] = pd.to_datetime(
        profitability_df["Inv. Date"], errors='coerce'
    ).dt.strftime("%b-%y")
    
    # Amount
    profitability_df["Amount"] = (profitability_df["Qty(Kg)"] * profitability_df["Rate/Kg"]).fillna(0)

    ## Return Qty
    # Compute shipment-level totals
    shipment_amount = profitability_df.groupby("Shipment ID")["Amount"].transform("sum")
    shipment_cn = profitability_df.groupby("Shipment ID")["Actual Credit Note"].transform("sum")

    # Apply return quantity logic
    profitability_df["Return Qty"] = pd.Series(
        np.where(
            (shipment_cn >= 0.7 * shipment_amount) |
            (profitability_df["Actual Resell Line No"] == 1),
            profitability_df["CN QTY"],
            0
        ),
        index=profitability_df.index
    ).fillna(0)

    ## Actual DN : handling full DN cases
    mask = (
        (profitability_df["Qty(Kg)"] > 0) &
        (profitability_df["Return Qty"] == profitability_df["Qty(Kg)"])
    )
    profitability_df.loc[mask, "Actual DN"] = profitability_df.loc[mask, "Purchase Price"]

    # Total Logistics Cost
    profitability_df["Total Logistics Cost"] = (
        profitability_df["Logistics cost"] -
        profitability_df["Debit note on logistic cost"] +
        profitability_df["Logistics Provision"]
    )
    
    # Net Qty
    profitability_df["Net Qty"] = profitability_df["Qty(Kg)"] - profitability_df["Return Qty"]

    # Cost/Kg
    profitability_df["Cost/Kg"] = (
        (profitability_df["Purchase Price"] + profitability_df["Total Logistics Cost"]) /
        profitability_df["Net Qty"].replace(0, np.nan)
    ).fillna(0)
    

    ## Full Debit Note = 0
    # Shipment-level quantity totals
    shipment_qty = profitability_df.groupby("Shipment ID")["Qty (Kg)"].transform("sum")
    shipment_return_qty = profitability_df.groupby("Shipment ID")["Return Qty"].transform("sum")

    # Full Debit Note: full quantity returned
    profitability_df["Full Debit Note"] = 0*(np.where(
        shipment_return_qty >= shipment_qty,
        profitability_df["Purchase Price"],
        0.0
    ))

    ## Full Credit Notes = 0
    # Shipment-level amount and credit note totals
    shipment_amount = profitability_df.groupby("Shipment ID")["Amount"].transform("sum")
    shipment_cn = profitability_df.groupby("Shipment ID")["Actual Credit Note"].transform("sum")

    # Full Credit Note: near-full sales reversal
    profitability_df["Full Credit Notes"] = 0*(np.where(
        shipment_cn >= 0.9 * shipment_amount,
        profitability_df["Amount"],
        0.0
    ))

    ## Material Short Form
    # STEP 1: Extract material from INVOICE (SO-level)
    inv = invoice_df[["CF.SO Number", "Account"]].copy()

    inv["Material"] = (
        inv["Account"]
        .astype(str)
        .str.extract(r"\((.*?)\)")
    )

    # Keep first non-null material per SO
    inv_material = (
        inv.dropna(subset=["Material"])
        .groupby("CF.SO Number", as_index=False)
        .first()
        [["CF.SO Number", "Material"]]
    )

    # STEP 2: Extract material from BILL (SO-level)
    bill = bill_df[["CF.SO Number", "Account"]].copy()

    bill["Material"] = (
        bill["Account"]
        .astype(str)
        .str.extract(r"\((.*?)\)")
    )

    bill_material = (
        bill.dropna(subset=["Material"])
            .groupby("CF.SO Number", as_index=False)
            .first()
            [["CF.SO Number", "Material"]]
    )

    # STEP 3: Invoice-first fallback logic
    material_lookup = inv_material.merge(
        bill_material,
        on="CF.SO Number",
        how="outer",
        suffixes=("_inv", "_bill")
    )

    material_lookup["Material Extracted"] = (
        material_lookup["Material_inv"]
        .fillna(material_lookup["Material_bill"])
    )

    material_lookup = material_lookup[[
        "CF.SO Number", "Material Extracted"
    ]]

    material_lookup.rename(
        columns={"CF.SO Number": "Shipment ID"},
        inplace=True
    )
    
    # STEP 4: Merge into profitability
    profitability_df = profitability_df.merge(
        material_lookup,
        on="Shipment ID",
        how="left"
    )

    profitability_df["Material-Short Form"] = profitability_df["Material Extracted"]
    
    ## Provision for CN
    # Initial provision (fallback)
    profitability_df["Provision for CN"] = profitability_df.apply(cn_provision, axis=1)
    no_dns_clean = no_dns_df.drop_duplicates(
        subset=["shipment_id"]
    )
    profitability_df = profitability_df.merge(
        no_dns_clean[["shipment_id", "DebitNotefromBuyer"]],
        left_on="Shipment ID",
        right_on="shipment_id",
        how="left"
    )
    profitability_df["Provision for CN"] = np.where(
        (profitability_df["Actual Credit Note"] == 0) &
        (profitability_df["Excess QTY"] == 0) &  # ✅ NEW CONDITION
        (
            profitability_df["DebitNotefromBuyer"].isna() |  # shipment not found
            (profitability_df["DebitNotefromBuyer"] != "NO")
        ),
        profitability_df.apply(cn_provision, axis=1),
        0
    )
    profitability_df.drop(columns=["shipment_id", "DebitNotefromBuyer", "Excess QTY"], inplace=True, errors="ignore")

    # Provision for DN
    profitability_df["Provision for DN"] = (
        (profitability_df["Provision for CN"] * profitability_df["Price/Kg"] /
         profitability_df["Rate/Kg"].replace(0, np.nan)) +
        (profitability_df["Total Logistics Cost"] / profitability_df["Qty (Kg)"].replace(0, np.nan) *
         profitability_df["Provision for CN"] / profitability_df["Rate/Kg"].replace(0, np.nan))
    ).fillna(0)
    
    # Placeholders
    profitability_df["Basic Customs Duty"] = 0 #(for metal while importing metal from outside india)
    profitability_df["Divertion/Internal"] = 0
    
    # Total Cost
    profitability_df["Total Cost"] = (
        profitability_df["Purchase Price"] +
        profitability_df["Total Logistics Cost"] -
        profitability_df["Provision for DN"] -
        profitability_df["Actual DN"] -
        profitability_df["Full Debit Note"] +
        profitability_df["Basic Customs Duty"] +
        profitability_df["Divertion/Internal"]
    )
    
    # Cash Discount
    profitability_df["Cash Discount(Provision)"] = np.where(
        profitability_df["Buyer GST Number"].str.contains("AABCJ1969M"),
        -0.02 * profitability_df["Amount"],
        0
    )
    
    # Net Revenue
    profitability_df["Net Revenue"] = (
        profitability_df["Amount"] -
        profitability_df["Provision for CN"] -
        profitability_df["Actual Credit Note"] -
        profitability_df["Full Credit Notes"] -
        profitability_df["Divertion/Internal"] +
        profitability_df["Cash Discount(Provision)"]
    ).fillna(0)
    
    # Margin
    profitability_df["Margin"] = profitability_df["Net Revenue"] - profitability_df["Total Cost"]
    # Handle zero Net Revenue case
    # zero_rev_mask = profitability_df["Net Revenue"] == 0
    # profitability_df.loc[zero_rev_mask, "Margin"] = 0
    # profitability_df.loc[zero_rev_mask, "Net Qty"] = 0

    # Remarks - Margin
    profitability_df["Remarks - Margin"] = np.where(
        profitability_df["Margin"] >= 0, "Positive Margin", "Negative Margin"
    )
    
    # LMI @ Inception
    profitability_df["LMI @ Inception"] = (
        profitability_df["Amount"] - profitability_df["Total Logistics Cost"] -
        profitability_df["Purchase Price"] - profitability_df["Provision for CN"] -
        profitability_df["Basic Customs Duty"] + profitability_df["Divertion/Internal"]
    )
    
    # Remarks @ Inception
    profitability_df["Remarks @ Inception"] = np.where(
        profitability_df["LMI @ Inception"] < 0,
        "Negative Margin at Inception",
        "Positive Margin at Inception"
    )
    
    # Margin % and Bucket
    profitability_df["Margin (%)"] = (
        profitability_df["Margin"] / profitability_df["Net Revenue"].replace(0, np.nan)
    ).fillna(0)
    profitability_df["Margin Bucket"] = profitability_df["Margin (%)"].apply(margin_bucket)
    
    # Total CN/DN
    profitability_df["Total CN(Inc.Provisions)"] = profitability_df[
        ["Actual Credit Note", "Provision for CN"]
    ].sum(axis=1)
    profitability_df["Total DN(Inc.Provisions)"] = profitability_df[
        ["Full Debit Note", "Actual DN", "Provision for DN"]
    ].sum(axis=1)
    
    # Cost and Revenue
    profitability_df["Cost"] = (
        profitability_df["Total Cost"] -
        profitability_df["Provision for DN"] -
        profitability_df["Logistics Provision"]
    )
    profitability_df["Revenue"] = profitability_df["Net Revenue"] + profitability_df["Provision for CN"]
    
    # Week No
    profitability_df["Week No:"] = pd.to_datetime(
        profitability_df["Date"], errors="coerce"
    ).apply(week_number)
    
    # Margins
    profitability_df["Gross Margin"] = profitability_df["Amount"] - profitability_df["Purchase Price"]
    profitability_df["Recykal Margin"] = (
        profitability_df["Margin"] -
        profitability_df["Total Logistics Cost"] +
        profitability_df["Debit note on logistic cost"]
    )
    profitability_df["Net Margin"] = profitability_df["Net Revenue"] - profitability_df["Total Cost"]
    
    # Sales, Purchases, etc.
    profitability_df["Sales"] = profitability_df["Amount"] * 1.18
    profitability_df["Purchases"] = -1 * profitability_df["Purchase Price"] * 1.18
    profitability_df["Credit Note"] = -1 * profitability_df["Actual Credit Note"] * 1.18
    profitability_df["Debit Note"] = -1 * profitability_df["Actual DN"] * 1.18
    profitability_df["Margin_value"] = (
        profitability_df["Sales"] +
        profitability_df["Purchases"] +
        profitability_df["Total CN(Inc.Provisions)"] +
        profitability_df["Total DN(Inc.Provisions)"]
    )
    
    # PAN numbers
    profitability_df["Vendor PAN No"] = profitability_df["GST Reg No."].astype(str).str[2:12]
    profitability_df["Customer PAN No"] = profitability_df["Buyer GST Number"].astype(str).str[2:12]
    
    print(f"✅ Derived columns added: {profitability_df.shape}")
    return profitability_df

def build_pnl_report(df):
    """Build P&L report by material category"""
    print("\n📊 Building P&L report...")
    
    FISCAL_MONTHS = pd.date_range("2025-04-01", "2026-03-31", freq="MS")
    month_labels = FISCAL_MONTHS.strftime("%b-%y")
    
    # Prepare data
    temp_df = df.copy()
    for col in ["Net Qty", "Return Qty", "Net Revenue", "Total Cost", "Total Logistics Cost"]:
        temp_df[col] = pd.to_numeric(temp_df[col], errors='coerce').fillna(0)
    
    temp_df["Month"] = pd.to_datetime(temp_df["Date"], errors='coerce').dt.to_period("M").astype(str)
    temp_df["Quantity_MT"] = (temp_df["Net Qty"]) / 1000
    temp_df["Purchases"] = temp_df["Total Cost"] - temp_df["Total Logistics Cost"]
    temp_df["Gross Margin"] = temp_df["Net Revenue"] - temp_df["Purchases"]
    temp_df["Gross Margin %"] = np.where(
        temp_df["Net Revenue"] != 0,
        temp_df["Gross Margin"] / temp_df["Net Revenue"] * 100,
        0
    )
    temp_df["Net Margin"] = (
        temp_df["Net Revenue"] - temp_df["Purchases"] - temp_df["Total Logistics Cost"]
    )
    temp_df["Net Margin %"] = np.where(
        temp_df["Net Revenue"] != 0,
        temp_df["Net Margin"] / temp_df["Net Revenue"] * 100,
        0
    )
    
    metrics = {
        "Quantity (MT)": "Quantity_MT",
        "Net Revenue": "Net Revenue",
        "Purchases": "Purchases",
        "Gross Margin": "Gross Margin",
        "Transportation Charges": "Total Logistics Cost",
        "Operational Cost": None,
        "Net Margin": "Net Margin",
    }

    
    def build_pnl(material_df):
        result = {}

        # ---- Base aggregations ----
        grouped = material_df.groupby("Month").agg({
            "Quantity_MT": "sum",
            "Net Revenue": "sum",
            "Purchases": "sum",
            "Gross Margin": "sum",
            "Total Logistics Cost": "sum",
            "Net Margin": "sum"
        })

        grouped.index = pd.to_datetime(grouped.index).strftime("%b-%y")
        grouped = grouped.reindex(month_labels, fill_value=0)

        # ---- Absolute metrics ----
        result["Quantity (MT)"] = list(grouped["Quantity_MT"]) + [grouped["Quantity_MT"].sum()]
        result["Net Revenue"] = list(grouped["Net Revenue"]) + [grouped["Net Revenue"].sum()]
        result["Purchases"] = list(grouped["Purchases"]) + [grouped["Purchases"].sum()]
        result["Gross Margin"] = list(grouped["Gross Margin"]) + [grouped["Gross Margin"].sum()]
        result["Transportation Charges"] = list(grouped["Total Logistics Cost"]) + [grouped["Total Logistics Cost"].sum()]
        result["Operational Cost"] = [0] * (len(month_labels) + 1)
        result["Net Margin"] = list(grouped["Net Margin"]) + [grouped["Net Margin"].sum()]

        # ---- Percentage metrics (RECALCULATED) ----
        gm_pct = np.where(
            grouped["Net Revenue"] != 0,
            grouped["Gross Margin"] / grouped["Net Revenue"] * 100,
            0
        )

        nm_pct = np.where(
            grouped["Net Revenue"] != 0,
            grouped["Net Margin"] / grouped["Net Revenue"] * 100,
            0
        )

        # FY totals
        total_net_rev = grouped["Net Revenue"].sum()
        total_gm = grouped["Gross Margin"].sum()
        total_nm = grouped["Net Margin"].sum()

        result["Gross Margin (%)"] = list(gm_pct) + ([total_gm / total_net_rev * 100] if total_net_rev else [0])
        result["Net Margin (%)"] = list(nm_pct) + ([total_nm / total_net_rev * 100] if total_net_rev else [0])

        df_out = pd.DataFrame(
            result,
            index=list(month_labels) + ["FY 2025-26 Total"]
        ).T
        # Reorder columns: FY total first, then months
        df_out = df_out[
            ["FY 2025-26 Total"] + list(month_labels)
        ]
        return df_out


    # Build sheets
    pnl_sheets = {}
    materials = temp_df["Material-Short Form"].dropna().unique()
    
    for material in materials:
        mat_df = temp_df[temp_df["Material-Short Form"] == material]
        pnl_sheets[str(material)[:31]] = build_pnl(mat_df)
    
    # Summary sheet
    pnl_sheets["Summary"] = build_pnl(temp_df)
    
    print(f"✅ P&L report built with {len(pnl_sheets)} sheets")
    return pnl_sheets


def process_profitability_data(historical_dir, current_dir, output_dir):
    """
    Main processing function - integrates all steps.
    
    Args:
        historical_dir: Path to historical (Apr-Sep) data files
        current_dir: Path to current (Oct-Today) data files
        output_dir: Path to save output files
        
    Returns:
        List of generated output filenames
    """
    
    print("\n" + "="*60)
    print("🚀 MARKETPLACE PROFITABILITY PROCESSING")
    print("="*60)
    
    try:
        # Step 1: Load datasets
        combined, no_dns_df = load_datasets(historical_dir, current_dir)
        
        # Step 2: Apply filters
        combined = apply_filters(combined)
        
        # Step 3: Deduplicate CN/DN
        combined = deduplicate_cn_dn(combined)
        
        # Step 4: Build profitability from bills
        profitability_df = build_profitability_from_bills(combined)
        
        # Step 5: Add logistics data
        profitability_df = add_logistics_data(profitability_df, combined)
        
        # Step 6: Add invoice data
        profitability_df, invoice_df = add_invoice_data(profitability_df, combined)
        
        # Step 7: Add CN/DN data
        profitability_df = add_cn_dn_data(profitability_df, combined)
        
        # Step 8: Add derived columns
        profitability_df = add_derived_columns(profitability_df, invoice_df,no_dns_df,combined)
        
        # Step 9: Generate outputs
        print("\n💾 Generating output files...")
        
        # Output 1: Detailed profitability CSV
        detailed_output = os.path.join(output_dir, "profitability_detailed.csv")
        profitability_df.to_csv(detailed_output, index=False)
        print(f"✅ Saved: profitability_detailed.csv")
        
        # Output 2: P&L report by material
        pnl_sheets = build_pnl_report(profitability_df)
        pnl_output = os.path.join(output_dir, "Marketplace_PnL_By_Material.xlsx")
        
        with pd.ExcelWriter(pnl_output, engine="xlsxwriter") as writer:
            for sheet_name, sheet_df in pnl_sheets.items():
                sheet_df.to_excel(writer, sheet_name=sheet_name)
        
        print(f"✅ Saved: Marketplace_PnL_By_Material.xlsx")
        
        print("\n" + "="*60)
        print("✨ PROCESSING COMPLETED SUCCESSFULLY")
        print("="*60 + "\n")
        
        return [
            "profitability_detailed.csv",
            "Marketplace_PnL_By_Material.xlsx"
        ]
        
    except Exception as e:
        print(f"\n❌ PROCESSING FAILED: {str(e)}")
        import traceback
        traceback.print_exc()
        raise