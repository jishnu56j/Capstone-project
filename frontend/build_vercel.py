"""Export the existing frontend HTML for Vercel's static output."""
from pathlib import Path

from service import FRONTEND_HTML


output_directory = Path(__file__).with_name("dist")
output_directory.mkdir(exist_ok=True)
(output_directory / "index.html").write_text(FRONTEND_HTML, encoding="utf-8")
