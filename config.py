
"""
Central configuration for the Tiki data collection pipeline.

Defines project paths, API endpoints, collection limits,
and HTTP request settings.
"""

from pathlib import Path


# ==================================================
# PROJECT PATHS
# ==================================================

ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
CLEAN_DIR = DATA_DIR / "clean"
METADATA_DIR = DATA_DIR / "metadata"

CATEGORIES_DIR = RAW_DIR / "categories"
BOOKS_DIR = RAW_DIR / "books"
REVIEWS_DIR = RAW_DIR / "reviews"


# ==================================================
# API ENDPOINTS
# ==================================================

BASE_URL = "https://tiki.vn/api/v2"
API_BASE_URL = "https://api.tiki.vn"

CATEGORY_API = f"{BASE_URL}/categories"
BOOK_API = f"{API_BASE_URL}/personalish/v1/blocks/listings"
REVIEW_API = f"{BASE_URL}/reviews"


# ==================================================
# CATEGORY SETTINGS
# ==================================================

ROOT_CATEGORY_ID = 316
ROOT_CATEGORY_NAME = "Sách tiếng Việt"

CATEGORY_JSON = CATEGORIES_DIR / f"categories_{ROOT_CATEGORY_ID}.json"

CATEGORY_CSV = METADATA_DIR / "categories.csv"
LEAF_CATEGORY_CSV = METADATA_DIR / "leaf_categories.csv"
CATEGORY_MAPPING_JSON = METADATA_DIR / "category_mapping.json"


# ==================================================
# BOOK SETTINGS
# ==================================================

BOOK_LIMIT = 40
BOOK_MAX_PAGE = 50

BOOK_PARAMS = {
    "include": "advertisement",
    "aggregations": 2,
    "version": "home-persionalized"
}


BOOK_COLUMNS = [
    # Product identification
    "product_id",
    "product_name",
    "mpid",
    "spid",
    "sku",
    "url_key",

    # Pricing
    "original_price",
    "price",
    "discount",
    "discount_rate",

    # Customer engagement
    "quantity_sold",
    "rating_average",
    "review_count",
    "impression_rating",

    # Collection metadata
    "category_id",
    "page",
    "position",
    "page_position",
    "is_ad",
    "collected_at"
]

BOOKS_GROUPED_CSV = RAW_DIR / "books.csv"

# ==================================================
# REVIEW SETTINGS
# ==================================================

REVIEW_LIMIT = 20

REVIEW_PARAMS = {
    "include": "comments,contribute_info,attribute_vote_summary",
    "sort": "score|desc,id|desc,stars|all"
}


REVIEW_COLUMNS = [
    # Review identification
    "review_id",
    "product_id",
    "spid",
    "seller_id",
    "seller_name",
    "customer_id",

    # Review content
    "title",
    "content",
    "rating",
    "status",

    # Review ranking and engagement
    "score",
    "new_score",
    "thank_count",
    "comment_count",
    "image_count",

    # Customer information
    "customer_region",
    "is_purchased",
    "customer_created_at",
    "customer_total_reviews",
    "customer_total_thanks",

    # Temporal information
    "purchased_at",
    "created_at",
    "review_created_date",
    "delivery_date",

    # Aspect-related information
    "delivery_rating",
    "vote_attributes",
    "product_attributes",

    # Collection metadata
    "category_id",
    "page",
    "page_position",
    "collected_at"
]

# ==================================================
# HTTP REQUEST SETTINGS
# ==================================================

TIMEOUT = 30
MAX_RETRIES = 3
REQUEST_DELAY = 0

HEADERS = {
    "User-Agent": "Tiki-ABSA-Research/1.0",
    "Accept": "application/json"
}


# ==================================================
# REVIEW PREPROCESSING CONFIGURATION
# ==================================================

PREPROCESS_VERSION = "0.1"

PREPROCESS_MIN_WORDS = 5
PREPROCESS_MAX_CHARS = 850
PREPROCESS_MAX_EMOJI_RATIO = 0.10

PREPROCESS_DEDUP_METHOD = "casefold"

PREPROCESS_EXCLUDE_URL = True
PREPROCESS_EXCLUDE_EMOJI_ONLY = True

PREPROCESS_UNICODE_FORM = "NFC"

# ==================================================
# PREPROCESSING PATHS
# ==================================================

PREPROCESS_PROJECT_DIR = Path(__file__).resolve().parent

PREPROCESS_INPUT = (
    PREPROCESS_PROJECT_DIR / "data/raw/reviews.csv"
)

PREPROCESS_CLEAN_DIR = (
    PREPROCESS_PROJECT_DIR / "data/clean"
)

PREPROCESS_OUTPUT = (
    PREPROCESS_CLEAN_DIR / "reviews.csv"
)

PREPROCESS_EXCLUDED = (
    PREPROCESS_CLEAN_DIR / "excluded/reviews_excluded.csv"
)

PREPROCESS_MAPPING = (
    PREPROCESS_CLEAN_DIR / "review_mapping.csv"
)

PREPROCESS_METADATA = (
    PREPROCESS_PROJECT_DIR / "data/metadata/preprocessing.yaml"
)