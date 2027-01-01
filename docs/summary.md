# BillFlow Local — Project Summary

BillFlow helps a person review purchase information read from supplier invoices, purchase printouts, or purchase-screen images. It combines OCR with checks for incomplete or inconsistent readings, while leaving the final judgment to the operator.

## Product boundaries

- Designed for use on one computer; the web interface talks to a local Python process.
- Offers local OCR and an optional paid OpenAI OCR path.
- Keeps review, correction, and export under human control. It does not automatically approve or post purchases.
- Produces review data and provisional import drafts; it is not a verified accounting or inventory system.

## Where to go next

- [README](../README.md) for the developer entry point and project layout.
- [User instructions](instructions.md) for operating the application.
- [CSV format notes](FORMAT.md) for the provisional 34-column draft format.
