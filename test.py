
"""
Investigate repeated product identifiers in the consolidated
book dataset and identify potential sources of duplication.
"""

import pandas as pd

from config import (
    BOOKS_GROUPED_CSV,
    LEAF_CATEGORY_CSV
)


# ==================================================
# LOAD DATA
# ==================================================

df = pd.read_csv(
    BOOKS_GROUPED_CSV,
    dtype={"sku": "string"}
)

duplicates = df[
    df["product_id"].duplicated(keep=False)
].copy()


# ==================================================
# DUPLICATE PRODUCT PROFILE
# ==================================================

profile = duplicates.groupby("product_id").agg(
    occurrences=("product_id", "size"),
    category_count=("category_id", "nunique"),
    seller_product_count=("spid", "nunique"),
    ad_count=("is_ad", lambda x: x.eq(1).sum()),
    organic_count=("is_ad", lambda x: x.eq(0).sum())
)

profile["has_ad"] = profile["ad_count"] > 0

profile["mixed_listing"] = (
    (profile["ad_count"] > 0)
    & (profile["organic_count"] > 0)
)


# ==================================================
# DUPLICATION SUMMARY
# ==================================================

print("\n===== DUPLICATION SUMMARY =====")

print(f"Total records: {len(df):,}")

print(
    f"Repeated product IDs: {len(profile):,}"
)

print(
    f"Redundant records: "
    f"{(profile['occurrences'] - 1).sum():,}"
)

print(
    f"Products associated with advertisements: "
    f"{profile['has_ad'].sum():,}"
)

print(
    f"Products with both ad and organic listings: "
    f"{profile['mixed_listing'].sum():,}"
)

print(
    f"Products appearing in multiple categories: "
    f"{profile['category_count'].gt(1).sum():,}"
)

print(
    f"Products with multiple seller product IDs: "
    f"{profile['seller_product_count'].gt(1).sum():,}"
)


# ==================================================
# CROSS-PAGE DUPLICATION
# ==================================================

category_pages = duplicates.groupby(
    ["product_id", "category_id"]
)["page"].nunique()

cross_page_ids = (
    category_pages[category_pages > 1]
    .index.get_level_values("product_id")
    .unique()
)

print(
    f"Products repeated across pages: "
    f"{len(cross_page_ids):,}"
)


# ==================================================
# CATEGORY COVERAGE CHECK
# ==================================================

categories = pd.read_csv(LEAF_CATEGORY_CSV)

expected_ids = set(categories["category_id"])
observed_ids = set(df["category_id"])

missing_ids = expected_ids - observed_ids

print("\n===== CATEGORY COVERAGE =====")

print(f"Expected categories: {len(expected_ids)}")
print(f"Observed categories: {len(observed_ids)}")
print(f"Missing category IDs: {sorted(missing_ids)}")


# ==================================================
# DUPLICATE PRODUCT DETAILS
# ==================================================

print("\n===== DUPLICATE PRODUCT PROFILE =====")

print(
    profile.sort_values(
        "occurrences",
        ascending=False
    ).head(20).to_string()
)
