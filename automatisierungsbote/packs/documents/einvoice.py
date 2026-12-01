"""An e-invoice of EN 16931 read into the structure of a document, without Frappe and without a model.

The syntaxes are the two the standard names: UN/CEFACT Cross Industry Invoice (CII) and UBL 2.1, invoice and credit
note. A file is either that XML or a PDF with such an XML embedded, as the hybrid formats carry it. `read` takes the
bytes of a file and answers the structure or, for what is no e-invoice, None and the reason; it never raises.

The structure has the sections of `SECTIONS` and `LISTS`; every value is a string and "" says the e-invoice does
not carry it, so that a reading of the printed document can be compared with it field by field. Amounts and
quantities are plain decimal numbers with their sign, dates are ISO dates, and the codes of the e-invoice are
mapped to the words of `DOCUMENT_TYPES`, `VAT_CATEGORIES` and `PAYMENT_MEANS`.

XML is parsed with the standard library's expat and a document with a DOCTYPE is refused: entities and external
entities can only be declared in one, so neither is ever expanded or fetched."""

import io
import re
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import NamedTuple
from xml.parsers import expat

from pypdf import PasswordType, PdfReader

MAX_BYTES = 10 * 1024 * 1024
"""The largest file read: a PDF or an XML above it is not parsed."""
MAX_EMBEDDED = 20
"""How many embedded XML files of a PDF are looked at."""

TOO_LARGE = "too_large"
NOT_XML = "not_xml"
DOCTYPE = "doctype"
NOT_AN_EINVOICE = "not_an_einvoice"
UNREADABLE_PDF = "unreadable_pdf"
ENCRYPTED_PDF = "encrypted_pdf"
NO_EMBEDDED_XML = "no_embedded_xml"

CII = "CII"
UBL = "UBL"
# The names the hybrid formats give the XML they embed; any other embedded XML is looked at after these.
KNOWN_NAMES = ("factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml", "ubl-invoice.xml")

ADDRESS = ("street", "address_line_2", "postcode", "city", "country")
SECTIONS: dict[str, tuple[str, ...]] = {
	"document": (
		"number",
		"issue_date",
		"type",
		"currency",
		"buyer_reference",
		"order_reference",
		"contract_reference",
		"preceding_invoice_number",
		"preceding_invoice_date",
		"delivery_date",
		"period_start",
		"period_end",
	),
	"seller": (
		"name",
		"trading_name",
		*ADDRESS,
		"vat_id",
		"tax_number",
		"registration",
		"contact_name",
		"email",
		"phone",
	),
	"buyer": ("name", *ADDRESS, "vat_id", "customer_number"),
	"addressee": ("kind", "name_as_printed", "evidence"),
	"payee": ("name", "identifier"),
	"delivery": ("name", *ADDRESS),
	"payment": (
		"means",
		"status",
		"status_text",
		"mandate_reference",
		"creditor_identifier",
		"debited_iban",
		"payment_reference",
		"terms_text",
		"due_date",
		"discount_percent",
		"discount_days",
		"discount_amount",
		"discount_date",
	),
	"totals": (
		"sum_of_line_net",
		"allowances",
		"charges",
		"total_net",
		"total_vat",
		"total_gross",
		"prepaid",
		"rounding",
		"amount_due",
	),
}
"""The sections of the structure and their fields. The addressee is what a reading decides, an e-invoice does not
state it, so it stays empty here."""
SECTION_LISTS: dict[str, dict[str, tuple[str, ...]]] = {
	"document": {"notes": ("text",)},
	"payment": {"accounts": ("iban", "bic", "account_holder", "bank_name", "role")},
}
"""The lists inside a section and the fields of their items."""
LISTS: dict[str, tuple[str, ...]] = {
	"vat_breakdown": ("category", "rate", "taxable_amount", "tax_amount", "exemption_reason"),
	"lines": (
		"position",
		"item_name",
		"description",
		"seller_item_number",
		"quantity",
		"unit",
		"unit_net_price",
		"allowance_amount",
		"charge_amount",
		"line_net_amount",
		"vat_rate",
		"vat_category",
		"period_start",
		"period_end",
		"order_line_reference",
	),
	"uncertain": ("field", "note"),
}
"""The lists of the structure and the fields of their items. `uncertain` is what a reading doubts, an e-invoice
has none."""

