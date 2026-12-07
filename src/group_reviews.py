
"""
Review Data Consolidation
=========================

Merge individual review CSV files into a single dataset
while preserving the original content and schema.

Input:
    data/raw/reviews/reviews_from_*.csv

Output:
    data/raw/reviews.csv

No cleaning, filtering, or deduplication is performed.
"""

from pathlib import Path
from time import perf_counter
import csv

import pandas as pd
from tqdm import tqdm


# ==================================================
# Configuration
# ==================================================

PROJECT_DIR = Path(__file__).resolve().parents[1]

RAW_DIR = PROJECT_DIR / "data" / "raw"
REVIEWS_DIR = RAW_DIR / "reviews"

OUTPUT_FILE = RAW_DIR / "reviews.csv"
TEMP_FILE = RAW_DIR / "reviews.csv.tmp"

CHUNK_SIZE = 50_000
EXPECTED_REVIEWS = 1_444_873


# ==================================================
# Review Consolidation
# ==================================================

def group_reviews():

    start_time = perf_counter()

    files = sorted(
        REVIEWS_DIR.glob("reviews_from_*.csv")
    )

    if not files:
        raise FileNotFoundError(
            f"No review files found in {REVIEWS_DIR}"
        )

    total_reviews = 0
    expected_columns = None
    first_chunk = True

    print("=" * 60)
    print("REVIEW DATA CONSOLIDATION")
    print("=" * 60)

    print(f"Input directory : {REVIEWS_DIR}")
    print(f"Total files     : {len(files):,}")
    print(f"Chunk size      : {CHUNK_SIZE:,}")
    print(f"Output file     : {OUTPUT_FILE}")
    print("-" * 60)

    try:

        with open(
            TEMP_FILE,
            "w",
            encoding="utf-8-sig",
            newline=""
        ) as output:

            with tqdm(
                total=len(files),
                desc="Grouping reviews",
                unit="file"
            ) as progress:

                for file in files:

                    reader = pd.read_csv(
                        file,
                        chunksize=CHUNK_SIZE,
                        dtype=str,
                        encoding="utf-8-sig",
                        keep_default_na=False,
                        on_bad_lines="error"
                    )

                    for chunk in reader:

                        columns = chunk.columns.tolist()

                        # Validate schema
                        if expected_columns is None:
                            expected_columns = columns

                        if set(columns) != set(expected_columns):
                            raise ValueError(
                                f"Schema mismatch: {file.name}"
                            )

                        # Maintain consistent column order
                        chunk = chunk[expected_columns]

                        # Append data to output
                        chunk.to_csv(
                            output,
                            index=False,
                            header=first_chunk,
                            quoting=csv.QUOTE_MINIMAL,
                            lineterminator="\r\n"
                        )

                        total_reviews += len(chunk)
                        first_chunk = False

                    progress.update(1)

                    progress.set_postfix(
                        Reviews=f"{total_reviews:,}"
                    )

        if total_reviews == 0:
            raise ValueError("No review records found.")

        # Replace final output only after successful merge
        TEMP_FILE.replace(OUTPUT_FILE)

    except Exception:

        # Remove incomplete temporary output
        TEMP_FILE.unlink(missing_ok=True)

        raise

    elapsed_time = perf_counter() - start_time

    size_mb = OUTPUT_FILE.stat().st_size / 1024**2

    # ==============================================
    # Consolidation Summary
    # ==============================================

    print("\n" + "=" * 60)
    print("CONSOLIDATION SUMMARY")
    print("=" * 60)

    print(f"Processed files  : {len(files):,}")
    print(f"Total reviews    : {total_reviews:,}")
    print(f"Expected reviews : {EXPECTED_REVIEWS:,}")
    print(f"Difference       : {total_reviews - EXPECTED_REVIEWS:,}")
    print(f"Total columns    : {len(expected_columns)}")
    print(f"Output size      : {size_mb:,.2f} MiB")
    print(f"Elapsed time     : {elapsed_time:,.2f}s")
    print(f"Output file      : {OUTPUT_FILE}")

    if total_reviews == EXPECTED_REVIEWS:
        print("\n[PASS] Review count matches collection log.")
    else:
        print("\n[WARNING] Review count does not match collection log.")

    print("=" * 60)

    return total_reviews


# ==================================================
# Entry Point
# ==================================================

if __name__ == "__main__":
    group_reviews()
