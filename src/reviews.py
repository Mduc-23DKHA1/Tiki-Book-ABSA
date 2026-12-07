"""Collect Tiki book reviews with durable page-level checkpoints.

Input: consolidated books.csv. Output: category CSV files and a local
SQLite checkpoint database. Each product is requested once; its reviews are
exported to every category the product belongs to (EXPORT_ALL_CATEGORIES).
Review rows and progress are committed together after each successful page.
Terminal and deferred product errors are appended to a separate metadata CSV.

Optional config.py settings (all have defaults):
    REVIEWS_DIR, REQUEST_DELAY, MAX_RETRIES, SKIP_ZERO_REVIEWS,
    EXPORT_ALL_CATEGORIES (True), SAVE_INVALID_BODIES (True),
    MAX_PRODUCT_RETRIES (3), PILOT_PRODUCT_ID, PILOT_SELLER_PARAMS,
    CATEGORY_MAPPING_JSON, CATEGORY_CSV
"""

import csv
import json
import os
import random
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import pandas as pd
import requests
from tqdm import tqdm

import config as cfg


# ==================================================
# SETTINGS AND OUTPUT SCHEMA
# ==================================================

TZ = timezone(timedelta(hours=7))
REVIEW_LIMIT = 20
REVIEW_PARAMS = {
    "include": "comments,contribute_info,attribute_vote_summary",
    "sort": "score|desc,id|desc,stars|all",
}
REVIEWS_DIR = getattr(cfg, "REVIEWS_DIR", cfg.RAW_DIR / "reviews")
CHECKPOINT_DB = cfg.METADATA_DIR / "reviews_checkpoint.sqlite3"
CHECKPOINT_CSV = cfg.METADATA_DIR / "reviews_checkpoint.csv"
ERROR_LOG_CSV = cfg.METADATA_DIR / "reviews_errors.csv"
LOCK_FILE = cfg.METADATA_DIR / "reviews_checkpoint.lock"
DEBUG_DIR = cfg.METADATA_DIR / "invalid_responses"

SKIP_ZERO_REVIEWS = getattr(cfg, "SKIP_ZERO_REVIEWS", True)
EXPORT_ALL_CATEGORIES = getattr(cfg, "EXPORT_ALL_CATEGORIES", True)
SAVE_INVALID_BODIES = getattr(cfg, "SAVE_INVALID_BODIES", True)
MAX_PRODUCT_RETRIES = int(getattr(cfg, "MAX_PRODUCT_RETRIES", 3))
MAX_CONSECUTIVE_RESPONSE_FAILURES = 5
MAX_DEBUG_FILES = 20
MISMATCH_RATIO = 0.8

STATS = {
    "requests": 0,
    "reviews": 0,
    "retries": 0,
    "api_time": 0.0,
    "started_at": 0.0,
}

# Products in these statuses are never requested again.
ACTIVE_FILTER = "status NOT IN ('completed','skipped_zero','unavailable')"

REVIEW_COLUMNS = [
    "review_id", "product_id", "spid", "seller_id", "seller_name",
    "customer_id", "title", "content", "rating", "status", "score",
    "new_score", "thank_count", "comment_count", "image_count",
    "customer_region", "is_purchased", "customer_created_at",
    "customer_total_reviews", "customer_total_thanks", "purchased_at",
    "created_at", "review_created_date", "delivery_date", "delivery_rating",
    "vote_attributes", "product_attributes", "category_id", "page",
    "page_position", "collected_at",
]


# ==================================================
# EXCEPTIONS
# ==================================================

class CollectionBlocked(RuntimeError):
    """Stop the run when access is denied or requests repeatedly fail."""


class ProductUnavailable(RuntimeError):
    """The product no longer exists (HTTP 404/410); do not request it again."""


class ProductResponseBlocked(RuntimeError):
    """Defer a product whose response is unavailable or invalid."""


class EmptyFirstPage(ProductResponseBlocked):
    """Page 1 is empty although the listing says the product has reviews."""


class ProductPaginationBlocked(RuntimeError):
    """Defer a product without stopping the collection pipeline."""


# ==================================================
# HTTP REQUESTS
# ==================================================

def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def retry_after(response):
    value = response.headers.get("Retry-After")
    if not value:
        return 0
    try:
        return max(0, float(value))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


