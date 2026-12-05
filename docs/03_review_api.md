# 03 - Review API Collection

This document explains what the review collector (`collect_reviews.py`) does, how it stores data, and how to run, resume or reset it.

## 1. Purpose

The script collects customer reviews for every book listed in `books.csv` from the Tiki review API. It is built to be **safe to stop and restart**: progress is saved after every page, so a crash or Ctrl+C never loses collected data.

## 2. Inputs and outputs

| Type | File | Description |
|------|------|-------------|
| Input | `books.csv` (`cfg.BOOKS_GROUPED_CSV`) | One row per book per category. Needs `product_id`, `category_id`, `review_count`, `is_ad`. |
| Output | `reviews_from_<category_id>.csv` in `REVIEWS_DIR` | Final review data, one file per category. |
| Checkpoint | `reviews_checkpoint.sqlite3` | Source of truth: all reviews plus progress per product. |
| Checkpoint | `reviews_checkpoint.csv` | Human-readable progress report (one row per product). |
| Log | `reviews_errors.csv` | One row for every failed or deferred product. Rows are only appended. |
| Debug | `invalid_responses/*.html` | A few saved bad API responses, openable in a browser. |
| Lock | `reviews_checkpoint.lock` | Prevents two runs at the same time (see section 9). |

All files except the category CSVs live in `cfg.METADATA_DIR`.

## 3. The API request

Each page is one `GET` to `cfg.REVIEW_API` with these parameters:

| Parameter | Value |
|-----------|-------|
| `product_id` | The book's product ID |
| `page` | Page number, starting at 1 |
| `limit` | 20 reviews per page |
| `include` | `comments,contribute_info,attribute_vote_summary` |
| `sort` | `score|desc,id|desc,stars|all` (all star ratings, best-scored first) |

A valid response is JSON shaped like `{"data": [...reviews...], "paging": {"last_page": N, ...}}`. The script parses the body as JSON even if the `Content-Type` header says `text/html`.

## 4. How a run works

1. **Lock** - create the lock file, or stop if it already exists.
2. **Prepare products** - read `books.csv` and build one task per unique product.
   - A product that appears in several categories is requested only **once**.
   - Its "main" category is chosen by preferring an organic listing (`is_ad` = 0), then the lowest category ID.
   - `expected_reviews` = the highest `review_count` seen for that product.
   - Products with `review_count = 0` are marked `skipped_zero` (if `SKIP_ZERO_REVIEWS` is on).
   - All product-category pairs are saved so every category CSV can include the product's reviews.
3. **Export recovery** - rewrite any category CSV that is missing or out of date.
4. **Optional pilot check** - only if `PILOT_PRODUCT_ID` is set in `config.py` (see section 8).
5. **Collect** - for each pending product, ordered by category then product ID, fetch pages one after another until the last page.
   - After each page, the reviews **and** the new `next_page` value are saved in one database transaction.
   - A page that fails never leaves half-saved data.
6. **Export** - when the category changes, and again at the end, write the CSV files.
7. **Summary** - print a count per status and the total stored reviews, then remove the lock.

## 5. When is a product "done"?

A product becomes `completed` when:

- the current page number is greater than or equal to `paging.last_page`, **or**
- a page returns an empty `data` list.

When a product completes, the script compares the collected count with `expected_reviews`. If it collected less than 80%, a warning is saved in `error_message` (the product is still `completed`).

Reviews are de-duplicated by `(product_id, review_id)`.

## 6. Product statuses

| Status | Meaning | Requested again on next run? |
|--------|---------|------------------------------|
| `pending` | Not started | Yes |
| `in_progress` | Some pages saved, more to fetch | Yes, from the next page |
| `completed` | All pages collected | No |
| `skipped_zero` | Listing says 0 reviews | No |
| `unavailable` | API returned 404/410 (product removed) | No |
| `response_blocked` | Invalid or unavailable response after retries | Yes, up to the retry limit |
| `empty_first_page` | Page 1 empty although reviews were expected | Yes, up to the retry limit |
| `pagination_blocked` | Empty page before the last page, or a repeated page | Yes, up to the retry limit |
| `failed` | Unexpected error (the run also stops) | Yes |

A deferred product is retried on later runs at most `MAX_PRODUCT_RETRIES` times (default 3). After that it is left alone, and you can see it in `reviews_errors.csv`. The retry counter resets whenever a product successfully saves a new page.

## 7. Error handling

