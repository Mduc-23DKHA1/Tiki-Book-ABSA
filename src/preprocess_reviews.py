
"""
Tiki Book Review Preprocessing
==============================

Version: 0.1

Prepare candidate review texts for Vietnamese ABSA.

Processing stages:
    1. Inspect duplicate review identifiers.
    2. Exclude empty content.
    3. Extract text quality features.
    4. Apply experimental filtering rules.
    5. Normalize Unicode and whitespace.
    6. Identify duplicate normalized content.
    7. Export candidate corpus and traceability mapping.
    8. Generate preprocessing metadata.

Original raw files remain unchanged.
"""

from pathlib import Path
from datetime import datetime
from time import perf_counter
from importlib.metadata import version

import hashlib
import json
import re
import unicodedata

import pandas as pd
import numpy as np
import emoji
import yaml

from tqdm import tqdm

# Support execution from project root:
# python -m src.preprocess_reviews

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
# CONSTANTS
# ==================================================

EXPECTED_RAW_REVIEWS = 1_444_873

SELECTED_COLUMNS = [
    "review_id",
    "product_id",
    "customer_id",
    "category_id",
    "rating",
    "content"
]

URL_PATTERN = r"(?:https?://|www\.)[^\s<>]+"

tqdm.pandas()


# ==================================================
# TEXT NORMALIZATION
# ==================================================

def normalize_content(text):

    text = unicodedata.normalize(
        PREPROCESS_UNICODE_FORM,
        text
    )

    # Handle invisible formatting characters
    text = text.replace("\u200B", " ")
    text = text.replace("\uFEFF", "")

    # Normalize whitespace and line separators
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def generate_content_key(text):

    if PREPROCESS_DEDUP_METHOD == "casefold":
        return text.casefold()

    elif PREPROCESS_DEDUP_METHOD == "normalized":
        return text

    raise ValueError(
        "Unsupported deduplication method: "
        f"{PREPROCESS_DEDUP_METHOD}"
    )


def generate_content_id(text):

    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


# ==================================================
# LOAD DATA
# ==================================================

def load_reviews():

    print("\n[01] Loading raw reviews...")

    df = pd.read_csv(
        PREPROCESS_INPUT,
        usecols=SELECTED_COLUMNS,
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
        on_bad_lines="error"
    )

    df.insert(
        0,
        "source_row",
        np.arange(len(df), dtype=np.int64)
    )

    df["rating"] = pd.to_numeric(
        df["rating"],
        errors="raise"
    )

    if not df["rating"].isin([1, 2, 3, 4, 5]).all():
        raise ValueError("Invalid rating detected.")

    print(f"Loaded reviews: {len(df):,}")

    if len(df) != EXPECTED_RAW_REVIEWS:
        print(
            "[WARNING] Raw record count differs "
            "from the audited collection."
        )

    return df


# ==================================================
# DUPLICATE REVIEW ID INSPECTION
# ==================================================

def inspect_review_ids(df):

    print("\n[02] Inspecting review identifiers...")

    repeated = df.loc[
        df["review_id"].duplicated(keep=False)
    ]

    conflicting_ids = set()

    for review_id, group in repeated.groupby(
        "review_id"
    ):

        # Compare fields relevant to ABSA and traceability.
        if len(
            group[SELECTED_COLUMNS].drop_duplicates()
        ) > 1:
            conflicting_ids.add(review_id)

    conflict_mask = df["review_id"].isin(
        conflicting_ids
    )

    duplicate_mask = (
        df["review_id"].duplicated(keep="first")
        & ~conflict_mask
    )

    print(
        f"Conflicting review IDs: "
        f"{len(conflicting_ids):,}"
    )

    print(
        f"Redundant review ID rows: "
        f"{duplicate_mask.sum():,}"
    )

    return conflict_mask, duplicate_mask


# ==================================================
# TEXT FEATURE EXTRACTION
# ==================================================

