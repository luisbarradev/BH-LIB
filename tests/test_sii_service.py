import pytest
from unittest.mock import MagicMock
from src.application.services.sii_service import SiiService
from src.domain.models import Credentials


@pytest.fixture
def mock_session():
    """Pytest fixture for a mocked requests.Session."""
    return MagicMock()


@pytest.fixture
def sii_service(mock_session):
    """Pytest fixture for a SiiService instance with a mocked session."""
    credentials = Credentials(rut_num="12345678", dv="9", password="password")
    auth_adapter = MagicMock()
    return SiiService(auth_adapter, mock_session, credentials)


def test_get_annual_report_html(sii_service: SiiService, mock_session):
    """Tests the get_annual_report_html method."""
    mock_session.get.return_value.ok = True
    mock_session.get.return_value.text = "<html></html>"

    html = sii_service.get_annual_report_html(2025)

    assert html == "<html></html>"
    mock_session.get.assert_called_once()


def test_get_monthly_report_html(sii_service: SiiService, mock_session):
    """Tests the get_monthly_report_html method."""
    mock_session.get.return_value.ok = True
    mock_session.get.return_value.text = "<html></html>"

    html = sii_service.get_monthly_report_html(2025, 1)

    assert html == "<html></html>"
    mock_session.get.assert_called_once()


def test_download_invoice_pdf(sii_service: SiiService, mock_session):
    """Tests the download_invoice_pdf method."""
    mock_session.get.return_value.ok = True
    mock_session.get.return_value.headers = {'Content-Type': 'application/pdf'}
    mock_session.get.return_value.content = b"pdf_content"

    pdf_content = sii_service.download_invoice_pdf("barcode")

    assert pdf_content == b"pdf_content"
    mock_session.get.assert_called_once()


def test_issuance_endpoints_send_referer_and_origin(sii_service: SiiService, mock_session):
    """Tests that issuance POST endpoints send the required Referer and Origin headers."""
    mock_session.get.return_value.text = "<html>init</html>"
    mock_session.post.return_value.text = "<html>ok</html>"

    assert sii_service.get_issuance_init_html() == "<html>init</html>"
    assert sii_service.get_issuance_form_html("RETCONTRIBUYENTE") == "<html>ok</html>"
    assert sii_service.post_issuance_preview_html({"a": "1"}) == "<html>ok</html>"
    assert sii_service.post_issuance_confirm_html({"b": "2"}) == "<html>ok</html>"

    assert mock_session.post.call_count == 3
    for call in mock_session.post.call_args_list:
        headers = call.kwargs["headers"]
        assert headers["Origin"] == "https://loa.sii.cl"
        assert headers["Referer"].startswith("https://loa.sii.cl/cgi_IMT/")


def test_void_endpoints_send_referer_and_origin(sii_service: SiiService, mock_session):
    """Tests that void POST endpoints send the required Referer and Origin headers."""
    mock_session.get.return_value.text = "<html>init</html>"
    mock_session.post.return_value.text = "<html>ok</html>"

    assert sii_service.get_void_init_html() == "<html>init</html>"
    assert sii_service.post_void_preview_html(18, "2") == "<html>ok</html>"
    assert sii_service.post_void_confirm_html({"Txt_BoletaAnular": "18"}) == "<html>ok</html>"

    assert mock_session.post.call_count == 2
    for call in mock_session.post.call_args_list:
        headers = call.kwargs["headers"]
        assert headers["Origin"] == "https://loa.sii.cl"
        assert headers["Referer"].startswith("https://loa.sii.cl/cgi_IMT/")
