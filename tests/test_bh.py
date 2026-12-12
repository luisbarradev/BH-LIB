import pytest
from unittest.mock import MagicMock, patch
from src.bh import BH
from domain.exceptions import ValidationError
from domain.models import (
    AnnualReport,
    MonthlyReport,
    InvoiceDetail,
    PDF,
    AnnualTotals,
    WithholdingType,
    VoidReason,
    ServiceLine,
    Recipient,
    IssuerAddress,
    IssuanceContext,
    InvoiceDraft,
    IssuancePreview,
    IssuedInvoice,
    VoidPreview,
    VoidReceipt,
)


@pytest.fixture
def mock_sii_service():
    """Pytest fixture for a mocked SiiService."""
    return MagicMock()


@pytest.fixture
def mock_parsing_service():
    """Pytest fixture for a mocked ParsingService."""
    return MagicMock()


@patch('src.bh.build_session_with_retries')
@patch('src.bh.SiiPasswordAuthAdapter')
@patch('src.bh.JsParsingService')
@patch('src.bh.ParsingService')
@patch('src.bh.SiiService')
def test_bh_facade(
    MockSiiService, MockParsingService, MockJsParsingService,
    MockSiiPasswordAuthAdapter, mock_build_session
):
    """Tests the BH facade."""
    mock_sii_service_instance = MockSiiService.return_value
    mock_parsing_service_instance = MockParsingService.return_value

    bh = BH(rut="12345678-9", password="password")
    bh._sii_service = mock_sii_service_instance
    bh._parsing_service = mock_parsing_service_instance

    # Test get_issued_invoices (annual)
    mock_sii_service_instance.get_annual_report_html.return_value = "<html></html>"
    mock_parsing_service_instance.parse_annual_report_from_html.return_value = AnnualReport(
        taxpayer_name="Test User", rut="12345678-9", year=2025,
        is_professional_partnership=False, totals=AnnualTotals(), months=[]
    )

    annual_report = bh.get_issued_invoices(year=2025)

    assert isinstance(annual_report, AnnualReport)
    mock_sii_service_instance.get_annual_report_html.assert_called_once_with(2025)
    mock_parsing_service_instance.parse_annual_report_from_html.assert_called_once_with("<html></html>")

    # Test get_issued_invoices (monthly)
    mock_sii_service_instance.get_monthly_report_html.return_value = "<html></html>"
    mock_parsing_service_instance.parse_monthly_report_from_html.return_value = MonthlyReport(
        taxpayer_name="Test User", rut="12345678-9", year=2025, month=1,
        total_invoices=1, total_fees=1000, total_issuer_withholding=100,
        total_recipient_withholding=0, total_net_amount=900, invoices=[]
    )

    monthly_report = bh.get_issued_invoices(year=2025, month=1)

    assert isinstance(monthly_report, MonthlyReport)
    mock_sii_service_instance.get_monthly_report_html.assert_called_once_with(2025, 1)
    mock_parsing_service_instance.parse_monthly_report_from_html.assert_called_once_with("<html></html>")

    # Test get_pdf on InvoiceDetail
    invoice = InvoiceDetail(
        number=1, issuer="Test User", issue_date="01/01/2025", recipient_rut="98765432-1",
        recipient_name="Test Recipient", total_fee=1000, issuer_withholding=100,
        recipient_withholding=0, net_amount=900, status="Vigente", barcode="barcode",
        _sii_service=mock_sii_service_instance
    )
    mock_sii_service_instance.download_invoice_pdf.return_value = b"pdf_content"

    pdf = invoice.get_pdf()

    assert isinstance(pdf, PDF)
    assert pdf.get_bytes() == b"pdf_content"
    mock_sii_service_instance.download_invoice_pdf.assert_called_once_with("barcode")