def extract_features(df):

    print("\n[04] Extracting text quality features...")

    df = df.copy()

    # Match the definitions used in raw EDA.
    df["char_count"] = df["content"].str.len()

    df["word_count"] = (
        df["content"].str.split().str.len()
    )

    df["emoji_count"] = (
        df["content"]
        .progress_apply(emoji.emoji_count)
    )

    df["text_unit_count"] = (
        df["content"]
        .progress_apply(
            lambda text: len(
                emoji.replace_emoji(
                    text,
                    replace=" "
                ).split()
            )
        )
    )

    total_units = (
        df["text_unit_count"]
        + df["emoji_count"]
    )

    df["emoji_ratio"] = (
        df["emoji_count"]
        / total_units.replace(0, np.nan)
    ).fillna(0)

    df["has_url"] = (
        df["content"]
        .str.contains(
            URL_PATTERN,
            flags=re.IGNORECASE,
            regex=True,
            na=False
        )
    )

    df["has_replacement_character"] = (
        df["content"].str.contains(
            "\uFFFD",
            regex=False
        )
    )

    return df


# ==================================================
# FILTERING RULES
# ==================================================

def apply_filtering_rules(df):

    print("\n[05] Applying filtering rules...")

    rules = {
        "short_review": (
            df["word_count"] < PREPROCESS_MIN_WORDS
        ),

        "long_review": (
            df["char_count"] > PREPROCESS_MAX_CHARS
        )
    }

    if PREPROCESS_EXCLUDE_URL:
        rules["contains_url"] = df["has_url"]

    if PREPROCESS_EXCLUDE_EMOJI_ONLY:
        rules["emoji_only"] = (
            (df["text_unit_count"] == 0)
            & (df["emoji_count"] > 0)
        )

    rules["excessive_emoji_ratio"] = (
        df["emoji_ratio"] >
        PREPROCESS_MAX_EMOJI_RATIO
    )

    active = pd.Series(
        True,
        index=df.index
    )

    primary_reason = pd.Series(
        "",
        index=df.index,
        dtype="object"
    )

    all_reasons = pd.Series(
        "",
        index=df.index,
        dtype="object"
    )

    statistics = []

    for reason, failed_mask in rules.items():

        newly_excluded = active & failed_mask

        primary_reason.loc[
            newly_excluded
        ] = reason

        all_reasons.loc[failed_mask] = (
            all_reasons.loc[failed_mask]
            + reason
            + ";"
        )

        active &= ~failed_mask

        statistics.append({
            "rule": reason,
            "affected_independently": int(
                failed_mask.sum()
            ),
            "removed_at_step": int(
                newly_excluded.sum()
            ),
            "remaining": int(active.sum())
        })

        print(
            f"{reason:<25}"
            f"removed={newly_excluded.sum():>9,}"
            f" | remaining={active.sum():>9,}"
        )

    df["exclusion_reason"] = primary_reason

    df["all_exclusion_reasons"] = (
        all_reasons.str.rstrip(";")
    )

    candidates = df.loc[active].copy()

    excluded = df.loc[~active].copy()

    return candidates, excluded, statistics


# ==================================================
# NORMALIZATION AND DEDUPLICATION
# ==================================================

