# BillFlow Local — User Instructions

## 1. Install and start

1. Extract the complete project folder to a writable location.
2. Run `Setup.cmd` once. Use 64-bit Python 3.10 or later. Install Tesseract 5 with English language data if you want local OCR or cloud/local cross-checking.
3. Start one of:
   - `Start.cmd` for local Tesseract OCR.
   - `Start-OpenAI.cmd` for the paid OpenAI OCR option.
4. For OpenAI mode, enter the API key at the hidden terminal prompt. The key is held in server memory and is not stored in the project.
5. Keep the terminal open. Use the local address printed there, beginning with `http://127.0.0.1`.

## 2. Choose OCR

The OCR selector in the left panel chooses the engine:

### Local · Tesseract

- Keeps invoice OCR on this computer.
- Does not incur OpenAI API charges.
- Requires Tesseract 5 with English installed.

### GPT-6.1 Terra · Paid

- Sends the invoice photo to OpenAI after you confirm the upload and charge warning.
- Uses the `gpt-6.1-terra` model configured in `backend/cloud.py`.
- Can separate and number ruled rows when the table geometry is suitable.
- May incur another charge if you rescan or rotate and rescan.
- Does not automatically retry a failed request.

The model selector and the completed-scan status indicate which path was used. Local verification may also run after a paid scan; that second pass uses Tesseract and does not send another API request.

### Auto · Local first

- This is the default for employee workflows. It runs Tesseract first and sends a photo to OpenAI when local OCR finds no rows, misses the supplier, invoice number, a required item column/value, has low confidence on required fields, finds a line arithmetic mismatch, or its estimated row count differs from the extracted rows.
- To enable paid fallback, start with `Start-OpenAI.cmd` and provide the API key. Otherwise Auto uses local OCR only.
- Automatic escalation makes at most one paid OCR attempt per scan and does not ask employees for per-photo confirmation. Rescanning can incur another charge. Use this mode only when your organization authorizes invoice uploads to OpenAI.
- If OpenAI is not configured, Auto keeps the local result and reports when a fallback was unavailable. If the paid fallback fails, it keeps the local result and displays the failure.
- Low confidence limited to batch, pack, or expiry stays local and flags those cells for review. Scheme lines are excluded from the simple quantity/rate/discount arithmetic fallback check.
- Warnings about business meaning (for example, scheme/free quantities or a product-master conflict) do not by themselves trigger a paid scan. They still need operator review; OCR cannot establish their meaning.
- Choose **Local · Tesseract** to guarantee that photos stay on the computer, or **GPT-6.1 Terra · Paid** to send every scan after confirmation.

## 3. Navigate and edit

- Use the hamburger button in the top-left to collapse or reopen the navigation sidebar. On a narrow window it hides or shows the navigation panel.
- The selected row's source crop stays visible while you scroll and edit. For a combined invoice, each row identifies its source page and the crop follows that page's photo. If a trustworthy row crop is unavailable, BillFlow shows the full source photo and labels that fallback. Use **Full photo** for additional context.
- The editable item grid has more vertical space. Scroll within it to reach additional rows; wide tables can scroll horizontally.

## 4. Prepare and add invoice photos

Use an upright, complete, sharp, evenly lit image with the table and footer visible. JPG, JPEG, PNG, and WebP are supported. Photos must have at least 1,600 pixels on the long side and 120 pixels on the short side; images must be under 55 megapixels. The queue accepts up to 60 unique files, each up to 40 MB.

Add photos using **Add photos** or drag them into the page. To scan one multi-page invoice, select 2–6 unscanned photos in the queue, choose **Combine selected as one invoice**, and arrange the page order before scanning. Do not combine separate invoices or supplier and agency copies.

## 5. Scan

1. Select a queued invoice. For a combined invoice, verify the page order before scanning.
2. Leave **Auto · Local first** selected for automatic quality-based fallback, or choose Local/Paid to override it.
3. Select **Scan invoice**, or **Scan queue** to process pending photos.
4. In Auto mode, eligible photos may be sent to OpenAI without a per-photo prompt. In Paid mode, review the upload confirmation before accepting it.
5. Wait for each page scan and the merge to finish. If BillFlow cannot identify a unique grand-total page, choose the page that explicitly shows the grand total. Different detected grand totals or a printed page-number gap block the merge. When the bill has no printed page numbering, manually verify that all pages are present and ordered correctly. Cloud queue processing stops on the first error. Read the error shown in the app; retry only if appropriate.

**Recheck saved scan** is unavailable for combined invoices. If you need to change their page order, use the page controls; BillFlow rebuilds the merge from the already scanned pages.

