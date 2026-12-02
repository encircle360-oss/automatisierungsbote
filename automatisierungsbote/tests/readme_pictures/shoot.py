"""Takes the pictures of the README from a site that `seed.py` built, with a headless Chromium, and writes them as
`docs/bilder/<name>.png`: each picture is the part of the page that matters, without the sidebars of the desk, brought
to 256 colours and saved without metadata.

It runs outside the bench, with Python, Playwright, Chromium and Pillow:

	PICTURES_URL=http://127.0.0.1:8000 PICTURES_PASSWORD_FILE=<file> python3 shoot.py docs/bilder [name ...]

`PICTURES_URL` is the desk of the site the seed built, `PICTURES_PASSWORD_FILE` a file with the password given to
`seed.build`, and the names choose pictures (all of them by default). Nothing on the site is changed; the dialog of
the upload is opened and closed again without a file."""

import argparse
import io
import json
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from PIL import Image
from playwright.sync_api import Page, sync_playwright

USER = "erika.muster@example.com"
COMPANY = "Musterwerk Nord GmbH"
# Tall enough that no page of the pictures scrolls, so that a picture is one clip of the window.
HEIGHT = 2400
# The sidebars of the desk and of the form carry nothing the pictures show; the page takes their width and the whole
# width of the window, as the desk's own full-width setting does, so that a picture has no empty margins.
CSS = """
.body-sidebar-container, .body-sidebar, .layout-side-section, .form-footer { display: none !important; }
.layout-main-section-wrapper { width: 100% !important; max-width: 100% !important; flex: 1 1 100% !important; }
body { --page-max-width: 100% !important; }
"""


@dataclass(frozen=True)
class Picture:
	name: str
	path: Callable[[Page], str]
	bottom: str
	"""The element whose lower edge ends the picture."""
	width: int = 1280
	margin: int = 16
	"""The space below that element; a list ends at a row and takes none, so that the next row does not show."""
	act: Callable[[Page], str] | None = None
	"""What is done on the page before the picture; it names an element the picture takes in as well."""


def first(page: Page, doctype: str, filters: dict) -> str:
	"""The name of the latest record of a type that matches the filters, read through the REST API as the user."""
	response = page.request.get(
		f"{base()}/api/resource/{quote(doctype)}",
		params={"filters": json.dumps(filters), "order_by": "creation desc", "limit_page_length": "1"},
	)
	return response.json()["data"][0]["name"]


def decision(**filters) -> Callable[[Page], str]:
	return lambda page: f"/app/automation-decision/{first(page, 'Automation Decision', filters)}"


def upload_dialog(page: Page) -> str:
	page.get_by_role("button", name="Belege hochladen").click()
	page.wait_for_selector(".modal.show .modal-content")
	page.wait_for_timeout(800)
	return ".modal.show .modal-content"


ROW = ".frappe-list .result .list-row-container >> nth={}"
PRESENTATION = ".form-dashboard details:has(h5.abote-group)"

PICTURES = (
	Picture("entscheidungen", lambda page: "/app/automation-decision", ROW.format(13), margin=0),
	Picture(
		"entscheidung-zahlungseingang",
		decision(rule_key="bank.customer_payment.mwn", executed=0, review=["is", "not set"]),
		PRESENTATION,
	),
	Picture(
		"entscheidung-eingangsrechnung",
		decision(subject_type="File", rule_key="documents.invoice.mwn"),
		PRESENTATION,
	),
	Picture(
		"regel",
		lambda page: "/app/automation-rule/bank.customer_payment.mwn-v1",
		".frappe-control[data-fieldname='action']",
	),
	Picture(
		"einstellungen",
		lambda page: f"/app/automation-company-settings/{quote(COMPANY)}",
		".form-section:has([data-fieldname='model_setup'])",
	),
	Picture(
		"schattenvergleich",
		lambda page: (
			"/app/query-report/Shadow Comparison?"
			+ f"company={quote(COMPANY)}&from_date=2026-09-01&to_date=2026-11-30"
		),
		".report-wrapper .dt-scrollable",
		width=2240,
	),
	Picture(
		"belege-hochladen", lambda page: "/app/purchase-invoice", ROW.format(4), margin=0, act=upload_dialog
	),
)


def base() -> str:
	return os.environ.get("PICTURES_URL", "http://127.0.0.1:8000").rstrip("/")


def box(page: Page, selector: str) -> dict:
	found = page.locator(selector).first.bounding_box()
	if found is None:
		raise RuntimeError(f"nothing on the page matches {selector}")
	return found


def take(page: Page, picture: Picture) -> bytes:
	page.set_viewport_size({"width": picture.width, "height": HEIGHT})
	page.goto(base() + picture.path(page))
	page.wait_for_load_state("networkidle")
	page.wait_for_timeout(1500)
	page.mouse.move(picture.width - 1, HEIGHT - 1)
	boxes = [box(page, ".page-head:visible"), box(page, picture.bottom)]
	if picture.act:
		boxes.append(box(page, picture.act(page)))
	head = boxes[0]
	bottom = max(found["y"] + found["height"] for found in boxes)
	region = {
		"x": head["x"],
		"y": head["y"],
		"width": head["width"],
		"height": bottom - head["y"] + picture.margin,
	}
	return page.screenshot(clip={key: round(value) for key, value in region.items()}, animations="disabled")


def small(png: bytes) -> bytes:
	"""The picture in 256 colours, without metadata."""
	image = (
		Image.open(io.BytesIO(png)).convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT, dither=0)
	)
	out = io.BytesIO()
	image.save(out, format="PNG", optimize=True)
	return out.getvalue()


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("out", type=Path)
	parser.add_argument("names", nargs="*")
	args = parser.parse_args()
	chosen = [picture for picture in PICTURES if not args.names or picture.name in args.names]
	password = Path(os.environ["PICTURES_PASSWORD_FILE"]).read_text().strip()
	args.out.mkdir(parents=True, exist_ok=True)
	with sync_playwright() as playwright:
		browser = playwright.chromium.launch(
			executable_path=shutil.which("chromium") or shutil.which("google-chrome-stable")
		)
		context = browser.new_context(
			viewport={"width": 1280, "height": HEIGHT}, locale="de-DE", timezone_id="Europe/Berlin"
		)
		if not context.request.post(f"{base()}/api/method/login", data={"usr": USER, "pwd": password}).ok:
			sys.stderr.write("login failed\n")
			return 2
		# The style is in place before the desk lays out a page, so that tables take the width it gives them.
		context.add_init_script(
			"document.addEventListener('DOMContentLoaded', () => {"
			"const style = document.createElement('style');"
			f"style.textContent = {json.dumps(CSS)};"
			"document.head.appendChild(style); });"
		)
		page = context.new_page()
		for picture in chosen:
			target = args.out / f"{picture.name}.png"
			target.write_bytes(small(take(page, picture)))
			sys.stdout.write(f"{target} {target.stat().st_size} bytes\n")
		browser.close()
	return 0


if __name__ == "__main__":
	sys.exit(main())