# UNTDID 1001 document type codes -> the word of the structure; any other code is "other".
DOCUMENT_TYPES = {
	"380": "invoice",
	"389": "invoice",
	"326": "invoice",
	"383": "invoice",
	"386": "invoice",
	"751": "invoice",
	"384": "correction",
	"381": "credit_note",
	"261": "credit_note",
	"262": "credit_note",
	"296": "credit_note",
	"308": "credit_note",
	"81": "credit_note",
	"83": "credit_note",
	"532": "credit_note",
	"325": "proforma",
}
# UNTDID 5305 VAT category codes -> the word of the structure; a code that is not here stays empty.
VAT_CATEGORIES = {
	"S": "standard",
	"L": "standard",
	"M": "standard",
	"Z": "zero",
	"E": "exempt",
	"AE": "reverse_charge",
	"K": "intra_community",
	"G": "export",
	"O": "not_subject",
}
# UNTDID 4461 payment means codes -> how the invoice is paid. A code that is not here ("not defined", "mutually
# defined", a standing agreement, clearing between partners) says nothing, and `means_undefined` of the meta data
# records that the invoice carried codes but none of them says it.
PAYMENT_MEANS = {
	"2": "transfer",
	"3": "direct_debit",
	"10": "cash",
	"20": "other",
	"30": "transfer",
	"31": "transfer",
	"42": "transfer",
	"48": "card",
	"49": "direct_debit",
	"54": "card",
	"55": "card",
	"58": "transfer",
	"59": "direct_debit",
}
# UN/ECE Recommendation 20 codes that name the same unit as another one: the piece is H87, EA, NAR, XPP and C62.
UNIT_GROUPS = {"H87": "C62", "EA": "C62", "NAR": "C62", "XPP": "C62"}

_DISCOUNT = re.compile(r"#SKONTO#TAGE=(\d+)#PROZENT=([\d.,]+)", re.IGNORECASE)
_XML_NAME = re.compile(r"\.xml$", re.IGNORECASE)
_DATE = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})(?:T.*|Z|[+-]\d{2}:\d{2})?")
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"
_PDF_MARK = b"%PDF-"


class Result(NamedTuple):
	"""The structure of the e-invoice, or None and why the bytes are none."""

	data: dict | None
	reason: str


class _Refused(Exception):
	def __init__(self, reason: str):
		super().__init__(reason)
		self.reason = reason


def unit_group(code: str) -> str:
	"""The code of the unit group a UN/ECE unit code belongs to, so that H87 and EA compare equal to C62."""
	code = code.strip().upper()
	return UNIT_GROUPS.get(code, code)


def _block(partial: dict | None, fields: dict[str, tuple[str, ...]] | tuple[str, ...], lists=None) -> dict:
	partial = partial or {}
	block = {field: str(partial.get(field) or "") for field in fields}
	for name, item in (lists or {}).items():
		block[name] = [_block(entry, item) for entry in partial.get(name) or []]
	return block


def complete(partial: dict | None = None) -> dict:
	"""`partial` brought to the full structure: a missing value is "", a missing list empty and an unknown key
	dropped."""
	partial = partial or {}
	structure: dict = {
		section: _block(partial.get(section), fields, SECTION_LISTS.get(section))
		for section, fields in SECTIONS.items()
	}
	for name, fields in LISTS.items():
		structure[name] = [_block(entry, fields) for entry in partial.get(name) or []]
	return structure


def read(content: bytes) -> Result:
	"""The e-invoice of a standalone XML file or of the XML embedded in a PDF; None and the reason otherwise."""
	if len(content) > MAX_BYTES:
		return Result(None, TOO_LARGE)
	if content.removeprefix(_BYTE_ORDER_MARK).lstrip().startswith(b"<"):
		return parse_xml(content)
	if _PDF_MARK in content[:1024]:
		return _read_pdf(content)
	return Result(None, NOT_AN_EINVOICE)


def parse_xml(content: bytes) -> Result:
	"""The structure of an XML file: a CII or UBL invoice or credit note."""
	if len(content) > MAX_BYTES:
		return Result(None, TOO_LARGE)
	try:
		root = _parse(content)
	except _Refused as refused:
		return Result(None, refused.reason)
	name = _local(root)
	if name == "CrossIndustryInvoice":
		return Result(_cii(root), "")
	if name in ("Invoice", "CreditNote"):
		return Result(_ubl(root), "")
	return Result(None, NOT_AN_EINVOICE)


