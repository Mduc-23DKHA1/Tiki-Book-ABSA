
"""
Inspect repeated product identifiers in the book dataset.

Separates repeated and non-repeated product records for
data quality assessment without modifying the original dataset.
"""

import pandas as pd

from config import (
    BOOKS_GROUPED_CSV,
    METADATA_DIR
)


# ==================================================
# OUTPUT PATHS
# ==================================================

DUPLICATES_CSV = METADATA_DIR / "books_duplicates.csv"

NON_DUPLICATES_CSV = METADATA_DIR / "books_non_duplicates.csv"


# ==================================================
# BOOK DUPLICATION INSPECTION
# ==================================================

def inspect_books():

    # Load the original dataset
    df = pd.read_csv(
        BOOKS_GROUPED_CSV,
        dtype={"sku": "string"}
    )

    # Identify all records with repeated product IDs
    duplicate_mask = df["product_id"].duplicated(
        keep=False
    )

    # Separate repeated and non-repeated records
    df_duplicates = df[duplicate_mask].copy()
    df_non_duplicates = df[~duplicate_mask].copy()

    # Sort repeated records for comparison
    df_duplicates = df_duplicates.sort_values(
        ["product_id", "category_id", "page", "position"]
    )

    # Create output directory
    METADATA_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    # Save inspection datasets
    df_duplicates.to_csv(
        DUPLICATES_CSV,
        index=False,
        encoding="utf-8-sig"
    )

    df_non_duplicates.to_csv(
        NON_DUPLICATES_CSV,
        index=False,
        encoding="utf-8-sig"
    )

    # Validate record count
    assert len(df) == (
        len(df_duplicates) + len(df_non_duplicates)
    )

    # Display inspection summary
    print("\n===== BOOK INSPECTION SUMMARY =====")

    print(f"Original records: {len(df):,}")

    print(
        f"Records with repeated IDs: "
        f"{len(df_duplicates):,}"
    )

    print(
        f"Repeated product IDs: "
        f"{df_duplicates['product_id'].nunique():,}"
    )

    print(
        f"Non-repeated records: "
        f"{len(df_non_duplicates):,}"
    )

    return df_duplicates, df_non_duplicates


# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    inspect_books()
