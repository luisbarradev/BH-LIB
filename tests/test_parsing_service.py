import pytest
from src.application.services.js_parsing_service import JsParsingService
from src.application.services.parsing_service import ParsingService
from domain.exceptions import SiiServiceError
from domain.models import VoidReason, WithholdingType


@pytest.fixture
def parsing_service():
    """Pytest fixture to provide a ParsingService instance."""
    js_parser = JsParsingService()
    return ParsingService(js_parser)


def test_parse_annual_report(parsing_service: ParsingService):
    """Tests parsing of the annual report from a local HTML file."""
    with open("tests/fixtures/anual.html", "r", encoding="iso-8859-1") as f:
        html = f.read()

    report = parsing_service.parse_annual_report_from_html(html)

    assert report.taxpayer_name == "LUIS FRANCISCO BARRA SANDOVAL"
    assert report.year == 2025
    assert not report.is_professional_partnership
    assert report.totals.issued_count == 8
    assert report.months[0].issued_count == 1


def test_parse_monthly_report(parsing_service: ParsingService):
    """Tests parsing of the monthly report from a local HTML file."""
    with open("tests/fixtures/mensual.html", "r", encoding="iso-8859-1") as f:
        html = f.read()

    report = parsing_service.parse_monthly_report_from_html(html)

    assert report.taxpayer_name == "LUIS FRANCISCO BARRA SANDOVAL"
    assert report.year == 2025
    assert report.month == 1
    assert report.total_invoices == 1
    assert len(report.invoices) == 1

    invoice = report.invoices[0]
    assert invoice.number == 3
    assert invoice.recipient_name == "EMPRESA SPA"
    assert invoice.total_fee == 123244
    assert invoice.barcode == "12345678AAAAAAAAABB"


def test_parse_issuance_context(parsing_service: ParsingService):
    """Tests parsing of E0 + E1 HTML pages."""
    with open("tests/fixtures/emision_init.html", "r", encoding="utf-8") as f:
        init_html = f.read()
    with open("tests/fixtures/emision_form.html", "r", encoding="utf-8") as f:
        form_html = f.read()

    ctx = parsing_service.parse_issuance_context_from_html(init_html, form_html)

    assert ctx.taxpayer_name == "USUARIO PRUEBA"
    assert ctx.rut == "12345678-4"
    assert ctx.activity_gloss == "CONSULTORIA TI"
    assert ctx.withholding_type == WithholdingType.ISSUER
    assert ctx.current_day == "12"
    assert ctx.current_month == "12"
    assert ctx.current_year == "2026"
    assert ctx.last_invoice_number == 19
    assert len(ctx.addresses) == 1
    assert ctx.addresses[0].address_id == "000111222"


def test_parse_issuance_preview_and_confirm(parsing_service: ParsingService):
    """Tests parsing of E2 preview and E3 confirmation pages."""
    with open("tests/fixtures/emision_preview.html", "r", encoding="utf-8") as f:
        preview_html = f.read()

    preview = parsing_service.parse_issuance_preview_from_html(preview_html)

    assert preview.gross_amount == 1000
    assert preview.withholding_amount == 153
    assert preview.net_amount == 847
    assert preview.withholding_rate == "15.25"
    assert preview.withholding_type == WithholdingType.ISSUER
    assert preview.recipient_rut == "76539813-4"
    assert preview.recipient_name == "EMPRESA SPA"
    assert len(preview.services) == 1
    assert preview.services[0].description == "SERVICIOS DE PRUEBA"
    assert preview._confirm_payload["origen"] == "SEPTIMO"
    assert preview._confirm_payload["CantidadFilas"] == "1"
    assert preview._confirm_payload["desc_prestacion_1"] == "SERVICIOS DE PRUEBA"
    assert preview._confirm_payload["valor_prestacion_1"] == "1000"

    with open("tests/fixtures/emision_confirm.html", "r", encoding="utf-8") as f:
        confirm_html = f.read()

    issued = parsing_service.parse_issued_invoice_from_html(confirm_html, preview)
    assert issued.number == 20
    assert issued.barcode == "1234567800020ABCDEF1"
    assert issued.gross_amount == 1000
    assert issued.net_amount == 847


def test_parse_void_preview_and_confirm(parsing_service: ParsingService):
    """Tests parsing of A1 preview, A1 error, and A2 confirmation pages."""
    with open("tests/fixtures/anulacion_preview.html", "r", encoding="utf-8") as f:
        preview_html = f.read()

    preview = parsing_service.parse_void_preview_from_html(
        preview_html, VoidReason.SERVICE_NOT_PROVIDED
    )

    assert preview.number == 18
    assert preview.barcode == "1234567800018C5CA1B4"
    assert preview.recipient_rut == "76539813-4"
    assert preview.gross_amount == 283186
    assert preview.net_amount == 240000
    assert preview._confirm_payload == {
        "rut_arrastre": "12345678",
        "dv_arrastre": "4",
        "Txt_CodigoCausa": "2",
        "Txt_BoletaAnular": "18",
    }

    with open("tests/fixtures/anulacion_ya_anulada.html", "r", encoding="utf-8") as f:
        err_html = f.read()

    with pytest.raises(SiiServiceError, match="ya fue anulada"):
        parsing_service.parse_void_preview_from_html(
            err_html, VoidReason.SERVICE_NOT_PROVIDED
        )

    with open("tests/fixtures/anulacion_confirm.html", "r", encoding="utf-8") as f:
        confirm_html = f.read()

    receipt = parsing_service.parse_void_receipt_from_html(confirm_html, 18)
    assert receipt.number == 18
    assert receipt.transaction_number == "50821656901"
    assert "anulado exitosamente" in receipt.message