def _read_pdf(content: bytes) -> Result:
	try:
		reader = PdfReader(io.BytesIO(content))
		# A file that only restricts printing or copying has an empty user password.
		if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
			return Result(None, ENCRYPTED_PDF)
		files = reader.attachments
		names = sorted((name for name in files if _XML_NAME.search(name)), key=_rank)[:MAX_EMBEDDED]
		embedded = [(name, blob) for name in names for blob in files[name]]
	except Exception:  # a damaged file can fail with any error of the reader
		return Result(None, UNREADABLE_PDF)
	failure = NO_EMBEDDED_XML
	for name, blob in embedded:
		result = parse_xml(blob)
		if result.data is not None:
			result.data["_meta"]["attachment"] = name
			return result
		failure = failure if failure != NO_EMBEDDED_XML else result.reason
	return Result(None, failure)


def _rank(name: str) -> int:
	"""The names of the hybrid formats first, in the order of KNOWN_NAMES, then any other XML file."""
	base = name.rsplit("/", 1)[-1].lower()
	return KNOWN_NAMES.index(base) if base in KNOWN_NAMES else len(KNOWN_NAMES)


def _refuse_doctype(*_arguments: object) -> None:
	raise _Refused(DOCTYPE)


def _qualified(name: str) -> str:
	"""expat gives a namespaced name as "uri}local"; the tree of ElementTree spells it "{uri}local"."""
	return "{" + name if "}" in name else name


def _parse(content: bytes) -> ET.Element:
	"""The root of an XML document without a DOCTYPE; raises _Refused with the reason."""
	builder = ET.TreeBuilder()
	parser = expat.ParserCreate(None, "}")
	parser.buffer_text = True
	parser.StartElementHandler = lambda name, attributes: builder.start(
		_qualified(name), {_qualified(key): value for key, value in attributes.items()}
	)
	parser.EndElementHandler = lambda name: builder.end(_qualified(name))
	parser.CharacterDataHandler = builder.data
	parser.StartDoctypeDeclHandler = _refuse_doctype
	try:
		parser.Parse(content, True)
	except expat.ExpatError:
		raise _Refused(NOT_XML) from None
	return builder.close()


# Elements are read by their local names, so that a prefix other than the usual one reads the same.


def _local(node: ET.Element) -> str:
	return node.tag.rsplit("}", 1)[-1]


def _all(node: ET.Element | None, *path: str) -> list[ET.Element]:
	found = [] if node is None else [node]
	for name in path:
		found = [child for item in found for child in item if _local(child) == name]
	return found


def _one(node: ET.Element | None, *path: str) -> ET.Element | None:
	found = _all(node, *path)
	return found[0] if found else None


def _s(node: ET.Element | None, *path: str) -> str:
	found = _one(node, *path)
	return (found.text or "").strip() if found is not None else ""


def _attribute(node: ET.Element | None, name: str) -> str:
	return (node.get(name) or "").strip() if node is not None else ""


def _num(text: str) -> str:
	"""An amount or quantity as a plain decimal number with its sign; "" for what is no finite number."""
	try:
		number = Decimal(text.strip())
	except InvalidOperation:
		return ""
	return format(number, "f") if number.is_finite() else ""


def _iso(text: str) -> str:
	"""A date of YYYYMMDD or YYYY-MM-DD, with a time or zone after it or not, as an ISO date; "" for no date."""
	found = _DATE.fullmatch(text.strip())
	try:
		return date(*(int(part) for part in found.groups())).isoformat() if found else ""
	except ValueError:
		return ""


def _meta(syntax: str, type_code: str, means_codes: list[str], means: str) -> dict:
	return {
		"syntax": syntax,
		"type_code": type_code,
		"means_codes": means_codes,
		"means_undefined": bool(means_codes) and not means,
	}


def _discount(terms: str) -> tuple[str, str]:
	"""The days and the percent of a discount written as `#SKONTO#TAGE=8#PROZENT=2.00#`."""
	found = _DISCOUNT.search(terms)
	return (found.group(1), _num(found.group(2).replace(",", "."))) if found else ("", "")


def _status(means: str, due: str, prepaid: str) -> str:
	if means == "direct_debit":
		return "debit_announced"
	paid = bool(due) and Decimal(due) == 0 and bool(prepaid) and Decimal(prepaid) > 0
	return "paid" if paid else ""


