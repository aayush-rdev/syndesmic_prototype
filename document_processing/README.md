# Document Processing Module

## Overview

The Document Processing Module is responsible for ingesting PDF documents and converting their contents into machine-readable text for downstream analysis.

Developed as part of **Syndesmic**, this component provides the initial document extraction layer within a larger document intelligence pipeline.

## Features

- **PDF Ingestion:** Automatically identifies PDF files within a designated input directory.
- **Text Extraction:** Extracts text from individual PDF pages using PyPDF.
- **Layout-Aware Extraction:** Utilizes PyPDF's layout extraction mode to preserve document structure where possible.
- **Batch Processing:** Processes multiple PDF files within a single execution.
- **Text Export:** Saves extracted document contents as individual `.txt` files.
- **UTF-8 Encoding:** Supports consistent text output encoding.

## Architecture

The extraction process follows a straightforward pipeline:

1. Locate PDF documents in the input directory.
2. Initialize a PDF reader for each document.
3. Extract text from each page.
4. Combine extracted page contents.
5. Store extracted text in a document dictionary.
6. Export each document as a `.txt` file.

## Project Structure

```text
document_processing/
├── pdf_extractor.py
└── README.md

data/
└── input PDFs

outputs/
└── extracted text files
```

## Dependencies

- Python 3.10+
- pypdf

Install dependencies:

```bash
pip install pypdf
```

## Usage

Place PDF documents inside the `data/` directory.

Run the extraction module:

```bash
python pdf_extractor.py
```

Extracted text files will automatically be saved in the `outputs/` directory.

## Output

Each processed PDF generates a corresponding `.txt` file containing its extracted text.

Example:

```text
data/
└── example.pdf

outputs/
└── example.txt
```

## Limitations

- Text extraction depends on the PDF's underlying text layer.
- Scanned documents without embedded text may require OCR.
- Complex tables, columns, and formatting may not be perfectly preserved.
- The current implementation processes PDFs in the specified directory rather than recursively searching subdirectories.

## Role Within
