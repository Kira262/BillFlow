# Observed 34-position CSV format

These observations describe one sales invoice. The current reference uses compact numbers and hyphenated dates. The earlier reference used fixed precision and slashes. The purchase application may interpret these fields differently. The separate PharmaBytes draft exporter uses the assumptions in [README.md](../README.md). The checker is read only.

## Reading the table

Each position starts at 1. H is a single header, T repeats for each product and F is the footer. Each row has 34 comma-separated fields. No field-name row appears. Original blank fields and numeric zeroes are distinct. A field marked unknown has no assigned purchase meaning or default.

| Position | H | T | F |
|---:|---|---|---|
| 1 | Header | Item | Footer |
| 2 | Observed marker 1 | Observed blank · role unknown | Gross |
| 3 | Invoice number | Observed blank · role unknown | Observed blank · role unknown |
| 4 | Bill date in sales reference, purchase date in purchase draft | Code A · role unknown | Observed blank · role unknown |
| 5 | Observed blank · role unknown | Code B · role unknown | Observed blank · role unknown |
| 6 | Observed blank · role unknown | Item name | Observed blank · role unknown |
| 7 | Observed blank · role unknown | Pack | Observed blank · role unknown |
| 8 | Observed flag 1 | Manufacturer | Observed zero · role unknown |
| 9 | Observed blank · role unknown | Batch | Observed blank · role unknown |
| 10 | Observed blank · role unknown | Expiry date | Observed blank · role unknown |
| 11 | Observed blank · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 12 | Observed blank · role unknown | Observed zero · role unknown | Observed zero · role unknown |
| 13 | Observed blank · role unknown | Observed zero · role unknown | Observed zero · role unknown |
| 14 | Observed blank · role unknown | Invoice rate | Observed zero · role unknown |
| 15 | Observed blank · role unknown | Zero or rate · role unknown | Observed zero · role unknown |
| 16 | Observed zero · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 17 | Observed blank · role unknown | MRP | Observed blank · role unknown |
| 18 | Observed blank · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 19 | Observed blank · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 20 | Observed zero · role unknown | Number · role unknown | Observed zero · role unknown |
| 21 | Observed blank · role unknown | Billed quantity | Number · role unknown |
| 22 | Observed blank · role unknown | Zero in reference; free qty in provisional test drafts | Observed zero · role unknown |
| 23 | Observed blank · role unknown | Discount % | Adjustment |
| 24 | Observed blank · role unknown | Discount amount | Total |
| 25 | Observed blank · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 26 | Observed blank · role unknown | Observed zero · role unknown | Observed blank · role unknown |
| 27 | Observed blank · role unknown | HSN text | Observed blank · role unknown |
| 28 | Observed zero · role unknown | Taxable amount | Observed zero · role unknown |
| 29 | Observed zero · role unknown | Tax rate A | Tax amount A |
| 30 | Observed zero · role unknown | Tax rate B | Tax amount B |
| 31 | Observed zero · role unknown | Observed zero · role unknown | Observed zero · role unknown |
| 32 | Observed zero · role unknown | Observed zero · role unknown | Observed zero · role unknown |
| 33 | Observed zero · role unknown | Observed zero · role unknown | Observed zero · role unknown |
| 34 | Observed zero · role unknown | Repeated rate | Observed zero · role unknown |

## Checks and limits

- New drafts use 01-MM-YYYY for product expiry. The checker also reads earlier DD/MM/YYYY and MM-YY formats. H4 in the purchase draft uses the purchase date in DD-MM-YYYY. The checker also accepts historical DD/MM/YYYY. Only item rows use J. The day 01 is a format convention for the expiry month. Bill dates remain separate in review.
- T14 and T34 contain the same rate. T15 varies between zero and that rate. T20 varies independently of the CSV row order. T4 and T5 repeat the confirmed product-master code by default, or the supplier invoice code when explicitly selected; their import meaning remains unverified. The role of F21 and nonzero scheme or free unit positions remain open.
- Numbers omit trailing fractional zeroes. Zero is written as 0. The former decimal scales remain precision limits except T23 and F21, which permit up to six decimal places to represent combined scheme discounts exactly to the paise. HSN is stored as text including any suffix. Its printed percentage is compared with T29 + T30 and never used to replace them.
- The checker compares T21 × T14 with the line gross, T23 with T24, and gross less T24 with T28. It compares F2 to the gross sum. F29 and F30 each use their corresponding rate position and accept line or invoice rounding. Their component names cannot be distinguished from equal halves. The final comparison is sum of T28 + F29 + F30 + F23 against F24.
- A confirmed scheme/free test draft uses the confirmed printed taxable amount to combine the overall deduction into T23/T24. Multiple scheme fields are preserved independently in review because their separate import positions and relationship are not established. T22 is a provisional free quantity mapping requiring test import confirmation. Nonzero amounts in unfamiliar slots, including interstate or scheme variation, need investigation. Warnings identify differences from the example. An arithmetic match says nothing about acceptance by purchase software. Confirm the meaning of unverified positions and test with an unposted purchase before using drafts for purchases.
- The CLI returns 1 for structural or arithmetic errors and 0 when only warnings or no issues are found. The app also displays the original fields of every parseable record.
