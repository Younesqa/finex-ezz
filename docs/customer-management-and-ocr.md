# Customer management and document extraction

## Setup

1. Apply the database migration from the repository root:
   `python -m alembic upgrade head`
2. Set `GEMINI_API_KEY` in the repository-root `.env` file. The backend reads
   that file through `backend/app/core/config.py`. Never put this key in Flutter
   or commit `.env`; `.env.example` contains placeholders only.
3. Nothing else has to be chosen: documents are read by `gemini-3.5-flash-lite`,
   which is set in `backend/app/services/customer_document_ocr_service.py`. The
   same key serves the currency predictions.
4. Ensure the backend process can write to
   `private_data/customer_document_images` and that the directory is excluded
   from public/static hosting and included in protected backups.

The migration refuses to create the unique document index if existing customer
records contain duplicate document type/number pairs. Resolve those records
before retrying the migration.

## Privacy and review

Selecting the extraction action asks the employee to confirm that the document
image will be sent from the backend to the Google Gemini API. Extraction is not called
before that confirmation, and the image is not saved by the extraction
endpoint. Verify Google's current privacy and data-retention terms for the Gemini
API before sending identity documents. OCR fills only the full name in Arabic and
English, the document number, the country, and the residence city. The English
name is transliterated from the Arabic one. It never uses place of birth as the
residence city. A value with a confidence below 0.35 is left empty. The employee must review and confirm
the returned data; extraction never creates a customer automatically.

Document images submitted with a customer record are validated, normalized, and
stored outside the public web root. The database stores an opaque image key;
the image endpoint checks the employee's customer and document permissions.
The model-reported confidence is an estimate, not a calibrated OCR score.
Passport MRZ check digits are verified locally when a complete TD3 MRZ is
available.

## Customer endpoints

The API is available under `/api/customers` (and the earlier root
`/customers` path is retained for compatibility). Every customer belongs to one
branch, and only the managers and employees of that branch can reach it: for all
others it does not exist (404). One person may be registered in several branches;
a document is unique within a branch. PostgreSQL enforces the
branch rule itself (row-level security) and writes the audit events of customers and
beneficiaries. Viewing customer records, managing
customer records, viewing documents, and viewing financial statements use
separate permissions.

Statement export is available as Excel-compatible CSV. The mobile app also
supports printing the filtered statement as PDF.