If orientation is wrong, use **Rotate 90° & rescan**. A rescan can replace the in-memory draft and, in paid mode, may incur another API charge. Confirm before replacing edits.

## 6. Review the invoice

### Header and dates

Check supplier, invoice number, printed bill date, purchase date, and invoice month against the photo. Bill date and purchase date are separate values and may differ. Do not substitute one for the other.

### Item rows

Use **Full photo** to inspect the complete source. Select each row to see its source strip. Review:

- Product name, strength, and form
- Item code and HSN
- Pack
- Batch and expiry
- Quantity and free quantity
- Purchase and sale rates
- Discount and scheme fields
- Printed taxable amount
- GST and other tax fields

Amber fields and warning buttons need attention. Click a warning to focus the corresponding cell. Where an alternate OCR reading is shown, compare both readings to the photo before choosing. If the model marks a value visually uncertain, use the photo to confirm it; acknowledging the warning does not establish accuracy.

### Totals and arithmetic

Open **Bill details & totals**. Compare the displayed footer values with the source. The app checks line arithmetic and invoice totals, but not every supplier uses the same rounding or discount conventions. A balance match alone is not validation.

### How OCR checks work

- For clear ruled photos with 5–30 rows, cloud OCR may receive separate, numbered row strips instead of the full layout. Without a reliable grid, it uses the original layout. Local cell OCR supports up to 40 evenly spaced rows with recognizable headings. These limits do not guarantee a correct reading; the original photo remains available for review.
- If Tesseract is installed, a paid scan may also run local cell checks. This is a local pass and makes no additional OpenAI request. When the checks support it, BillFlow can use the complete local table while retaining cloud readings for comparison.
- Local OCR attempts image cleanup and orientation correction, then associates recognized text with table headings and rows. Detected grids may get an additional cell-focused pass. On some unruled tables, a limited number of uncertain cells may be reread from enlarged crops.
- Row-count and subtotal checks are estimates. A count estimate can miss irregular, faint, tilted, or cropped rows. A visible pre-discount subtotal or the same printed amount on three or more lines with different gross amounts may prompt additional checks. Repeated discounts in `Sch` and purchase rates in `Sch Amt` across three or more rows also prompt a check. BillFlow flags amounts above gross even when a scheme prevents a full calculation. These checks make no extra cloud requests; neither a matching count nor a matching grand total validates every line.
- Model uncertainty flags require you to check the source. Acknowledging a field only records that you reviewed it; it does not establish that the value is correct.

For ordinary lines, the estimate is billed quantity × purchase rate × (1 − discount / 100), rounded per line to paise. A difference greater than ₹0.01 from the printed amount raises a warning. Blank discounts are treated as zero for this check only. A complete invoice discrepancy greater than ₹1 after tax and adjustments blocks draft creation; smaller rounding differences remain visible. The displayed invoice balance is calculated less shown. TDS is subtracted only when entered explicitly.

### Product master

Select **Product master** to load a trusted XLSX, XLS, or UTF-8 CSV. Map its name, code, pack, HSN and, when available, batch columns. BillFlow matches product codes on normalized name and pack, independent of batch, so a new batch can use the existing product code. The connected master and confirmed additions are stored in the local BillFlow user folder and restored when the service restarts. Select **Disconnect** to remove the saved master. Disconnect the demo master before working with real invoices.

The product master is required for PharmaBytes export by default. Unmatched rows and unclear product/pack or HSN matches block export until the product is identified. If several master entries have the same name and pack, choose the verified code in **Confirm product from the master**. For an unmatched item, select **Add to master**, verify the product name, master code, pack, and HSN, then confirm. The supplier row and uploaded workbook remain unchanged.

Use the **Export settings** in the left panel to set the near-expiry warning window (default 6 months) and, if appropriate, allow the supplier's invoice code instead of the master code for T4/T5. These preferences are saved in this browser. Supplier-code mode bypasses master matching, but still requires an invoice item code on every row.

## 7. Export

### Review CSV

Select **Review CSV** to download a human-review file. It is marked `REVIEW ONLY`, includes warnings and source readings, and is not a verified direct import.

### PharmaBytes CSV

Select **PharmaBytes CSV** only after checking all fields and totals. The app blocks an item whose expiry month is before its purchase month. It warns for expiries within the configured window. The app may also block this draft for missing dates, unconfirmed product matches, unconfirmed visually uncertain values, arithmetic conflicts, or unconfirmed scheme/free-quantity cases.

BillFlow records the supplier, invoice number, and April–March financial year locally after you confirm the download. A later export of the same invoice in that financial year asks for confirmation. The record survives a service restart; the same invoice number in a different financial year is treated separately.

