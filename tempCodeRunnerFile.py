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
    
    # ---- Actual Purchase DN amount ----
    dn_actual = (
        dn_purchases
        .groupby("Reference#", as_index=False)["SubTotal"]
        .sum()
        .rename(columns={"SubTotal": "Actual DN"})
    )
    
    # ---- Logistics DN amount ----
    dn_logistics_sum = (
        dn_logistics
        .groupby("Reference#", as_index=False)["SubTotal"]
        .sum()
        .rename(columns={"SubTotal": "Debit note on logistic cost"})
    )
    
    # =========================
    # Credit Notes
    # =========================
    
    cn_sorted = cn_df.sort_values(["Reference#", "Credit Note Date"])
    cn_first2 = cn_sorted.groupby("Reference#", group_keys=False).head(2)
    
    cn_pivot = (
        cn_first2
        .groupby("Reference#", as_index=False)
        .agg(
            **{
                "Credit Note No:1": ("Credit Note Number", "first"),
                "CN Date. No:1": ("Credit Note Date", "first"),
                "Credit Note No:2": ("Credit Note Number", lambda x: x.iloc[1] if len(x) > 1 else None),
                "CN Date. No:2": ("Credit Note Date", lambda x: x.iloc[1] if len(x) > 1 else None),
                "Actual Credit Note": ("SubTotal", "sum"),
            }
        )
    )
    
    # =========================
    # Merge everything to profitability
    # =========================
    
    profitability_df["Shipment ID"] = profitability_df["Shipment ID"].astype(str).str.strip()
    
    # Merge each dataframe one by one
    for df_to_merge in [dn_pivot, dn_actual, dn_logistics_sum, cn_pivot]:
        if df_to_merge.empty:
            continue
            
        # Ensure Reference# column exists and is clean
        if "Reference#" in df_to_merge.columns:
            df_to_merge["Reference#"] = df_to_merge["Reference#"].astype(str).str.strip()
            
            profitability_df = profitability_df.merge(
                df_to_merge,
                left_on="Shipment ID",
                right_on="Reference#",
                how="left"
            )
            
            # Drop the duplicate Reference# column after merge
            if "Reference#" in profitability_df.columns:
                profitability_df.drop(columns=["Reference#"], inplace=True)
    