| Situation | What the script does |
|-----------|----------------------|
| HTTP 401 / 403 | **Stops the whole run.** Access is denied; check permission before continuing. |
| HTTP 404 / 410 | Marks the product `unavailable` and moves on. |
| HTTP 408, 425, 429, 5xx | Retries with growing waits (429 waits at least 60 s). After all attempts fail, stops the run. |
| Network error or timeout | Same as above: retry, then stop the run. |
| Other HTTP 4xx | Defers that product only. |
| Not JSON or wrong structure | Retries; after all attempts, defers the product and saves the body to `invalid_responses/`. |
| Body mentions "captcha", "access denied", etc. | Stops the run (possible block). |
| 5 deferred products in a row (`response_blocked` / `empty_first_page`) | Stops the run: the API may be unavailable or blocking us. |
| One review fails validation | That review is skipped and counted in the warning; the rest of the page is saved. |
| Every review on a page is invalid | Defers the product. |

Wait time between retries is `max(5, REQUEST_DELAY) x 2^attempt` seconds with ±20% random jitter. After every successful page the script sleeps about `REQUEST_DELAY` seconds (minimum 0.5 s) to stay polite to the server.

## 8. Configuration (`config.py`)

Required: `RAW_DIR`, `METADATA_DIR`, `BOOKS_GROUPED_CSV`, `REVIEW_API`, `HEADERS`, `TIMEOUT`.

Optional (defaults in brackets):

| Setting | Meaning |
|---------|---------|
| `REVIEWS_DIR` (`RAW_DIR/reviews`) | Where category CSVs are written |
| `REQUEST_DELAY` (1) | Seconds to wait between requests |
| `MAX_RETRIES` (3) | Attempts per request |
| `SKIP_ZERO_REVIEWS` (True) | Skip products with 0 reviews |
| `EXPORT_ALL_CATEGORIES` (True) | Write a product's reviews into every category it belongs to |
| `SAVE_INVALID_BODIES` (True) | Save bad responses for inspection |
| `MAX_PRODUCT_RETRIES` (3) | Deferral limit per product across runs |
| `PILOT_PRODUCT_ID`, `PILOT_SELLER_PARAMS` | Enable the optional scope check |
| `CATEGORY_MAPPING_JSON`, `CATEGORY_CSV` | Used only to add category names to the error log |

**Pilot check:** requests page 1 of one product with and without seller filters, and stops if the results contradict each other. It does not prove full coverage; it only catches obvious mismatches.

If the browser can open the API URL but the script gets invalid responses, compare `HEADERS` with the request shown in the browser's developer tools (User-Agent, Referer, Cookie).

## 9. The lock file

`reviews_checkpoint.lock` is created when a run starts and removed when it ends (even on error or Ctrl+C). It stops two copies of the script from writing the same database and CSV files at once. If the program is killed hard (power loss, task kill), the lock may remain. Make sure no run is active, then delete the file manually.

## 10. Output columns (category CSVs)

Files use UTF-8 with BOM (opens correctly in Excel). Review text may contain line breaks inside quoted fields, so count rows with pandas or SQLite, not with a line counter.

| Group | Columns |
|-------|---------|
| Identity | `review_id`, `product_id`, `spid`, `seller_id`, `seller_name`, `customer_id` |
| Content | `title`, `content`, `rating`, `status` |
| Votes and engagement | `score`, `new_score`, `thank_count`, `comment_count`, `image_count` |
| Reviewer | `customer_region`, `is_purchased`, `customer_created_at`, `customer_total_reviews`, `customer_total_thanks` |
| Dates | `purchased_at`, `created_at`, `review_created_date`, `delivery_date` |
| JSON text | `delivery_rating`, `vote_attributes`, `product_attributes` |
| Collection info | `category_id`, `page`, `page_position`, `collected_at` |

In category files, `category_id` is the category of the file itself.

## 11. Running, resuming and resetting

- **Run / resume:** run the script again. It continues from the last saved page of each unfinished product.
- **Retry deferred products:** just run again (until `MAX_PRODUCT_RETRIES` is reached).
- **Start from scratch:** with no run active, delete from `METADATA_DIR`: `reviews_checkpoint.sqlite3` (plus `-wal` and `-shm`), `reviews_checkpoint.csv`, `reviews_errors.csv`, and any leftover `.lock`. Delete `reviews_from_*.csv` and `.tmp` files in `REVIEWS_DIR`. Keep `books.csv` and the category files.

## 12. Known limits

- Sorting is by `score`, which can change while collecting (new reviews or "thanks"). A few reviews may be missed or repeated across pages. Repeats are removed; misses are not detectable, but the 80% count check helps spot big gaps.
- `review_count` from the book listing can be out of date, so a mismatch warning does not always mean an error.
- Reviews include indirect personal data (customer ID, region, account stats). Check Tiki's terms of use, and drop or hash columns you do not need before sharing the data.
- Review text is stored raw. Clean it (line breaks, spacing) in a separate step after collection.