This is a provisional 34-column layout draft, not a verified live purchase import. Keep the Review CSV and original image. Do not post the draft to a live company without independently confirming the mapping and testing it safely.

Rows with no non-whitespace invoice values are hidden from the item grid and omitted from the PharmaBytes draft. A zero is a value, not a blank. The draft retains its 34-field H/T/F structure, and the original review data is not deleted; Review CSV remains the full review record.

The current provisional placements include:

- Header field D uses the purchase date in DD-MM-YYYY. The printed bill date remains separate and determines the invoice month; these dates can be in different months.
- Item field J represents expiry as `01-MM-YYYY`; review data keeps the printed MM-YY. The day `01` is a format convention, not the item's actual expiry day.
- T4 and T5 repeat the confirmed product-master code by default, or the supplier invoice code when that setting is enabled. T14 and T34 use the purchase rate. T15 defaults to zero, T20 follows row order, and F21 repeats the first discount. The selected-line options can override T15 or T20; these positions remain provisional.
- T29/T30 and F29/F30 preserve local tax components only when the available values and checks support the placement. Drafts with IGST leave those tax positions blank because its placement is unverified. F24 retains the shown total before TDS, including a mismatch.
- The scheme/free test draft combines confirmed deductions to reproduce the operator-confirmed taxable amount before GST. It does not infer the financial meaning of scheme descriptions. Free quantity is written only after confirming that billed quantity excludes free units and that the taxable amount agrees.

CSV does not carry Excel cell-type metadata. When opening a CSV in Excel, import through **Data → From Text/CSV**, remove automatic type conversion if present, and set date and identifier columns to Text to preserve leading zeroes and original date strings. For the complete position-by-position notes, see [FORMAT.md](FORMAT.md).

### Check 34-column CSV

Use **Check 34-column CSV** to inspect the structure and figures of an existing file offline. It does not submit or import a purchase.

## 8. Saved scans and corrections

- **Recheck saved scan** reads a photo and a compatible original, unedited BillFlow review locally. It makes no OpenAI request. A mismatch in supplier, invoice number, or date can stop the operation.
- **Remember corrections** stores selected product corrections locally for future suggestions.
- Scan results and edits are held in the active browser tab. They are not automatically saved or synced. Download your review files before refreshing, closing the tab, removing a page, or stopping the server.
- **Save summary** downloads a diagnostic text file with page indices, timing, counts, and field labels, not invoice values. A warning count is not an accuracy score. Invoice photos, workbooks, and review files may contain private business information; share only files you are authorized to share.

Correction memory stores the supplier, scanned product details, and selected before/after values on this Windows account; it does not train an OCR model or make an API request. Only product name, pack, item code, HSN, and manufacturer corrections are eligible. Batch, dates, prices, quantities, discounts, and schemes are not learned. Review each suggestion against the invoice, and use **Saved corrections** to remove a rule.

BillFlow also has one explicit STOLIN GUM PAINT `10TAB` → `15ML` pack correction. It is limited to that specific recognized misreading, is surfaced for review, and retains the original OCR text. Verify the pack against every invoice; this rule is not model learning.

## 9. Check API usage and cost

The paid-engine label confirms the selected engine, while the completed scan method indicates the OCR path. To inspect actual usage, open [OpenAI API Usage](https://platform.openai.com/analytics/usage), select the same organization and project as the API key, clear filters as needed, and check the model and UTC time range. Recent usage may take time to appear. API credit is separate from ChatGPT balance.

Model rate limits (TPM, RPM, IPM, or TPD) describe throughput quotas; they are not the per-image price. The cost depends on input image tokens and output tokens. Check the current [OpenAI model pricing](https://developers.openai.com/api/docs/pricing).

## 10. Troubleshooting

- **Local OCR unavailable:** run `Setup.cmd`, install Tesseract 5 with English, then restart BillFlow.
- **API key required:** start `Start-OpenAI.cmd` and enter a valid API key, or configure `OPENAI_API_KEY` before launch.
- **Model unavailable / access error:** confirm the exact model `gpt-6.1-terra` is enabled for the API project and key.
- **Usage not visible immediately:** verify organization, project, model, filters, and UTC reporting period; check again later.
- **No rows or shifted values:** check the image orientation and clarity, compare against the full photo, and add/edit rows manually if needed.
- **Before retrying a paid scan:** check whether the previous request completed. Rescans may cost again.

## Safety reminder

BillFlow assists with reading and checking invoices; it cannot guarantee accuracy. Confirm every critical value against the original image before using figures for inventory, accounting, or purchase import.
