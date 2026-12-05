"""Run the Tiki collection pipeline in dependency order.

Reuse completed category and book outputs and resume review collection
using its transactional checkpoint database.
"""

import pandas as pd

from config import (
    CATEGORY_JSON, CATEGORY_CSV, LEAF_CATEGORY_CSV,
    CATEGORY_MAPPING_JSON, BOOKS_DIR, BOOKS_GROUPED_CSV,
)
from src.categories import collect_categories
from src.books import collect_books
from src.group_books import group_books
from src.reviews import collect_reviews


# ==================================================
# DATA AVAILABILITY CHECK
# ==================================================

def is_valid_file(path):
    return path.is_file() and path.stat().st_size > 0


def categories_exist():
    return all(is_valid_file(path) for path in (
        CATEGORY_JSON, CATEGORY_CSV, LEAF_CATEGORY_CSV, CATEGORY_MAPPING_JSON
    ))


def books_exist():
    ids = pd.read_csv(LEAF_CATEGORY_CSV)["category_id"].unique()
    return len(ids) > 0 and all(
        is_valid_file(BOOKS_DIR / f"books_from_{int(cid)}.csv") for cid in ids
    )


def grouped_books_exist():
    if not is_valid_file(BOOKS_GROUPED_CSV):
        return False
    files = list(BOOKS_DIR.glob("books_from_*.csv"))
    return bool(files) and all(
        file.stat().st_mtime <= BOOKS_GROUPED_CSV.stat().st_mtime for file in files
    )


# ==================================================
# MAIN PIPELINE
# ==================================================

def main():
    print("===== START PIPELINE =====")
    if categories_exist():
        print("[SKIP] Category data already exists.")
    else:
        collect_categories()
    if books_exist():
        print("[SKIP] Book data already exists.")
    else:
        collect_books()
    if grouped_books_exist():
        print("[SKIP] Grouped book data is up to date.")
    else:
        group_books()
    print("[RUN] Review collection and resume check...")
    collect_reviews()
    print("===== END PIPELINE =====")


# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    main()