def _adjustments(sums: list[tuple[bool, str]]) -> tuple[str, str]:
	"""The allowance and the charge of a line as the sum of its adjustments, "" where it has none."""
	allowances = [Decimal(amount) for charge, amount in sums if not charge and amount]
	charges = [Decimal(amount) for charge, amount in sums if charge and amount]
	return (
		format(sum(allowances, Decimal(0)), "f") if allowances else "",
		format(sum(charges, Decimal(0)), "f") if charges else "",
	)


# ---------------------------------------------------------------------------------------------------------------
# CII


def _cii_date(node: ET.Element | None, *path: str) -> str:
	return _iso(_s(node, *path, "DateTimeString"))


def _cii_party(party: ET.Element | None) -> dict:
	address = _one(party, "PostalTradeAddress")
	legal = _one(party, "SpecifiedLegalOrganization")
	contact = _one(party, "DefinedTradeContact")
	found = {
		"name": _s(party, "Name"),
		"trading_name": _s(legal, "TradingBusinessName"),
		"street": _s(address, "LineOne"),
		"address_line_2": " ".join(
			line for line in (_s(address, "LineTwo"), _s(address, "LineThree")) if line
		),
		"postcode": _s(address, "PostcodeCode"),
		"city": _s(address, "CityName"),
		"country": _s(address, "CountryID"),
		"registration": _s(legal, "ID"),
		"contact_name": _s(contact, "PersonName"),
		"email": _s(contact, "EmailURIUniversalCommunication", "URIID"),
		"phone": _s(contact, "TelephoneUniversalCommunication", "CompleteNumber"),
		"customer_number": _s(party, "ID"),
		"identifier": _s(party, "ID"),
	}
	for registration in _all(party, "SpecifiedTaxRegistration", "ID"):
		scheme = _attribute(registration, "schemeID").upper()
		if scheme in ("VA", "FC"):
			found["vat_id" if scheme == "VA" else "tax_number"] = (registration.text or "").strip()
	return found


def _cii_payment(settlement: ET.Element | None, terms: ET.Element | None, sums: ET.Element | None) -> tuple:
	"""The payment, the codes of the means and the word of the means."""
	codes, accounts, means, debited = [], [], "", ""
	for entry in _all(settlement, "SpecifiedTradeSettlementPaymentMeans"):
		code = _s(entry, "TypeCode")
		codes.append(code)
		means = means or PAYMENT_MEANS.get(code, "")
		creditor = _one(entry, "PayeePartyCreditorFinancialAccount")
		bank = _one(entry, "PayeeSpecifiedCreditorFinancialInstitution")
		number = _s(creditor, "IBANID") or _s(creditor, "ProprietaryID")
		if number or _s(bank, "BICID"):
			accounts.append(
				{
					"iban": number,
					"bic": _s(bank, "BICID"),
					"account_holder": _s(creditor, "AccountName"),
					"bank_name": _s(bank, "Name"),
				}
			)
		debited = debited or _s(entry, "PayerPartyDebtorFinancialAccount", "IBANID")
	text = _s(terms, "Description")
	days, percent = _discount(text)
	due = _num(_s(sums, "DuePayableAmount"))
	payment = {
		"means": means,
		"status": _status(means, due, _num(_s(sums, "TotalPrepaidAmount"))),
		"accounts": accounts,
		"mandate_reference": _s(terms, "DirectDebitMandateID"),
		"creditor_identifier": _s(settlement, "CreditorReferenceID"),
		"debited_iban": debited,
		"payment_reference": _s(settlement, "PaymentReference"),
		"terms_text": text,
		"due_date": _cii_date(terms, "DueDateDateTime"),
		"discount_percent": percent,
		"discount_days": days,
	}
	return payment, codes, means


