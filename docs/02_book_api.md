# Book Listing API: Source Investigation

## 1. Objective and scope

This document records the preliminary investigation of the Tiki Book Listing API for the Vietnamese book review ABSA project. The objective is to understand the response structure, pagination, advertisements, identifiers, redundant records, and temporal consistency before full-scale collection.

This is a pilot investigation, not a characterization of the entire Tiki catalog.

## 2. API and experimental setup

- Endpoint: `https://tiki.vn/api/personalish/v1/blocks/listings`
- Category ID: `9725`
- Category URL key: `lich-su-the-gioi`
- Requested limit: `40`
- Advertisement inclusion: `include=advertisement`
- Pagination test: pages 1–5
- Collection design: a single collection campaign, with an ISO 8601 timestamp (UTC+7) assigned to each successful response.
- Test date: 2026-12-04 (local time).

The planned collection limit is 50 pages per leaf category. The pilot did not test the behavior at page 50 or beyond.

## 3. Response structure and attribute extraction

The API response contains a `data` array of product listings. The observed `impression_info` field is a list of objects, not a dictionary. In the inspected product, the first object contains a `metadata` dictionary with fields such as `mpid`, `spid`, `position`, `rating`, `quantity_sold`, `is_ad`, and request parameters.

Illustrative extraction path based on the inspected response:

```python
metadata = book["impression_info"][0]["metadata"]
```

The implementation handles missing or empty impression information and selects the first entry when multiple entries exist. The meaning and frequency of multiple entries have not yet been established.

### Selected attributes

| Group | Columns |
|---|---|
| Product identification | `product_id`, `product_name`, `mpid`, `spid`, `sku`, `url_key` |
| Pricing | `original_price`, `price`, `discount`, `discount_rate` |
| Customer engagement | `quantity_sold`, `rating_average`, `review_count`, `impression_rating` |
| Collection metadata | `category_id`, `page`, `position`, `page_position`, `is_ad`, `collected_at` |

The selected schema contains 20 columns. The category name can be recovered using `category_mapping.json`. Missing values should not be silently replaced with zero. The extracted CSV files are selected-field raw data, not complete copies of the original API responses.

## 4. Single-page validation

A test of page 1 produced 55 listing records and 20 columns.

| Comparison | Matching records |
|---|---:|
| `product_id == mpid` | 55/55 |
| `position == page_position` | 55/55 |
| `rating_average == impression_rating` | 55/55 |

These comparisons indicate potential attribute redundancy within this sample, but do not establish equivalence across the complete dataset. All three pairs are retained during collection for subsequent validation.

`mpid` is provisionally interpreted as a master product identifier and `spid` as a seller product identifier. The pilot does not establish their complete relationship or prove that either identifier uniquely identifies a literary work or edition.

### Example extracted record

| Field | Observed value |
|---|---|
| `product_id` | 114578907 |
| `product_name` | Sách Sapiens Lược Sử Loài Người (Tái Bản) |
| `mpid` | 114578907 |
| `spid` | 120431978 |
| `price` | 299783 |
| `original_price` | 299783 |
| `discount` | 0 |
| `quantity_sold` | 145 |
| `rating_average` | 4.7 |
| `review_count` | 13 |
| `position` | 1 |
| `is_ad` | 1 |
| `collected_at` | 2026-12-04T21:36:52+07:00 |

Prices are recorded in VND. The example is not evidence of general pricing consistency. Results for the separate discount and timestamp consistency tests were not supplied.

## 5. Advertisement injection and pagination

The five-page test produced the following results:

| Page | Listing records | Unique product IDs | Advertisement records | Organic records | Min position | Max position |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 55 | 43 | 15 | 40 | 1 | 55 |
| 2 | 55 | 46 | 15 | 40 | 1 | 55 |
| 3 | 40 | 40 | 0 | 40 | 1 | 40 |
| 4 | 40 | 40 | 0 | 40 | 1 | 40 |
| 5 | 40 | 40 | 0 | 40 | 1 | 40 |
| Total | 230 | 203 globally | 30 | 200 | | |

The sum of page-level unique counts is 209, whereas the global unique count is 203.

Observations:

- Each tested page contained 40 non-advertisement records.
- Pages 1 and 2 each included 15 additional advertisement records; pages 3–5 contained none.
- The results support the hypothesis that `limit` controls organic listings in this request configuration rather than the total number of returned records.
- `position` begins at 1 on every tested page and appears to describe the display position within the page, including advertisements.
- Advertisement placement is not uniform across the tested pages. Its behavior across other categories and sessions remains unknown.

Consequently, `40 × 50 = 2,000` is a nominal organic-listing target per category, not a verified maximum number of returned records or unique products. The collection code must not truncate the returned array to 40 elements.

## 6. Duplicate product identifiers

### 6.1 Within a page

The single-page test returned 55 listing records but only 43 unique product IDs. Twelve product IDs appeared twice, once as an advertisement and once as an organic listing, with matching `spid` values.

