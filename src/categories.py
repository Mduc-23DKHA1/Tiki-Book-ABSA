
"""
Collect and process the Tiki category hierarchy.

Input:
    Root category ID and Category API.

Output:
    - Original category response in JSON format.
    - Flattened category hierarchy in CSV format.
    - Leaf categories in CSV format for book collection.
"""

import json

import pandas as pd
import requests

from config import (
    CATEGORY_API,
    ROOT_CATEGORY_ID,
    ROOT_CATEGORY_NAME,
    CATEGORY_JSON,
    CATEGORY_CSV,
    LEAF_CATEGORY_CSV,
    CATEGORY_MAPPING_JSON,
    TIMEOUT,
    HEADERS
)


# ==================================================
# FETCH CATEGORY DATA
# ==================================================

def fetch_categories():
    params = {
        "include": "children",
        "parent_id": ROOT_CATEGORY_ID
    }

    response = requests.get(
        CATEGORY_API,
        params=params,
        headers=HEADERS,
        timeout=TIMEOUT
    )

    # Display response information
    print(f"Request URL: {response.url}")
    print(f"Status code: {response.status_code}")

    if not response.ok:
        print(f"Response: {response.text[:500]}")

    response.raise_for_status()

    return response.json()


# ==================================================
# DEPTH-FIRST SEARCH
# ==================================================

def dfs_categories(
    nodes,
    parent_id=ROOT_CATEGORY_ID,
    level=1,
    path=ROOT_CATEGORY_NAME
):
    records = []

    for node in nodes:
        children = node.get("children") or []

        category_id = node["id"]
        category_name = node["name"]

        current_path = f"{path} > {category_name}"

        records.append({
            "category_id": category_id,
            "category_name": category_name,
            "parent_id": parent_id,
            "url_key": node.get("url_key"),
            "level": level,
            "category_path": current_path,
            "children_count": len(children),
            "is_leaf": len(children) == 0
        })

        if children:
            records.extend(
                dfs_categories(
                    children,
                    parent_id=category_id,
                    level=level + 1,
                    path=current_path
                )
            )

    return records


# ==================================================
# CATEGORY COLLECTION PIPELINE
# ==================================================

def collect_categories():

    # Create output directories
    CATEGORY_JSON.parent.mkdir(parents=True, exist_ok=True)
    CATEGORY_CSV.parent.mkdir(parents=True, exist_ok=True)

    # Fetch category data
    data = fetch_categories()

    # Save the original API response
    with open(CATEGORY_JSON, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=4
        )

    # Flatten the category hierarchy
    records = dfs_categories(data["data"])

    if not records:
        raise ValueError("No categories were found.")

    df = pd.DataFrame(records)

    # Extract leaf categories
    df_leaf = df[df["is_leaf"]].copy()

    # Save processed category data
    df.to_csv(
        CATEGORY_CSV,
        index=False,
        encoding="utf-8-sig"
    )

    df_leaf.to_csv(
        LEAF_CATEGORY_CSV,
        index=False,
        encoding="utf-8-sig"
    )

    # Display collection summary
    print(f"Total categories: {len(df)}")
    print(f"Leaf categories: {len(df_leaf)}")

    # Generate category lookup mapping
    save_category_mapping(df)

    return df_leaf

# ==================================================
# CATEGORY MAPPING
# ==================================================

# ==================================================
# CATEGORY MAPPING
# ==================================================

def save_category_mapping(df):
    """Create and save a sorted category ID-to-name mapping."""

    category_mapping = dict(
        zip(
            df["category_id"].astype(str),
            df["category_name"]
        )
    )

    # Include the root category
    category_mapping[str(ROOT_CATEGORY_ID)] = ROOT_CATEGORY_NAME

    # Sort category IDs in ascending numerical order
    category_mapping = dict(
        sorted(category_mapping.items(), key=lambda x: int(x[0]))
    )

    # Save category mapping
    with open(CATEGORY_MAPPING_JSON, "w", encoding="utf-8") as f:
        json.dump(
            category_mapping,
            f,
            ensure_ascii=False,
            indent=4
        )

    return category_mapping
