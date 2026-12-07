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
from src.group_reviews import (
    group_reviews,
    REVIEWS_DIR,
    OUTPUT_FILE as REVIEWS_GROUPED_CSV
)

import yaml

from src.preprocess_reviews import preprocess_reviews

from config import (
    PREPROCESS_VERSION,
    PREPROCESS_MIN_WORDS,
    PREPROCESS_MAX_CHARS,
    PREPROCESS_MAX_EMOJI_RATIO,
    PREPROCESS_DEDUP_METHOD,
    PREPROCESS_EXCLUDE_URL,
    PREPROCESS_EXCLUDE_EMOJI_ONLY,
    PREPROCESS_UNICODE_FORM,
    PREPROCESS_INPUT,
    PREPROCESS_OUTPUT,
    PREPROCESS_EXCLUDED,
    PREPROCESS_MAPPING,
    PREPROCESS_METADATA,
)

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


def grouped_reviews_exist():
    if not is_valid_file(REVIEWS_GROUPED_CSV):
        return False

    files = list(
        REVIEWS_DIR.glob("reviews_from_*.csv")
    )

    return bool(files) and all(
        file.stat().st_mtime
        <= REVIEWS_GROUPED_CSV.stat().st_mtime
        for file in files
    )

def preprocessed_reviews_exist():

    # Check required input and output files
    paths = (
        PREPROCESS_INPUT,
        PREPROCESS_OUTPUT,
        PREPROCESS_EXCLUDED,
        PREPROCESS_MAPPING,
        PREPROCESS_METADATA
    )

    if not all(is_valid_file(path) for path in paths):
        return False

    # Check whether raw data has changed
    raw_mtime = PREPROCESS_INPUT.stat().st_mtime

    if any(
        path.stat().st_mtime < raw_mtime
        for path in paths[1:]
    ):
        return False

    # Check previous preprocessing configuration
    try:
        with open(
            PREPROCESS_METADATA,
            "r",
            encoding="utf-8"
        ) as f:
            metadata = yaml.safe_load(f)

        previous = metadata["preprocessing"]
        configuration = previous["configuration"]

        current_configuration = {
            "minimum_words": PREPROCESS_MIN_WORDS,
            "maximum_characters": PREPROCESS_MAX_CHARS,
            "maximum_emoji_ratio": PREPROCESS_MAX_EMOJI_RATIO,
            "deduplication": PREPROCESS_DEDUP_METHOD,
            "unicode_normalization": PREPROCESS_UNICODE_FORM,
            "exclude_url": PREPROCESS_EXCLUDE_URL,
            "exclude_emoji_only": PREPROCESS_EXCLUDE_EMOJI_ONLY
        }

        if previous["version"] != PREPROCESS_VERSION:
            return False

        if previous["validation"]["record_accounting"] != "PASS":
            return False

        return all(
            configuration.get(key) == value
            for key, value in current_configuration.items()
        )

    except (
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        yaml.YAMLError
    ):
        return False

# ==================================================
# MAIN PIPELINE
# ==================================================


def main():

    print("===== START PIPELINE =====")

    # ==============================================
    # PHASE 1: DATA COLLECTION
    # ==============================================

    print("\n===== PHASE 1: DATA COLLECTION =====")

    # Step 1: Collect categories
    if categories_exist():
        print("[SKIP] Category data already exists.")
    else:
        collect_categories()

    # Step 2: Collect books
    if books_exist():
        print("[SKIP] Book data already exists.")
    else:
        collect_books()

    # Step 3: Group books
    if grouped_books_exist():
        print("[SKIP] Grouped book data is up to date.")
    else:
        group_books()

    # Step 4: Collect reviews
    print("[RUN] Review collection and resume check...")
    collect_reviews()

    # Step 5: Group reviews
    if grouped_reviews_exist():
        print("[SKIP] Grouped review data is up to date.")
    else:
        print("[RUN] Grouping review data...")
        group_reviews()

    # ==============================================
    # PHASE 2: DATA PREPROCESSING
    # ==============================================

    print("\n===== PHASE 2: DATA PREPROCESSING =====")

    # Step 6: Preprocess reviews
    if preprocessed_reviews_exist():
        print("[SKIP] Preprocessed reviews are up to date.")
    else:
        print("[RUN] Preprocessing reviews...")
        preprocess_reviews()

    print("\n===== END PIPELINE =====")

# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    main()