def normalize_and_deduplicate(df):

    print("\n[06] Normalizing candidate reviews...")

    df = df.copy()

    df["normalized_content"] = (
        df["content"]
        .progress_apply(normalize_content)
    )

    modified_count = int(
        df["content"]
        .ne(df["normalized_content"])
        .sum()
    )

    df["content_key"] = (
        df["normalized_content"]
        .apply(generate_content_key)
    )

    df["content_id"] = (
        df["content_key"]
        .apply(generate_content_id)
    )

    print("\n[07] Identifying duplicate content...")

    # Deterministic representative selection:
    # retain the first occurrence in the source file.
    df = df.sort_values(
        "source_row",
        kind="stable"
    )

    df["content_frequency"] = (
        df.groupby("content_key")["content_key"]
        .transform("size")
    )

    df["rating_variants"] = (
        df.groupby("content_key")["rating"]
        .transform("nunique")
    )

    df["rating_mismatch"] = (
        df["rating_variants"] > 1
    )

    df["representative_review_id"] = (
        df.groupby("content_key")["review_id"]
        .transform("first")
    )

    df["is_representative"] = (
        ~df["content_key"].duplicated(
            keep="first"
        )
    )

    # Preserve all candidate-to-content relationships.
    mapping = df[[
        "source_row",
        "review_id",
        "product_id",
        "customer_id",
        "category_id",
        "rating",
        "content_id",
        "representative_review_id",
        "is_representative",
        "content_frequency",
        "rating_variants"
    ]].copy()

    duplicates = df.loc[
        ~df["is_representative"]
    ].copy()

    duplicates["exclusion_reason"] = (
        "duplicate_normalized_content"
    )

    duplicates["all_exclusion_reasons"] = (
        "duplicate_normalized_content"
    )

    clean = df.loc[
        df["is_representative"]
    ].copy()

    # Preserve the original review text for traceability.
    clean = clean.rename(
        columns={"content": "raw_content"}
    )

    clean["content"] = clean["normalized_content"]

    # Recalculate features on the final text.
    clean["char_count"] = (
        clean["content"].str.len()
    )

    clean["word_count"] = (
        clean["content"].str.split().str.len()
    )

    clean["emoji_count"] = (
        clean["content"].apply(emoji.emoji_count)
    )

    clean["text_unit_count"] = (
        clean["content"].apply(
            lambda text: len(
                emoji.replace_emoji(
                    text,
                    replace=" "
                ).split()
            )
        )
    )

    total_units = (
        clean["text_unit_count"]
        + clean["emoji_count"]
    )

    clean["emoji_ratio"] = (
        clean["emoji_count"]
        / total_units.replace(0, np.nan)
    ).fillna(0)

    # A normalization change may affect eligibility.
    # Flag instead of silently deleting such reviews.
    clean["requires_threshold_review"] = (
        (clean["word_count"] < PREPROCESS_MIN_WORDS)
        | (clean["char_count"] > PREPROCESS_MAX_CHARS)
        | (
            clean["emoji_ratio"]
            > PREPROCESS_MAX_EMOJI_RATIO
        )
    )

    clean = clean[[
        "content_id",
        "source_row",
        "review_id",
        "product_id",
        "customer_id",
        "category_id",
        "rating",
        "raw_content",
        "content",
        "char_count",
        "word_count",
        "emoji_count",
        "text_unit_count",
        "emoji_ratio",
        "content_frequency",
        "rating_variants",
        "rating_mismatch",
        "has_replacement_character",
        "requires_threshold_review"
    ]]

    return clean, duplicates, mapping, modified_count


# ==================================================
# OUTPUT HELPERS
# ==================================================

def write_csv(df, path):

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp_path = path.with_suffix(".csv.tmp")

    try:

        df.to_csv(
            temp_path,
            index=False,
            encoding="utf-8-sig",
            lineterminator="\r\n"
        )

        temp_path.replace(path)

    finally:

        temp_path.unlink(missing_ok=True)


def write_yaml(data, path):

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temp_path = path.with_suffix(".yaml.tmp")

    try:

        with open(
            temp_path,
            "w",
            encoding="utf-8"
        ) as file:

            yaml.safe_dump(
                data,
                file,
                allow_unicode=True,
                sort_keys=False
            )

        temp_path.replace(path)

    finally:

        temp_path.unlink(missing_ok=True)


def rating_distribution(df):

    counts = df["rating"].value_counts()

    return {
        int(rating): int(counts.get(rating, 0))
        for rating in range(1, 6)
    }


# ==================================================
# MAIN PREPROCESSING PIPELINE
# ==================================================