@patch('src.bh.build_session_with_retries')
@patch('src.bh.SiiPasswordAuthAdapter')
@patch('src.bh.JsParsingService')
@patch('src.bh.ParsingService')
@patch('src.bh.SiiService')
def test_bh_issue_and_void_flow(
    MockSiiService, MockParsingService, MockJsParsingService,
    MockSiiPasswordAuthAdapter, mock_build_session
):
    """Tests preview_invoice -> issue_invoice and preview_void_invoice -> void_invoice."""
    sii = MockSiiService.return_value
    parser = MockParsingService.return_value

    bh = BH(rut="12345678-9", password="password")
    bh._sii_service = sii
    bh._parsing_service = parser

    parser.parse_issuance_context_from_html.return_value = IssuanceContext(
        taxpayer_name="Test User",
        rut="12345678-9",
        activity_gloss="CONSULTORIA",
        is_professional_partnership=False,
        withholding_type=WithholdingType.ISSUER,
        current_day="12",
        current_month="12",
        current_year="2026",
        addresses=[IssuerAddress(address_id="001", description="Dir 1", commune_code="13101")],
    )
    expected_preview = IssuancePreview(
        taxpayer_name="Test User",
        rut="12345678-9",
        recipient_rut="76539813-4",
        recipient_name="EMPRESA SPA",
        recipient_address="SANTIAGO",
        recipient_commune="SANTIAGO",
        issue_date="12/12/2026",
        withholding_type=WithholdingType.ISSUER,
        withholding_rate="15.25",
        gross_amount=1000,
        withholding_amount=153,
        net_amount=847,
        services=[ServiceLine(description="Servicios", amount=1000)],
        _confirm_payload={"origen": "SEPTIMO"},
    )
    parser.parse_issuance_preview_from_html.return_value = expected_preview
    parser.parse_issued_invoice_from_html.return_value = IssuedInvoice(
        number=20,
        barcode="1234567800020ABC",
        issue_date="12/12/2026",
        recipient_rut="76539813-4",
        recipient_name="EMPRESA SPA",
        gross_amount=1000,
        withholding_amount=153,
        net_amount=847,
        _sii_service=sii,
    )

    draft = InvoiceDraft(
        recipient=Recipient(
            rut="76.539.813-4",
            name="EMPRESA SPA",
            address="SANTIAGO",
            region_code="13",
            commune_code="13101",
            commune_name="SANTIAGO",
        ),
        services=[ServiceLine(description="Servicios", amount=1000)],
        withholding_type=WithholdingType.ISSUER,
    )

    preview = bh.preview_invoice(draft)
    assert preview is expected_preview
    sii.post_issuance_preview_html.assert_called_once()

    issued = bh.issue_invoice(preview)
    assert issued.number == 20
    sii.post_issuance_confirm_html.assert_called_once_with({"origen": "SEPTIMO"})

    # Self-emission validation
    bad_draft = InvoiceDraft(
        recipient=Recipient(
            rut="12345678-9", name="Yo", address="X", region_code="13", commune_code="13101"
        ),
        services=[ServiceLine(description="Test", amount=1000)],
    )
    with pytest.raises(ValidationError, match="propio RUT"):
        bh.preview_invoice(bad_draft)

    # Void flow
    expected_void_preview = VoidPreview(
        number=20,
        barcode="1234567800020ABC",
        recipient_rut="76539813-4",
        recipient_name="EMPRESA SPA",
        issue_date="12/12/2026",
        gross_amount=1000,
        withholding_amount=153,
        net_amount=847,
        reason=VoidReason.SERVICE_NOT_PROVIDED,
        _confirm_payload={"Txt_BoletaAnular": "20", "Txt_CodigoCausa": "2"},
    )
    parser.parse_void_preview_from_html.return_value = expected_void_preview
    parser.parse_void_receipt_from_html.return_value = VoidReceipt(
        number=20, transaction_number="50821656901", message="Anulada"
    )

    vp = bh.preview_void_invoice(20, VoidReason.SERVICE_NOT_PROVIDED)
    assert vp is expected_void_preview
    sii.post_void_preview_html.assert_called_once_with(20, "2")

    receipt = bh.void_invoice(vp)
    assert receipt.transaction_number == "50821656901"
    sii.post_void_confirm_html.assert_called_once_with(
        {"Txt_BoletaAnular": "20", "Txt_CodigoCausa": "2"}
    )
