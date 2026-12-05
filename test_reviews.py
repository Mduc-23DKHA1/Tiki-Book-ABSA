
"""
Investigate the structure of the Tiki Review API.

Compares different request parameter combinations and
inspects review attributes before full-scale collection.
"""

import json
import time

import requests

from config import (
    REVIEW_API,
    REVIEW_LIMIT,
    REVIEW_PARAMS,
    HEADERS,
    TIMEOUT,
    REQUEST_DELAY
)


# ==================================================
# TEST SETTINGS
# ==================================================

PRODUCT_ID = 275212810
SPID = 275860915
SELLER_ID = 1

TEST_CASES = {
    "product_only": {
        "product_id": PRODUCT_ID
    },

    "product_and_spid": {
        "product_id": PRODUCT_ID,
        "spid": SPID
    },

    "product_spid_seller": {
        "product_id": PRODUCT_ID,
        "spid": SPID,
        "seller_id": SELLER_ID
    }
}

results = {}


# ==================================================
# API PARAMETER INVESTIGATION
# ==================================================

for test_name, identifiers in TEST_CASES.items():

    params = {
        **REVIEW_PARAMS,
        **identifiers,
        "limit": REVIEW_LIMIT,
        "page": 1
    }

    print(f"\n===== {test_name.upper()} =====")

    response = requests.get(
        REVIEW_API,
        params=params,
        headers=HEADERS,
        timeout=TIMEOUT
    )

    print(f"Status code: {response.status_code}")

    if response.status_code == 429:
        print("Rate limit reached. Stopping tests.")
        break

    if not response.ok:
        print(response.text[:500])
        continue

    data = response.json()

    reviews = data.get("data")

    if not isinstance(reviews, list):
        print("Invalid review response structure.")
        continue

    paging = data.get("paging") or {}

    review_ids = [
        review.get("id")
        for review in reviews
    ]

    results[test_name] = {
        "reviews": reviews,
        "review_ids": review_ids,
        "paging": paging,
        "response": data
    }

    print(f"Returned reviews: {len(reviews)}")
    print(f"Review IDs: {review_ids}")

    print("\nPaging information:")
    print(
        json.dumps(
            paging,
            ensure_ascii=False,
            indent=4
        )
    )

    time.sleep(REQUEST_DELAY)


# ==================================================
# COMPARE REVIEW IDENTIFIERS
# ==================================================

print("\n===== REVIEW ID COMPARISON =====")

for name_a, result_a in results.items():

    for name_b, result_b in results.items():

        if name_a >= name_b:
            continue

        ids_a = set(result_a["review_ids"])
        ids_b = set(result_b["review_ids"])

        print(f"\n{name_a} vs {name_b}")
        print(f"Identical ID sets: {ids_a == ids_b}")
        print(f"Common reviews: {len(ids_a & ids_b)}")
        print(f"Only in {name_a}: {len(ids_a - ids_b)}")
        print(f"Only in {name_b}: {len(ids_b - ids_a)}")

        print(
            "Identical ordering: "
            f"{result_a['review_ids'] == result_b['review_ids']}"
        )


# ==================================================
# INSPECT RESPONSE STRUCTURE
# ==================================================

for test_name, result in results.items():

    if not result["reviews"]:
        continue

    review = result["reviews"][0]

    print(f"\n===== SAMPLE FROM {test_name.upper()} =====")

    print("\nResponse keys:")
    print(list(result["response"].keys()))

    print("\nReview keys:")
    print(list(review.keys()))

    # Exclude personal customer names
    sample_review = review.copy()

    created_by = sample_review.get("created_by")

    if isinstance(created_by, dict):

        created_by = created_by.copy()

        for key in [
            "name",
            "full_name",
            "avatar_url",
            "avatar"
        ]:
            created_by.pop(key, None)

        sample_review["created_by"] = created_by

    print("\nSample review:")

    print(
        json.dumps(
            sample_review,
            ensure_ascii=False,
            indent=4
        )
    )

    break