def _cii_line(line: ET.Element) -> dict:
	product = _one(line, "SpecifiedTradeProduct")
	agreement = _one(line, "SpecifiedLineTradeAgreement")
	quantity = _one(line, "SpecifiedLineTradeDelivery", "BilledQuantity")
	settlement = _one(line, "SpecifiedLineTradeSettlement")
	tax = _one(settlement, "ApplicableTradeTax")
	allowance, charge = _adjustments(
		[
			(
				_s(item, "ChargeIndicator", "Indicator").lower() == "true",
				_num(_s(item, "ActualAmount")),
			)
			for item in _all(settlement, "SpecifiedTradeAllowanceCharge")
		]
	)
	return {
		"position": _s(line, "AssociatedDocumentLineDocument", "LineID"),
		"item_name": _s(product, "Name"),
		"description": _s(product, "Description"),
		"seller_item_number": _s(product, "SellerAssignedID"),
		"quantity": _num(quantity.text or "") if quantity is not None else "",
		"unit": _attribute(quantity, "unitCode"),
		"unit_net_price": _num(_s(agreement, "NetPriceProductTradePrice", "ChargeAmount")),
		"allowance_amount": allowance,
		"charge_amount": charge,
		"line_net_amount": _num(
			_s(settlement, "SpecifiedTradeSettlementLineMonetarySummation", "LineTotalAmount")
		),
		"vat_rate": _num(_s(tax, "RateApplicablePercent")),
		"vat_category": VAT_CATEGORIES.get(_s(tax, "CategoryCode"), ""),
		"period_start": _cii_date(settlement, "BillingSpecifiedPeriod", "StartDateTime"),
		"period_end": _cii_date(settlement, "BillingSpecifiedPeriod", "EndDateTime"),
		"order_line_reference": _s(agreement, "BuyerOrderReferencedDocument", "LineID"),
	}


def _cii(root: ET.Element) -> dict:
	header = _one(root, "ExchangedDocument")
	trade = _one(root, "SupplyChainTradeTransaction")
	agreement = _one(trade, "ApplicableHeaderTradeAgreement")
	delivery = _one(trade, "ApplicableHeaderTradeDelivery")
	settlement = _one(trade, "ApplicableHeaderTradeSettlement")
	sums = _one(settlement, "SpecifiedTradeSettlementHeaderMonetarySummation")
	terms = _one(settlement, "SpecifiedTradePaymentTerms")
	preceding = _one(settlement, "InvoiceReferencedDocument")
	code = _s(header, "TypeCode")
	payment, means_codes, means = _cii_payment(settlement, terms, sums)
	data = {
		"document": {
			"number": _s(header, "ID"),
			"issue_date": _cii_date(header, "IssueDateTime"),
			"type": DOCUMENT_TYPES.get(code, "other" if code else ""),
			"currency": _s(settlement, "InvoiceCurrencyCode"),
			"buyer_reference": _s(agreement, "BuyerReference"),
			"order_reference": _s(agreement, "BuyerOrderReferencedDocument", "IssuerAssignedID"),
			"contract_reference": _s(agreement, "ContractReferencedDocument", "IssuerAssignedID"),
			"preceding_invoice_number": _s(preceding, "IssuerAssignedID"),
			"preceding_invoice_date": _cii_date(preceding, "FormattedIssueDateTime"),
			"delivery_date": _cii_date(delivery, "ActualDeliverySupplyChainEvent", "OccurrenceDateTime"),
			"period_start": _cii_date(settlement, "BillingSpecifiedPeriod", "StartDateTime"),
			"period_end": _cii_date(settlement, "BillingSpecifiedPeriod", "EndDateTime"),
			"notes": [{"text": _s(note)} for note in _all(header, "IncludedNote", "Content") if _s(note)],
		},
		"seller": _cii_party(_one(agreement, "SellerTradeParty")),
		"buyer": _cii_party(_one(agreement, "BuyerTradeParty")),
		"payee": _cii_party(_one(settlement, "PayeeTradeParty")),
		"delivery": _cii_party(_one(delivery, "ShipToTradeParty")),
		"payment": payment,
		"totals": {
			"sum_of_line_net": _num(_s(sums, "LineTotalAmount")),
			"allowances": _num(_s(sums, "AllowanceTotalAmount")),
			"charges": _num(_s(sums, "ChargeTotalAmount")),
			"total_net": _num(_s(sums, "TaxBasisTotalAmount")),
			"total_vat": _num(_s(sums, "TaxTotalAmount")),
			"total_gross": _num(_s(sums, "GrandTotalAmount")),
			"prepaid": _num(_s(sums, "TotalPrepaidAmount")),
			"rounding": _num(_s(sums, "RoundingAmount")),
			"amount_due": _num(_s(sums, "DuePayableAmount")),
		},
		"vat_breakdown": [
			{
				"category": VAT_CATEGORIES.get(_s(tax, "CategoryCode"), ""),
				"rate": _num(_s(tax, "RateApplicablePercent")),
				"taxable_amount": _num(_s(tax, "BasisAmount")),
				"tax_amount": _num(_s(tax, "CalculatedAmount")),
				"exemption_reason": _s(tax, "ExemptionReason"),
			}
			for tax in _all(settlement, "ApplicableTradeTax")
			if _s(tax, "TypeCode") in ("", "VAT")
		],
		"lines": [_cii_line(line) for line in _all(trade, "IncludedSupplyChainTradeLineItem")],
	}
	structure = complete(data)
	structure["_meta"] = _meta(CII, code, means_codes, means)
	return structure