def with_request_info(exc, requested_at, response, attempt):
    """Attach request diagnostics without storing response bodies."""
    exc.requested_at = requested_at
    exc.http_status = response.status_code if response is not None else None
    exc.content_type = response.headers.get("Content-Type") if response is not None else None
    exc.response_bytes = len(response.content) if response is not None else None
    exc.attempt = attempt
    return exc


def parse_payload(response):
    """Parse JSON regardless of Content-Type; tolerate a UTF-8 BOM.

    Some endpoints answer with a text/html Content-Type even though the
    body is JSON (it opens fine in a browser), so the header is ignored.
    """
    try:
        payload = json.loads(response.content.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None, "Response is not valid JSON"
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return payload, None
    return None, "Unexpected review response structure"


def save_invalid_body(response, product_id, page):
    """Keep a few invalid responses as .html so they can be opened in a browser."""
    if not SAVE_INVALID_BODIES or response is None:
        return
    try:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        if sum(1 for _ in DEBUG_DIR.iterdir()) >= MAX_DEBUG_FILES:
            return
        name = f"{product_id}_p{page}_{datetime.now(TZ):%Y%m%d_%H%M%S}_http{response.status_code}.html"
        (DEBUG_DIR / name).write_bytes(response.content[:200_000])
    except OSError:
        pass


def fetch_reviews(session, product_id, page, extra=None):
    """Fetch a valid review response with bounded retries and backoff.

    Returns (payload, requested_at, collected_at).
    """
    params = {**REVIEW_PARAMS, "product_id": product_id,
              "limit": REVIEW_LIMIT, "page": page, **(extra or {})}
    # delay = max(0.5, float(getattr(cfg, "REQUEST_DELAY", 1)))
    delay = 0.05
    attempts = max(1, int(getattr(cfg, "MAX_RETRIES", 3)))

    for attempt in range(attempts):
        invalid_response = False
        response = None
        # wait = max(5, delay) * 2 ** attempt
        wait = 0.05 * 2 ** attempt
        requested_at = now()

        STATS["requests"] += 1
        start = time.perf_counter()

        try:
            response = session.get(
                cfg.REVIEW_API, params=params, timeout=cfg.TIMEOUT
            )
        except (requests.ConnectionError, requests.Timeout) as exc:
            STATS["api_time"] += time.perf_counter() - start
            message = f"Network error: {exc}"
        else:
            STATS["api_time"] += time.perf_counter() - start
            status = response.status_code
            if status in (401, 403):
                raise with_request_info(CollectionBlocked(
                    f"HTTP {status}; access denied. Stop and verify permission."
                ), requested_at, response, attempt + 1)
            if status in (404, 410):
                raise with_request_info(ProductUnavailable(
                    f"HTTP {status} for product {product_id}, page {page}."
                ), requested_at, response, attempt + 1)
            if status in (408, 425, 429) or status >= 500:
                message = f"HTTP {status}"
                wait = max(wait, retry_after(response))
                if status == 429:
                    wait = max(wait, 60)
            elif not response.ok:
                # Other 4xx: treat as a problem with this product only.
                raise with_request_info(ProductResponseBlocked(
                    f"HTTP {status} for product {product_id}, page {page}."
                ), requested_at, response, attempt + 1)
            else:
                payload, message = parse_payload(response)
                if payload is not None:
                    stamp = now()
                    time.sleep(delay * random.uniform(0.8, 1.2))
                    return payload, requested_at, stamp

                # Log response metadata without exposing customer review content.
                content_type = response.headers.get("Content-Type", "unknown")
                tqdm.write(
                    f"[INVALID RESPONSE] Product {product_id}, page {page} | "
                    f"HTTP {status} | Content-Type: {content_type} | "
                    f"Body length: {len(response.content)} bytes | {message}"
                )
                save_invalid_body(response, product_id, page)
                body = response.text.lower() if message == "Response is not valid JSON" else ""
                if any(marker in body for marker in (
                    "access denied", "captcha", "forbidden", "too many requests"
                )):
                    raise with_request_info(CollectionBlocked(
                        f"Possible access restriction for product {product_id}, page {page}."
                    ), requested_at, response, attempt + 1)
                invalid_response = True
                # wait = max(wait, 10, retry_after(response))
                wait = max(wait, 0.05, retry_after(response))

        if attempt + 1 == attempts:
            if invalid_response:
                raise with_request_info(ProductResponseBlocked(
                    f"Product {product_id}, page {page}: {message}; "
                    f"failed after {attempts} attempts."
                ), requested_at, response, attempt + 1)
            raise with_request_info(CollectionBlocked(
                f"Product {product_id}, page {page}: {message}; "
                f"failed after {attempts} attempts. Check API access before resuming."
            ), requested_at, response, attempt + 1)
        wait *= random.uniform(1.0, 1.2)
        tqdm.write(
            f"[RETRY] Product {product_id}, page {page}: {message}; "
            f"attempt {attempt + 1}/{attempts}, waiting {wait:.1f}s"
        )

        STATS["retries"] += 1
        time.sleep(wait)


# ==================================================
# ATTRIBUTE EXTRACTION
# ==================================================

def as_dict(value):
    return value if isinstance(value, dict) else {}


def serialize(value):
    return None if value is None else json.dumps(value, ensure_ascii=False)


def extract_review(review, product_id, category_id, page, position, collected_at):
    creator = as_dict(review.get("created_by"))
    summary = as_dict(as_dict(creator.get("contribute_info")).get("summary"))
    seller = as_dict(review.get("seller"))
    timeline = as_dict(review.get("timeline"))
    images = review.get("images")
    review_id = int(review["id"])
    if review_id <= 0:
        raise ValueError("Invalid review ID.")
    actual_product = review.get("product_id")
    if actual_product is not None and int(actual_product) != product_id:
        raise ValueError("Review product ID does not match the requested product.")
    return {
        "review_id": review_id,
        "product_id": product_id,
        "spid": review.get("spid"),
        "seller_id": seller.get("id"),
        "seller_name": seller.get("name"),
        "customer_id": review.get("customer_id") if review.get("customer_id") is not None else creator.get("id"),
        "title": review.get("title"),
        "content": review.get("content"),
        "rating": review.get("rating"),
        "status": review.get("status"),
        "score": review.get("score"),
        "new_score": review.get("new_score"),
        "thank_count": review.get("thank_count"),
        "comment_count": review.get("comment_count"),
        "image_count": len(images) if isinstance(images, list) else None,
        "customer_region": creator.get("region"),
        "is_purchased": creator.get("purchased"),
        "customer_created_at": creator.get("created_time"),
        "customer_total_reviews": summary.get("total_review"),
        "customer_total_thanks": summary.get("total_thank"),
        "purchased_at": creator.get("purchased_at"),
        "created_at": review.get("created_at"),
        "review_created_date": timeline.get("review_created_date"),
        "delivery_date": timeline.get("delivery_date"),
        "delivery_rating": serialize(review.get("delivery_rating")),
        "vote_attributes": serialize(review.get("vote_attributes")),
        "product_attributes": serialize(review.get("product_attributes")),
        "category_id": category_id,
        "page": page,
        "page_position": position,
        "collected_at": collected_at,
    }


# ==================================================
# PROCESS LOCK
# ==================================================

def acquire_lock():
    """Prevent two collector processes from writing the same checkpoint."""
    cfg.METADATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise CollectionBlocked(
            f"Lock file {LOCK_FILE} exists, so another run may be active. "
            "If no other run is active (for example after a crash), delete it and retry."
        ) from None
    with os.fdopen(fd, "w") as file:
        file.write(f"{os.getpid()} {now()}\n")


def release_lock():
    try:
        LOCK_FILE.unlink()
    except FileNotFoundError:
        pass


# ==================================================
# INPUT AND TRANSACTIONAL CHECKPOINT
# ==================================================

def open_checkpoint():
    cfg.METADATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CHECKPOINT_DB, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS progress (
            product_id INTEGER PRIMARY KEY,
            category_id INTEGER NOT NULL,
            expected_reviews INTEGER,
            next_page INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'pending',
            updated_at TEXT,
            error_message TEXT,
            retries INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS reviews (
            product_id INTEGER NOT NULL,
            review_id INTEGER NOT NULL,
            category_id INTEGER NOT NULL,
            page INTEGER NOT NULL,
            position INTEGER NOT NULL,
            record TEXT NOT NULL,
            PRIMARY KEY (product_id, review_id)
        );
        CREATE INDEX IF NOT EXISTS review_category_idx ON reviews(category_id, product_id, page, position);
        CREATE TABLE IF NOT EXISTS product_categories (
            product_id INTEGER NOT NULL,
            category_id INTEGER NOT NULL,
            PRIMARY KEY (product_id, category_id)
        );
        CREATE INDEX IF NOT EXISTS product_category_idx ON product_categories(category_id, product_id);
        CREATE TABLE IF NOT EXISTS export_state (
            category_id INTEGER PRIMARY KEY,
            exported_rows INTEGER NOT NULL
        );
    """)
    # Upgrade databases created by the previous version of this script.
    columns = {row["name"] for row in db.execute("PRAGMA table_info(progress)")}
    if "retries" not in columns:
        with db:
            db.execute("ALTER TABLE progress ADD COLUMN retries INTEGER NOT NULL DEFAULT 0")
    return db


def to_flag(series):
    """Map is_ad values (0/1, True/False, strings) to 0/1; unknown becomes 2."""
    text = series.astype("string").str.strip().str.lower()
    mapped = text.map({"1": 1, "1.0": 1, "true": 1, "0": 0, "0.0": 0, "false": 0})
    return pd.to_numeric(mapped, errors="coerce").fillna(2)


def prepare_products(db):
    books = pd.read_csv(cfg.BOOKS_GROUPED_CSV, usecols=["product_id", "category_id", "review_count", "is_ad"])
    if books[["product_id", "category_id"]].isna().any().any():
        raise ValueError("Missing product or category ID in books.csv.")
    books["product_id"] = books["product_id"].astype("int64")
    books["category_id"] = books["category_id"].astype("int64")
    books["review_count"] = pd.to_numeric(books["review_count"], errors="coerce")
    expected = books.groupby("product_id")["review_count"].max()
    # Prefer an organic listing; use the lowest category ID as a deterministic tie-breaker.
    books["ad_order"] = to_flag(books["is_ad"])
    unique = books.sort_values(["ad_order", "category_id"], kind="stable").drop_duplicates("product_id")
    pairs = books[["product_id", "category_id"]].drop_duplicates()

    rows = []
    for book in unique.itertuples(index=False):
        count = expected.loc[book.product_id]
        count = None if pd.isna(count) else int(count)
        rows.append((int(book.product_id), int(book.category_id), count, now()))
    with db:
        db.executemany(
            "INSERT INTO progress(product_id,category_id,expected_reviews,status,updated_at) VALUES(?,?,?,'pending',?) "
            "ON CONFLICT(product_id) DO UPDATE SET expected_reviews=excluded.expected_reviews",
            rows)
        db.executemany("INSERT OR IGNORE INTO product_categories VALUES(?,?)",
                       [(int(p), int(c)) for p, c in pairs.itertuples(index=False)])
        if SKIP_ZERO_REVIEWS:
            db.execute("UPDATE progress SET status='skipped_zero' WHERE status='pending' AND expected_reviews=0")
            db.execute("UPDATE progress SET status='pending' WHERE status='skipped_zero' AND COALESCE(expected_reviews,1)>0")
        else:
            db.execute("UPDATE progress SET status='pending' WHERE status='skipped_zero'")
    print(f"Unique input products: {len(rows):,}")
    skipped = db.execute("SELECT COUNT(*) FROM progress WHERE status='skipped_zero'").fetchone()[0]
    print(f"Skipped zero-review products: {skipped:,}")


# ==================================================
# PILOT CHECK: PRODUCT-LEVEL REQUEST SCOPE (OPTIONAL)
# ==================================================

def preflight(session):
    """Compare a product-only request with a seller-specific one.

    Runs only if config.PILOT_PRODUCT_ID is set. PILOT_SELLER_PARAMS is an
    optional dict such as {"spid": 275860915, "seller_id": 1}.
    """
    product_id = getattr(cfg, "PILOT_PRODUCT_ID", None)
    if not product_id:
        return
    seller_params = getattr(cfg, "PILOT_SELLER_PARAMS", None)
    try:
        first, _, _ = fetch_reviews(session, product_id, 1)
        filtered = fetch_reviews(session, product_id, 1, seller_params)[0] if seller_params else None
    except (ProductUnavailable, ProductResponseBlocked) as exc:
        print(f"[PILOT] Skipped: {exc}")
        return
    a = as_dict(first.get("paging"))
    ids_a = {r.get("id") for r in first["data"] if isinstance(r, dict)}
    print(f"[PILOT] Product-only paging: {a}; rows: {len(first['data'])}")
    if filtered is None:
        return
    b = as_dict(filtered.get("paging"))
    ids_b = {r.get("id") for r in filtered["data"] if isinstance(r, dict)}
    print(f"[PILOT] Seller-specific paging: {b}; rows: {len(filtered['data'])}; common IDs: {len(ids_a & ids_b)}")
    if not ids_a and ids_b:
        raise CollectionBlocked("Product-only request returned no reviews but seller-specific request did.")
    for key in ("total", "total_count"):
        try:
            if a.get(key) is not None and b.get(key) is not None and int(a[key]) < int(b[key]):
                raise CollectionBlocked("Product-only request reports fewer reviews than seller-specific request.")
        except (TypeError, ValueError):
            continue
    if ids_a and ids_b and not ids_a.intersection(ids_b):
        raise CollectionBlocked("Pilot review ID sets are disjoint; verify request scope manually.")
    print("[PILOT] No immediate scope contradiction found; this does not prove full coverage.")


# ==================================================
# PAGE COLLECTION
# ==================================================

def collect_product(db, session, task):
    pid, cid, page = task["product_id"], task["category_id"], task["next_page"]
    expected = task["expected_reviews"]
    skipped_bad = 0
    while True:
        payload, requested_at, stamp = fetch_reviews(session, pid, page)
        data = payload["data"]
        paging = as_dict(payload.get("paging"))
        try:
            last_page = int(paging["last_page"]) if paging.get("last_page") is not None else None
        except (TypeError, ValueError):
            last_page = None

        if not data:
            if last_page is not None and page < last_page:
                raise with_request_info(ProductPaginationBlocked(
                    f"Unexpected empty page {page} before last page {last_page} for {pid}."
                ), requested_at, None, None)
            if page == 1 and (expected or 0) > 0:
                raise with_request_info(EmptyFirstPage(
                    f"Empty first page for {pid} although {expected} reviews are expected."
                ), requested_at, None, None)

        records = []
        for position, review in enumerate(data, 1):
            try:
                records.append(extract_review(review, pid, cid, page, position, stamp))
            except (KeyError, TypeError, ValueError, AttributeError):
                skipped_bad += 1
        if data and not records:
            raise with_request_info(ProductResponseBlocked(
                f"Page {page} for {pid}: every review failed validation."
            ), requested_at, None, None)

        completed = not data or (last_page is not None and page >= last_page)
        with db:
            before = db.total_changes
            db.executemany("INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?)", [
                (pid, r["review_id"], cid, page, r["page_position"], json.dumps(r, ensure_ascii=False)) for r in records
            ])
            added = db.total_changes - before
            if records and not added:
                raise with_request_info(ProductPaginationBlocked(
                    f"Page {page} for {pid} contains no new review IDs; possible repeated pagination."
                ), requested_at, None, None)
            warning = None
            if completed:
                collected = db.execute("SELECT COUNT(*) FROM reviews WHERE product_id=?", (pid,)).fetchone()[0]
                notes = []
                if skipped_bad:
                    notes.append(f"{skipped_bad} invalid reviews skipped")
                if expected and collected < expected * MISMATCH_RATIO:
                    notes.append(f"collected {collected} of {expected} expected reviews")
                warning = "; ".join(notes) or None
            db.execute(
                "UPDATE progress SET next_page=?,status=?,updated_at=?,error_message=?,retries=0 WHERE product_id=?",
                (page + 1, "completed" if completed else "in_progress", stamp, warning, pid))
        STATS["reviews"] += added
        
        if completed:
            return cid
        page += 1


# ==================================================
# CSV EXPORTS
# ==================================================

def category_rows(db, cid):
    order = "ORDER BY r.product_id,r.page,r.position"
    if EXPORT_ALL_CATEGORIES:
        return db.execute(
            "SELECT r.record FROM reviews r JOIN product_categories pc ON pc.product_id=r.product_id "
            f"WHERE pc.category_id=? {order}", (cid,))
    return db.execute(f"SELECT r.record FROM reviews r WHERE r.category_id=? {order}", (cid,))


def export_category(db, cid, force=False):
    """Rewrite a category CSV only when its row count changed."""
    REVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    path = REVIEWS_DIR / f"reviews_from_{cid}.csv"
    temp = path.with_suffix(".tmp")
    state = db.execute("SELECT exported_rows FROM export_state WHERE category_id=?", (cid,)).fetchone()
    if EXPORT_ALL_CATEGORIES:
        total = db.execute(
            "SELECT COUNT(*) FROM reviews r JOIN product_categories pc ON pc.product_id=r.product_id "
            "WHERE pc.category_id=?", (cid,)).fetchone()[0]
    else:
        total = db.execute("SELECT COUNT(*) FROM reviews WHERE category_id=?", (cid,)).fetchone()[0]
    if not force and path.exists() and state and state[0] == total:
        return
    if total == 0 and not path.exists():
        return
    written = 0
    with temp.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        for row in category_rows(db, cid):
            record = json.loads(row[0])
            record["category_id"] = cid
            writer.writerow(record)
            written += 1
    temp.replace(path)
    with db:
        db.execute(
            "INSERT INTO export_state(category_id,exported_rows) VALUES(?,?) "
            "ON CONFLICT(category_id) DO UPDATE SET exported_rows=excluded.exported_rows",
            (cid, written))


def export_dirty(db):
    """Export every category whose CSV is missing or out of date."""
    if EXPORT_ALL_CATEGORIES:
        query = "SELECT DISTINCT category_id FROM product_categories ORDER BY category_id"
    else:
        query = "SELECT DISTINCT category_id FROM reviews ORDER BY category_id"
    for row in db.execute(query).fetchall():
        export_category(db, row[0])


def export_checkpoint(db):
    frame = pd.read_sql_query("""
        SELECT p.product_id,p.category_id,p.expected_reviews,
               COALESCE(r.collected_reviews,0) AS collected_reviews,
               p.next_page-1 AS last_completed_page,p.status,p.retries,p.updated_at,p.error_message
        FROM progress p LEFT JOIN (
            SELECT product_id,COUNT(*) AS collected_reviews FROM reviews GROUP BY product_id
        ) r ON p.product_id=r.product_id ORDER BY p.category_id,p.product_id
    """, db)
    temp = CHECKPOINT_CSV.with_suffix(".tmp")
    frame.to_csv(temp, index=False, encoding="utf-8-sig")
    temp.replace(CHECKPOINT_CSV)


# ==================================================
# COLLECTION ERROR LOG
# ==================================================

ERROR_LOG_COLUMNS = [
    "error_at", "requested_at", "product_id", "product_name",
    "category_id", "category_name", "spid", "page",
    "expected_reviews", "collected_reviews", "status",
    "error_type", "error_message", "http_status", "content_type",
    "response_bytes", "attempt", "book_collected_at",
]


def load_error_context():
    """Load book and category lookup data once per collection run."""
    columns = {"product_id", "category_id", "product_name", "spid",
               "is_ad", "collected_at"}
    books = pd.read_csv(cfg.BOOKS_GROUPED_CSV,
                        usecols=lambda column: column in columns,
                        dtype="string", keep_default_na=False)
    if "is_ad" in books:
        books = books.assign(_ad=to_flag(books["is_ad"])).sort_values("_ad", kind="stable")
    lookup = {}
    for book in books.to_dict("records"):
        try:
            key = (int(book["product_id"]), int(book["category_id"]))
        except (KeyError, ValueError, TypeError):
            continue
        lookup.setdefault(key, book)
    category_names = {}
    path = getattr(cfg, "CATEGORY_MAPPING_JSON", cfg.METADATA_DIR / "category_mapping.json")
    try:
        with path.open(encoding="utf-8-sig") as file:
            mapping = json.load(file)
        if isinstance(mapping, dict):
            category_names.update(mapping)
    except (OSError, ValueError):
        pass
    # Fall back to the category table when the mapping is unavailable.
    try:
        categories = pd.read_csv(getattr(cfg, "CATEGORY_CSV", cfg.METADATA_DIR / "categories.csv"),
                                 dtype="string", keep_default_na=False)
        for row in categories.to_dict("records"):
            category_names.setdefault(str(row["category_id"]), row["category_name"])
    except (OSError, ValueError, KeyError):
        pass
    return lookup, category_names


def classify_error(exc):
    """Classify known failures; retain unrecognized errors as other."""
    message = str(exc).lower()
    status = getattr(exc, "http_status", None)
    if isinstance(exc, KeyboardInterrupt):
        return "interrupted"
    if isinstance(exc, ProductUnavailable) or status in (404, 410):
        return "product_unavailable"
    if isinstance(exc, EmptyFirstPage):
        return "empty_first_page"
    if isinstance(exc, ProductPaginationBlocked):
        return "empty_page" if "empty page" in message else "repeated_pagination"
    if status in (401, 403) or "access restriction" in message:
        return "access_denied"
    if status == 429:
        return "rate_limited"
    if status is not None and status >= 500:
        return "server_error"
    if "not valid json" in message or "invalid json" in message:
        return "empty_response" if getattr(exc, "response_bytes", None) == 0 else "invalid_json"
    if "response structure" in message:
        return "invalid_structure"
    if "failed validation" in message:
        return "invalid_review"
    if "network error" in message or isinstance(exc, requests.RequestException):
        return "network_error"
    return "other"


def log_review_error(db, task, exc, status, context):
    """Append a product failure without overwriting earlier events."""
    pid, cid = task["product_id"], task["category_id"]
    books, categories = context
    book = books.get((pid, cid), {})
    progress = db.execute("SELECT next_page,expected_reviews FROM progress WHERE product_id=?", (pid,)).fetchone()
    count = db.execute("SELECT COUNT(*) FROM reviews WHERE product_id=?", (pid,)).fetchone()[0]
    record = {
        "error_at": now(), "requested_at": getattr(exc, "requested_at", None),
        "product_id": pid, "product_name": book.get("product_name"),
        "category_id": cid, "category_name": categories.get(str(cid)),
        "spid": book.get("spid"), "page": progress["next_page"],
        "expected_reviews": progress["expected_reviews"], "collected_reviews": count,
        "status": status, "error_type": classify_error(exc),
        "error_message": str(exc) or type(exc).__name__,
        "http_status": getattr(exc, "http_status", None),
        "content_type": getattr(exc, "content_type", None),
        "response_bytes": getattr(exc, "response_bytes", None),
        "attempt": getattr(exc, "attempt", None),
        "book_collected_at": book.get("collected_at"),
    }
    ERROR_LOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not ERROR_LOG_CSV.exists() or ERROR_LOG_CSV.stat().st_size == 0
    with ERROR_LOG_CSV.open("a", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=ERROR_LOG_COLUMNS)
        if needs_header:
            writer.writeheader()
        writer.writerow(record)
        file.flush()
        os.fsync(file.fileno())


def set_product_status(db, pid, status, message, count_retry=False):
    with db:
        db.execute(
            "UPDATE progress SET status=?,updated_at=?,error_message=?,retries=retries+? "
            "WHERE product_id=? AND status!='completed'",
            (status, now(), message, 1 if count_retry else 0, pid))


# ==================================================
# REVIEW COLLECTION PIPELINE
# ==================================================

def run_collection():
    db = open_checkpoint()
    active_category = None
    try:
        prepare_products(db)
        error_context = load_error_context()
        tasks = db.execute(
            f"SELECT * FROM progress WHERE {ACTIVE_FILTER} AND retries<? ORDER BY category_id,product_id",
            (MAX_PRODUCT_RETRIES,)).fetchall()
        gave_up = db.execute(
            f"SELECT COUNT(*) FROM progress WHERE {ACTIVE_FILTER} AND retries>=?",
            (MAX_PRODUCT_RETRIES,)).fetchone()[0]
        print(f"Pending products: {len(tasks):,}")
        if gave_up:
            print(f"Products retired after {MAX_PRODUCT_RETRIES} deferrals (see reviews_errors.csv): {gave_up:,}")
        # Recover CSV exports if a previous process stopped after a database commit.
        export_dirty(db)
        with requests.Session() as session:
            session.headers.update(cfg.HEADERS)
            if "accept" not in {key.lower() for key in cfg.HEADERS}:
                session.headers["Accept"] = "application/json, text/plain, */*"
            if tasks:
                preflight(session)
            consecutive_failures = 0

            STATS.update({
                "requests": 0,
                "reviews": 0,
                "retries": 0,
                "api_time": 0.0,
                "started_at": time.perf_counter(),
            })

            pbar = tqdm(
                tasks,
                desc="Collecting reviews",
                unit="book",
                dynamic_ncols=True,
                smoothing=0.05,
            )

            for task in pbar:
                cid = task["category_id"]
                if active_category is not None and cid != active_category:
                    export_category(db, active_category)
                    export_checkpoint(db)
                active_category = cid
                try:
                    collect_product(db, session, task)
                    consecutive_failures = 0
                except ProductUnavailable as exc:
                    # Removed from Tiki: terminal, not a sign of blocking.
                    set_product_status(db, task["product_id"], "unavailable", str(exc))
                    log_review_error(db, task, exc, "unavailable", error_context)
                    tqdm.write(f"[UNAVAILABLE] Product {task['product_id']}: {exc}")
                    continue
                except ProductResponseBlocked as exc:
                    status = "empty_first_page" if isinstance(exc, EmptyFirstPage) else "response_blocked"
                    set_product_status(db, task["product_id"], status, str(exc), count_retry=True)
                    log_review_error(db, task, exc, status, error_context)
                    consecutive_failures += 1
                    tqdm.write(f"[DEFERRED] Product {task['product_id']}: {exc}")
                    if consecutive_failures >= MAX_CONSECUTIVE_RESPONSE_FAILURES:
                        raise CollectionBlocked(
                            "Five consecutive products returned unavailable or invalid responses. "
                            "Check API availability and permission before resuming."
                        ) from exc
                    continue
                except ProductPaginationBlocked as exc:
                    consecutive_failures = 0
                    # Keep the saved reviews and retry this page on a later run.
                    set_product_status(db, task["product_id"], "pagination_blocked", str(exc), count_retry=True)
                    log_review_error(db, task, exc, "pagination_blocked", error_context)
                    tqdm.write(f"[DEFERRED] Product {task['product_id']}: {exc}")
                    continue
                except (Exception, KeyboardInterrupt) as exc:
                    status = "in_progress" if isinstance(exc, KeyboardInterrupt) else "failed"
                    set_product_status(db, task["product_id"], status, str(exc) or type(exc).__name__)
                    log_review_error(db, task, exc, status, error_context)
                    raise
                finally:
                    elapsed = max(
                        time.perf_counter() - STATS["started_at"],
                        0.001
                    )

                    req_rate = STATS["requests"] / elapsed
                    avg_api = STATS["api_time"] / max(STATS["requests"], 1)

                    pbar.set_postfix(
                        API=STATS["requests"],
                        Reviews=STATS["reviews"],
                        **{
                            "req/s": f"{req_rate:.2f}",
                            "Retry": STATS["retries"],
                            "API avg": f"{avg_api:.2f}s",
                        },
                        refresh=False,
                    )
        remaining = db.execute(f"SELECT COUNT(*) FROM progress WHERE {ACTIVE_FILTER}").fetchone()[0]
        if remaining:
            print(f"[PARTIAL] Collection pass finished; {remaining:,} products remain incomplete.")
            print("Run the pipeline again to retry deferred products.")
        else:
            print("Review collection finished for the configured input scope.")
    finally:
        # Each step is isolated so a failed export cannot hide the original error.
        for label, step in (("export categories", lambda: export_dirty(db)),
                            ("export checkpoint", lambda: export_checkpoint(db))):
            try:
                step()
            except Exception as exc:
                print(f"[WARNING] Could not {label}: {exc}")
        try:
            for row in db.execute("SELECT status,COUNT(*) FROM progress GROUP BY status"):
                print(f"{row[0]}: {row[1]:,}")
            print(f"Stored reviews: {db.execute('SELECT COUNT(*) FROM reviews').fetchone()[0]:,}")
        except sqlite3.Error as exc:
            print(f"[WARNING] Could not print summary: {exc}")
        db.close()


def collect_reviews():
    acquire_lock()
    try:
        run_collection()
    finally:
        release_lock()


# ==================================================
# ENTRY POINT
# ==================================================

if __name__ == "__main__":
    collect_reviews()