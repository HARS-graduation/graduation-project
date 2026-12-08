"""Render the F6.5 markdown records to PDF with Chrome.

Usage (from the repository root):

    python qa/fight-detection/tools/make_pdfs.py

Requires `markdown` (pip install markdown) and Chrome/Edge.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[3]
QA = ROOT / "qa" / "fight-detection"
OUT = QA / "pdf"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

DOCUMENTS = ["BUG-REPORT", "REGRESSION", "ACCEPTANCE"]

TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{title}</title>
<style>
  @page {{ size: A4; margin: 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font: 10.5pt/1.5 "Segoe UI", system-ui, Arial, sans-serif; color: #1b2430; margin: 0; }}
  h1 {{ font-size: 20pt; margin: 0 0 4px; border-bottom: 2px solid #1b2430; padding-bottom: 6px; }}
  h2 {{ font-size: 13.5pt; margin: 20px 0 6px; color: #1b2430; page-break-after: avoid; }}
  h3 {{ font-size: 11.5pt; margin: 14px 0 4px; page-break-after: avoid; }}
  p, li {{ margin: 4px 0; }}
  code {{ font-family: Consolas, monospace; font-size: 9pt; background: #f2f4f7; padding: 1px 4px; border-radius: 3px; }}
  pre {{ background: #f6f8fa; border: 1px solid #dfe3e8; border-radius: 5px; padding: 8px; overflow: hidden; page-break-inside: avoid; }}
  pre code {{ background: none; padding: 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8px 0 12px; font-size: 9pt; page-break-inside: auto; }}
  th, td {{ border: 1px solid #d7dce3; padding: 4px 6px; text-align: left; vertical-align: top; }}
  th {{ background: #eef1f5; font-size: 8.5pt; text-transform: uppercase; letter-spacing: .3px; }}
  tr {{ page-break-inside: avoid; }}
  blockquote {{ margin: 6px 0; padding: 6px 10px; border-left: 3px solid #c62828; background: #fdf3f2; }}
  hr {{ border: 0; border-top: 1px solid #dfe3e8; margin: 14px 0; }}
  a {{ color: #1f5fbf; text-decoration: none; }}
  strong {{ color: #111a24; }}
</style></head><body>
{body}
</body></html>
"""


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    if not CHROME.exists():
        raise SystemExit(f"Chrome not found at {CHROME}")
    for name in DOCUMENTS:
        source = QA / f"{name}.md"
        body = markdown.markdown(
            source.read_text(encoding="utf-8"),
            extensions=["tables", "fenced_code", "sane_lists"],
        )
        html = OUT / f"{name}.html"
        html.write_text(
            TEMPLATE.format(title=name.replace("-", " ").title(), body=body),
            encoding="utf-8",
        )
        pdf = OUT / f"{name}.pdf"
        subprocess.run(
            [
                str(CHROME),
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={pdf}",
                html.as_uri(),
            ],
            check=True,
            capture_output=True,
        )
        print(f"wrote {pdf.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