# ---------------------------------------------------------------------------------------------------------------
# UBL


def _ubl_party(party: ET.Element | None) -> dict:
	address = _one(party, "PostalAddress")
	legal = _one(party, "PartyLegalEntity")
	contact = _one(party, "Contact")
	registered = _s(legal, "RegistrationName")
	known_as = _s(party, "PartyName", "Name")
	found = {
		"name": registered or known_as,
		"trading_name": known_as if registered and known_as != registered else "",
		"street": _s(address, "StreetName"),
		"address_line_2": " ".join(
			line for line in (_s(address, "AdditionalStreetName"), _s(address, "AddressLine", "Line")) if line
		),
		"postcode": _s(address, "PostalZone"),
		"city": _s(address, "CityName"),
		"country": _s(address, "Country", "IdentificationCode"),
		"registration": _s(legal, "CompanyID"),
		"contact_name": _s(contact, "Name"),
		"email": _s(contact, "ElectronicMail"),
		"phone": _s(contact, "Telephone"),
		"identifier": _s(party, "PartyIdentification", "ID"),
	}
	found["customer_number"] = found["identifier"]
	for scheme in _all(party, "PartyTaxScheme"):
		name = _s(scheme, "TaxScheme", "ID").upper()
		if name:
			found["vat_id" if name == "VAT" else "tax_number"] = _s(scheme, "CompanyID")
	return found


def _ubl_delivery(delivery: ET.Element | None) -> dict:
	address = _one(delivery, "DeliveryLocation", "Address")
	return {
		"name": _s(delivery, "DeliveryParty", "PartyName", "Name"),
		"street": _s(address, "StreetName"),
		"address_line_2": _s(address, "AdditionalStreetName"),
		"postcode": _s(address, "PostalZone"),
		"city": _s(address, "CityName"),
		"country": _s(address, "Country", "IdentificationCode"),
	}


def _ubl_line(line: ET.Element, credit: bool) -> dict:
	item = _one(line, "Item")
	quantity = _one(line, "CreditedQuantity" if credit else "InvoicedQuantity")
	tax = _one(item, "ClassifiedTaxCategory")
	allowance, charge = _adjustments(
		[
			(_s(entry, "ChargeIndicator").lower() == "true", _num(_s(entry, "Amount")))
			for entry in _all(line, "AllowanceCharge")
		]
	)
	return {
		"position": _s(line, "ID"),
		"item_name": _s(item, "Name"),
		"description": _s(item, "Description"),
		"seller_item_number": _s(item, "SellersItemIdentification", "ID"),
		"quantity": _num(quantity.text or "") if quantity is not None else "",
		"unit": _attribute(quantity, "unitCode"),
		"unit_net_price": _num(_s(line, "Price", "PriceAmount")),
		"allowance_amount": allowance,
		"charge_amount": charge,
		"line_net_amount": _num(_s(line, "LineExtensionAmount")),
		"vat_rate": _num(_s(tax, "Percent")),
		"vat_category": VAT_CATEGORIES.get(_s(tax, "ID"), ""),
		"period_start": _iso(_s(line, "InvoicePeriod", "StartDate")),
		"period_end": _iso(_s(line, "InvoicePeriod", "EndDate")),
		"order_line_reference": _s(line, "OrderLineReference", "LineID"),
	}