def preprocess_reviews():

    start_time = perf_counter()

    print("=" * 65)
    print("TIKI REVIEW PREPROCESSING")
    print(f"VERSION: {PREPROCESS_VERSION}")
    print("=" * 65)

    raw = load_reviews()

    total_raw = len(raw)

    raw_rating = rating_distribution(raw)

    conflict_mask, duplicate_id_mask = (
        inspect_review_ids(raw)
    )

    identifier_mask = (
        conflict_mask | duplicate_id_mask
    )

    excluded_ids = raw.loc[
        identifier_mask
    ].copy()

    excluded_ids["exclusion_reason"] = np.where(
        conflict_mask.loc[excluded_ids.index],
        "conflicting_review_id",
        "duplicate_review_id"
    )

    excluded_ids["all_exclusion_reasons"] = (
        excluded_ids["exclusion_reason"]
    )

    # ----------------------------------------------
    # Remove unresolved or redundant identifiers
    # ----------------------------------------------

    working = raw.loc[
        ~identifier_mask
    ].copy()

    print("\n[03] Selecting non-empty content...")

    empty_mask = (
        working["content"].str.strip().eq("")
    )

    excluded_empty = working.loc[
        empty_mask
    ].copy()

    excluded_empty["exclusion_reason"] = (
        "empty_content"
    )

    excluded_empty["all_exclusion_reasons"] = (
        "empty_content"
    )

    text = working.loc[
        ~empty_mask
    ].copy()

    text_count = len(text)

    text_rating = rating_distribution(text)

    print(f"Empty content : {len(excluded_empty):,}")
    print(f"With content  : {text_count:,}")

    del raw, working

    # ----------------------------------------------
    # Extract features and apply filters
    # ----------------------------------------------

    text = extract_features(text)

    candidates, excluded_rules, filter_stats = (
        apply_filtering_rules(text)
    )

    candidate_count = len(candidates)

    candidate_rating = rating_distribution(
        candidates
    )

    del text

    # ----------------------------------------------
    # Normalize and deduplicate
    # ----------------------------------------------

    clean, excluded_duplicates, mapping, modified = (
        normalize_and_deduplicate(candidates)
    )

    del candidates

    excluded = pd.concat(
        [
            excluded_ids,
            excluded_empty,
            excluded_rules,
            excluded_duplicates
        ],
        ignore_index=True,
        sort=False
    )

    total_clean = len(clean)
    total_excluded = len(excluded)

    # ----------------------------------------------
    # Validate output
    # ----------------------------------------------

    print("\n[08] Validating preprocessing results...")

    assert total_raw == (
        total_clean + total_excluded
    ), "Record accounting mismatch."

    assert clean["review_id"].is_unique

    assert clean["content_id"].is_unique

    assert clean["content"].str.strip().ne("").all()

    assert len(mapping) == candidate_count

    assert int(
        mapping["is_representative"].sum()
    ) == total_clean

    assert mapping["content_id"].isin(
        clean["content_id"]
    ).all()

    output_rows = pd.concat(
        [
            clean["source_row"],
            excluded["source_row"]
        ],
        ignore_index=True
    )

    assert output_rows.is_unique

    assert len(output_rows) == total_raw

    print("[PASS] Record accounting.")
    print("[PASS] Unique review identifiers.")
    print("[PASS] Unique content identifiers.")
    print("[PASS] Source mapping consistency.")

    # ----------------------------------------------
    # Export output files
    # ----------------------------------------------

    print("\n[09] Exporting datasets...")

    write_csv(clean, PREPROCESS_OUTPUT)

    write_csv(
        excluded,
        PREPROCESS_EXCLUDED
    )

    write_csv(
        mapping,
        PREPROCESS_MAPPING
    )

    # ----------------------------------------------
    # Metadata generation
    # ----------------------------------------------

    elapsed = perf_counter() - start_time

    exclusion_counts = {
        str(reason): int(count)
        for reason, count in (
            excluded["exclusion_reason"]
            .value_counts()
            .items()
        )
    }

    metadata = {

        "preprocessing": {

            "version": str(PREPROCESS_VERSION),

            "status": "experimental",

            "generated_at": (
                datetime.now()
                .astimezone()
                .isoformat()
            ),

            "configuration": {

                "minimum_words": int(
                    PREPROCESS_MIN_WORDS
                ),

                "maximum_characters": int(
                    PREPROCESS_MAX_CHARS
                ),

                "maximum_emoji_ratio": float(
                    PREPROCESS_MAX_EMOJI_RATIO
                ),

                "unicode_normalization": (
                    PREPROCESS_UNICODE_FORM
                ),

                "deduplication": (
                    PREPROCESS_DEDUP_METHOD
                ),

                "exclude_url": bool(
                    PREPROCESS_EXCLUDE_URL
                ),

                "exclude_emoji_only": bool(
                    PREPROCESS_EXCLUDE_EMOJI_ONLY
                ),

                "filter_measurement": (
                    "before_normalization"
                ),

                "word_count_definition": (
                    "Whitespace-separated units"
                ),

                "representative_selection": (
                    "first_source_occurrence"
                )
            },

            "record_counts": {

                "raw_reviews": total_raw,

                "identifier_excluded": int(
                    identifier_mask.sum()
                ),

                "empty_content": int(
                    len(excluded_empty)
                ),

                "non_empty_content": text_count,

                "after_filtering": candidate_count,

                "normalized_modified": int(
                    modified
                ),

                "duplicate_content_excluded": int(
                    len(excluded_duplicates)
                ),

                "clean_reviews": total_clean,

                "excluded_reviews": total_excluded,

                "mapping_rows": int(len(mapping)),

                "retention_pct_raw": (
                    total_clean / total_raw * 100
                ),

                "retention_pct_text": (
                    total_clean / text_count * 100
                )
            },

            "filtering_steps": filter_stats,

            "exclusion_reasons": exclusion_counts,

            "rating_distribution": {

                "raw": raw_rating,

                "non_empty_content": text_rating,

                "after_filtering": candidate_rating,

                "representatives": (
                    rating_distribution(clean)
                )
            },

            "quality_flags": {

                "mixed_rating_content_groups": int(
                    clean["rating_mismatch"].sum()
                ),

                "replacement_character_reviews": int(
                    clean[
                        "has_replacement_character"
                    ].sum()
                ),

                "requires_threshold_review": int(
                    clean[
                        "requires_threshold_review"
                    ].sum()
                )
            },

            "validation": {
                "record_accounting": "PASS",
                "unique_review_ids": "PASS",
                "unique_content_ids": "PASS",
                "source_mapping": "PASS",
                "semantic_quality": "PENDING",
                "spam_validation": "PENDING"
            },

            "dependencies": {
                "pandas": version("pandas"),
                "emoji": version("emoji"),
                "pyyaml": version("pyyaml")
            },

            "runtime_seconds": round(elapsed, 2)
        }
    }

    write_yaml(
        metadata,
        PREPROCESS_METADATA
    )

    # ----------------------------------------------
    # Final summary
    # ----------------------------------------------

    print("\n" + "=" * 65)
    print("PREPROCESSING SUMMARY")
    print("=" * 65)

    print(f"Raw reviews      : {total_raw:,}")
    print(f"Non-empty content: {text_count:,}")
    print(f"After filtering  : {candidate_count:,}")
    print(f"Normalized rows  : {modified:,}")
    print(f"Duplicate content: {len(excluded_duplicates):,}")
    print(f"Clean reviews    : {total_clean:,}")
    print(f"Excluded reviews : {total_excluded:,}")
    print(f"Mapping rows     : {len(mapping):,}")
    print(f"Retention (raw)  : {total_clean / total_raw:.4%}")
    print(f"Elapsed time     : {elapsed:,.2f}s")

    print("\n[PASS] Raw record accounting verified.")
    print("[DONE] Experimental preprocessing completed.")

    print("=" * 65)

    return metadata


# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    preprocess_reviews()
