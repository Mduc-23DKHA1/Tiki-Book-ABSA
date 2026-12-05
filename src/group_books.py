
"""
Combine individual category book files into a single dataset.

Input:
    CSV files named books_from_<category_id>.csv.

Output:
    A consolidated books.csv file containing all original records.

Category IDs are extracted from filenames and validated against
existing values. No filtering, cleaning, or deduplication is applied.
"""

import pandas as pd

from config import (
    BOOKS_DIR,
    BOOKS_GROUPED_CSV
)


# ==================================================
# EXTRACT CATEGORY ID
# ==================================================

def extract_category_id(file_path):

    return int(file_path.stem.removeprefix("books_from_"))


# ==================================================
# LOAD CATEGORY BOOK DATA
# ==================================================

def load_category_books(file_path):

    category_id = extract_category_id(file_path)

    df = pd.read_csv(
        file_path,
        dtype={"sku": "string"},
        encoding="utf-8-sig"
    )

    # Validate existing category IDs
    if "category_id" in df.columns:

        existing_ids = pd.to_numeric(
            df["category_id"],
            errors="coerce"
        )

        if not existing_ids.eq(category_id).all():
            raise ValueError(
                f"Category ID mismatch in {file_path.name}"
            )

    else:

        # Add category ID from the filename
        df["category_id"] = category_id

    return df


# ==================================================
# GROUP BOOK DATA
# ==================================================

def group_books():

    # Find all category book files
    files = sorted(
        BOOKS_DIR.glob("books_from_*.csv"),
        key=extract_category_id
    )

    if not files:
        raise FileNotFoundError(
            "No category book files were found."
        )

    dataframes = []
    total_records = 0

    # Load individual category files
    for file_path in files:

        df = load_category_books(file_path)

        dataframes.append(df)
        total_records += len(df)

        print(
            f"[LOADED] {file_path.name} | "
            f"Records: {len(df):,}"
        )

    # Combine all category records
    df_books = pd.concat(
        dataframes,
        axis=0,
        ignore_index=True
    )

    # Validate record count
    if len(df_books) != total_records:
        raise ValueError("Record count mismatch.")

    # Create output directory
    BOOKS_GROUPED_CSV.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    # Save consolidated data
    temp_path = BOOKS_GROUPED_CSV.with_suffix(".tmp")

    df_books.to_csv(
        temp_path,
        index=False,
        encoding="utf-8-sig"
    )

    temp_path.replace(BOOKS_GROUPED_CSV)

    # Display integration summary
    print("\n===== BOOK INTEGRATION SUMMARY =====")

    print(f"Source files: {len(files):,}")
    print(f"Total records: {len(df_books):,}")
    print(f"Total columns: {len(df_books.columns)}")
    print(f"Total categories: {df_books['category_id'].nunique():,}")
    print(f"Unique products: {df_books['product_id'].nunique():,}")
    print(f"Duplicate product IDs: {df_books['product_id'].duplicated().sum():,}")
    print(f"Output file: {BOOKS_GROUPED_CSV}")

    return df_books


# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    group_books()