Example:

| product_id | spid | position | is_ad |
|---:|---:|---:|---:|
| 1533427 | 1534497 | 11 | 1 |
| 1533427 | 1534497 | 32 | 0 |

In this sample, the 43 unique products consisted of 28 organic-only products, 12 products appearing in both groups, and 3 advertisement-only products. Removing all advertisements would remove those three products from this page's candidate set.

### 6.2 Across pages

The five-page test returned 230 records and 203 distinct product IDs. Five product IDs appeared on multiple pages; all five had at least one advertisement occurrence.

Example:

| product_id | page | position | is_ad |
|---:|---:|---:|---:|
| 33758313 | 1 | 25 | 1 |
| 33758313 | 2 | 13 | 1 |
| 33758313 | 4 | 33 | 0 |

### 6.3 Redundancy decomposition

| Measure | Calculation | Result |
|---|---|---:|
| Within-page excess records | 230 - 209 | 21 |
| Cross-page excess records | 209 - 203 | 6 |
| Total excess records by product ID | 230 - 203 | 27 |
| Excess record proportion | 27 / 230 | 11.74% |

There are five cross-page repeated product IDs but six excess cross-page occurrences because one product appears on three pages.

These are repeated product identifiers, not necessarily identical rows or collection errors. The unit of observation in the raw Books table is a product listing occurrence, not a unique book or literary work.

## 7. Temporal consistency

Prices, sales counts, ratings and review counts may change over time. A single timestamp, `collected_at`, is assigned to all product records extracted from the same successful API response.

The review collection stage must distinguish the review creation time (`created_at`) from its collection time (`collected_at`). The review count observed during book collection may differ from the number of reviews retrieved later because of changes over time, moderation, deletions, differences in counting rules, or inaccessible records.

A client-side collection timestamp records when data was retrieved, not necessarily when the source values were last updated. The single-campaign design does not guarantee simultaneous observations across categories or preserve historical snapshots.

## 8. Implications for sampling and ABSA

- **Selection bias:** Restricting collection to the first 50 pages creates a non-probability sample of accessible listings. Rankings can be affected by advertising, personalization and other unverified factors. The sample should not be described as representative of all Vietnamese books.
- **Advertisement exposure:** Retain `is_ad` to distinguish sponsored and non-sponsored listing occurrences. Position alone is not a validated measure of popularity.
- **Product redundancy:** Retain listing occurrences in raw Books data. For review collection, construct a globally unique product-ID candidate list across category files, subject to verification of the Review API's identifier requirements. Deduplicating the request list must not discard category membership information.
- **Review availability:** Retain `review_count` without imposing a threshold during book collection. Decide review eligibility separately and document any resulting sampling bias. Review count is not necessarily the number of text-bearing reviews.
- **Attribute redundancy:** Evaluate identifier, position and rating equivalence on the full collected dataset before removing redundant columns.

## 9. Implementation decisions

| Item | Decision |
|---|---|
| Storage | One CSV per leaf category: `data/raw/books/books_from_<category_id>.csv` |
| Columns | Retain the 20 selected attributes |
| Page limit | Request 40 items, up to 50 pages, retain all returned listings |
| Advertisements | Retain during collection |
| Duplicate product IDs | Retain during collection |
| Timestamp | One UTC+7 ISO 8601 timestamp per response |
| Review count filter | Deferred to the Reviews stage |
| Resume mechanism | Check completed category output files before recollecting |
| Historical snapshots | Not maintained in the current design |

The existing writer uses a temporary file before replacing the final CSV. File-existence checks can support resuming at category level, but do not validate CSV integrity or recover partially collected pages. The current design should not be described as a page-level checkpoint system.

## 10. Limitations and remaining validation

- The pilot covers five pages of one category and a separate single-page extraction test.
- Advertisement behavior, ordering, pagination termination and page limits may differ across categories, sessions and times.
- The full relationship between `product_id`, `mpid` and `spid` has not been established.
- Missing-value frequencies, full-dataset attribute consistency, discount consistency and timestamp uniqueness have not been verified from the supplied outputs.
- Multiple-entry `impression_info` behavior has not been established.
- Review API behavior and the appropriate product identifier for review retrieval still require validation.
- Cross-category product duplication has not yet been measured.

## 11. Conclusion

The pilot demonstrates that the listing response cannot be treated as a simple table of unique books with a fixed page size of 40. Advertisements can increase the number of returned records, and the same product can appear more than once within and across pages. Retaining listing-level metadata and timestamps during collection preserves evidence for later preprocessing, sampling decisions and statistical interpretation. These observations justify the current collection design but should not be generalized beyond the tested conditions without further validation.

## Evidence

Local test outputs supplied during project development on 2026-12-04: single-product impression metadata, single-page extraction and consistency results, within-page duplicate records, and five-page pagination and cross-page duplicate results. This document records those observations and explicitly distinguishes them from hypotheses and proposed implementation decisions. No additional live API experiment was performed for this document.
