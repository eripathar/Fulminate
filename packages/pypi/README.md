# Fulminate Reco

The `fulminate` Python package compares a purchase register with GSTR-2B JSON for a selected month and generates an Excel reconciliation workbook. It processes your files locally.

> **Extremely experimental.** Intended for testing and feedback. Independently verify results before relying on them.

## Install

Use Python 3.12 or later and allow at least 1 GiB of available RAM.

```sh
python -m pip install --pre fulminate
```

## Reconcile a month

Run this April 2025 example from the folder containing your purchase register (`books.xlsx`) and GSTR-2B JSON (`2b-april.json`).

```sh
python -m fulminate reco purchase-2b --period 042025 --workbook books.xlsx --two-b 2b-april.json --out reconciliation.xlsx
```

Open `reconciliation.xlsx` to review the summary, matches, differences, and invoices found in only one source.

## Common variations

- **Tally** — pass the B2B Voucher Register as `--workbook`. For a separate credit or debit note register, add `--tally-creditnotes notes.xlsx`.
- **Multiple months** — repeat `--period` for each month, for example `--period 042025 --period 052025`. Pass every GSTR-2B JSON file, including each part of a split return, with its own `--two-b` option.
- **Blank register** — run `python -m fulminate template purchase` to generate an Excel template.

## Share a completed reconciliation

Create an HTML draft for your client listing invoices in the purchase register that are missing from GSTR-2B.

```sh
python -m fulminate reco share --workbook reconciliation.xlsx --recipient client --finding books_only --out client-review.html --json
```

If Share finds matching invoices, open `client-review.html` and review the draft before sending it. A result with `message_count: 0` means there are no invoices for that finding. Use `--recipient supplier` for supplier messages. See the [Share options](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md#share-a-completed-reconciliation) for other findings and supplier selection.

## Troubleshooting

- **Pip cannot find a matching version** — check `python --version` and include `--pre` in the install command for this alpha release.
- **Register columns are wrong or missing** — run `python -m fulminate reco inspect --workbook books.xlsx` to see the detected worksheet and columns. For overrides, see the [mapping options](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md#common-options).
- **The 2B input is rejected** — use the original GSTR-2B JSON for the business and months you selected. Include every file if a return was split.
- **Reconciliation asks for a decision** — follow the [review instructions](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md#review-and-json-output) before rerunning.
- **The output path is rejected** — give `--out` a new filename in an existing folder. Fulminate preserves existing output files.

## Reference

For the full CLI options, settings, and error codes, see the [CLI reference](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md).

The `fulminate-reco` skill uses this Python package. See [agent setup](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/REFERENCE.md#agent-installation).

Fulminate is MIT-licensed and unaffiliated with GSTN. [Privacy](https://github.com/eripathar/Fulminate/blob/main/PRIVACY.md) · [Disclaimer](https://github.com/eripathar/Fulminate/blob/main/DISCLAIMER.md) · [MIT License](https://github.com/eripathar/Fulminate/blob/main/LICENSE)