def _ubl_payment(root: ET.Element, totals: dict) -> tuple:
	codes, accounts, means, mandate, reference, debited = [], [], "", "", "", ""
	for entry in _all(root, "PaymentMeans"):
		code = _s(entry, "PaymentMeansCode")
		codes.append(code)
		means = means or PAYMENT_MEANS.get(code, "")
		reference = reference or _s(entry, "PaymentID")
		account = _one(entry, "PayeeFinancialAccount")
		if account is not None:
			accounts.append(
				{
					"iban": _s(account, "ID"),
					"bic": _s(account, "FinancialInstitutionBranch", "ID"),
					"account_holder": _s(account, "Name"),
					"bank_name": "",
				}
			)
		mandate = mandate or _s(entry, "PaymentMandate", "ID")
		debited = debited or _s(entry, "PaymentMandate", "PayerFinancialAccount", "ID")
	creditor = ""
	for identification in _all(root, "AccountingSupplierParty", "Party", "PartyIdentification", "ID"):
		if _attribute(identification, "schemeID").upper() == "SEPA":
			creditor = (identification.text or "").strip()
	text = _s(root, "PaymentTerms", "Note")
	days, percent = _discount(text)
	payment = {
		"means": means,
		"status": _status(means, totals["amount_due"], totals["prepaid"]),
		"accounts": accounts,
		"mandate_reference": mandate,
		"creditor_identifier": creditor,
		"debited_iban": debited,
		"payment_reference": reference,
		"terms_text": text,
		"due_date": _iso(_s(root, "DueDate") or _s(root, "PaymentMeans", "PaymentDueDate")),
		"discount_percent": percent,
		"discount_days": days,
	}
	return payment, codes, means


def _ubl(root: ET.Element) -> dict:
	credit = _local(root) == "CreditNote"
	code = _s(root, "CreditNoteTypeCode" if credit else "InvoiceTypeCode")
	preceding = _one(root, "BillingReference", "InvoiceDocumentReference")
	delivery = _one(root, "Delivery")
	money = _one(root, "LegalMonetaryTotal")
	totals = {
		"sum_of_line_net": _num(_s(money, "LineExtensionAmount")),
		"allowances": _num(_s(money, "AllowanceTotalAmount")),
		"charges": _num(_s(money, "ChargeTotalAmount")),
		"total_net": _num(_s(money, "TaxExclusiveAmount")),
		"total_vat": _num(_s(root, "TaxTotal", "TaxAmount")),
		"total_gross": _num(_s(money, "TaxInclusiveAmount")),
		"prepaid": _num(_s(money, "PrepaidAmount")),
		"rounding": _num(_s(money, "PayableRoundingAmount")),
		"amount_due": _num(_s(money, "PayableAmount")),
	}
	payment, means_codes, means = _ubl_payment(root, totals)
	data = {
		"document": {
			"number": _s(root, "ID"),
			"issue_date": _iso(_s(root, "IssueDate")),
			"type": DOCUMENT_TYPES.get(code, "other" if code else ("credit_note" if credit else "")),
			"currency": _s(root, "DocumentCurrencyCode"),
			"buyer_reference": _s(root, "BuyerReference"),
			"order_reference": _s(root, "OrderReference", "ID"),
			"contract_reference": _s(root, "ContractDocumentReference", "ID"),
			"preceding_invoice_number": _s(preceding, "ID"),
			"preceding_invoice_date": _iso(_s(preceding, "IssueDate")),
			"delivery_date": _iso(_s(delivery, "ActualDeliveryDate")),
			"period_start": _iso(_s(root, "InvoicePeriod", "StartDate")),
			"period_end": _iso(_s(root, "InvoicePeriod", "EndDate")),
			"notes": [{"text": _s(note)} for note in _all(root, "Note") if _s(note)],
		},
		"seller": _ubl_party(_one(root, "AccountingSupplierParty", "Party")),
		"buyer": _ubl_party(_one(root, "AccountingCustomerParty", "Party")),
		"payee": _ubl_party(_one(root, "PayeeParty")),
		"delivery": _ubl_delivery(delivery),
		"payment": payment,
		"totals": totals,
		"vat_breakdown": [
			{
				"category": VAT_CATEGORIES.get(_s(subtotal, "TaxCategory", "ID"), ""),
				"rate": _num(_s(subtotal, "TaxCategory", "Percent")),
				"taxable_amount": _num(_s(subtotal, "TaxableAmount")),
				"tax_amount": _num(_s(subtotal, "TaxAmount")),
				"exemption_reason": _s(subtotal, "TaxCategory", "TaxExemptionReason"),
			}
			for subtotal in _all(root, "TaxTotal", "TaxSubtotal")
		],
		"lines": [
			_ubl_line(line, credit) for line in _all(root, "CreditNoteLine" if credit else "InvoiceLine")
		],
	}
	structure = complete(data)
	structure["_meta"] = _meta(UBL, code, means_codes, means)
	return structure
