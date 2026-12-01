# Word and Excel in Daybook

Set `DAYBOOK_FILES_DIR` to an existing dedicated directory on your computer, then install the optional Office packages in the same Python environment as the server.

```sh
python3 -m pip install -r office-requirements.txt
export DAYBOOK_FILES_DIR="$HOME/Documents/Daybook"
mkdir -p "$DAYBOOK_FILES_DIR"
python3 server.py
```

Place the documents you want Daybook to work with inside that folder. Relative paths may include visible subfolders. A request such as “Read the budget in Travel.xlsx, then prepare a Word brief called Travel brief.docx summarizing the biggest expenses” lets the assistant read the source and propose a new document. Review the destination and content in the confirmation before approving. Existing destinations cause creation to fail, so each original remains available.

| Tool | Available operation |
| --- | --- |
| `docx_read` | Reads body paragraphs and table-cell text in document order. Returns up to 350 paragraphs and 18,000 characters, with a truncation flag. |
| `docx_create` | Writes a new Word document with the reviewed title and paragraphs. |
| `xlsx_read` | Lists sheet names, or reads a specific rectangular range of up to 200 rows by 30 columns. Dates use ISO text. Formula cells return the last saved result when present. |
| `xlsx_create` | Writes a new single-sheet workbook with a header row. Text values stay literal, including strings beginning with an equals sign. |

Files are processed on the server from the authorized directory. Tool receipts include the relative path and SHA-256 digest. Documents with external relationships, macros or embedded objects are rejected. Source files can be up to 8 MiB with bounded expanded package contents. Charts, page layout, embedded images and Word styles are outside the text-reading workflow. To revise an existing document, request a new filename and review the proposed content.

Run the Office tests with `python3 -m unittest discover -s tests -p 'test_office.py'`.
