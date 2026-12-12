from __future__ import annotations
from typing import Dict, TYPE_CHECKING

from domain.exceptions import AuthError, SiiServiceError

if TYPE_CHECKING:
    import requests
    from application.ports.auth_port import AuthenticationPort
    from domain.models import Credentials


class SiiService:
    """Application service to orchestrate operations with the SII."""

    BASE_IMT_URL = "https://loa.sii.cl/cgi_IMT"
    ORIGIN_LOA = "https://loa.sii.cl"

    def __init__(self, auth_adapter: AuthenticationPort, session: requests.Session, creds: Credentials):
        self._auth_adapter = auth_adapter
        self._session = session
        self._creds = creds

    def login(self) -> None:
        """Performs login using the authentication adapter."""
        self._auth_adapter.login(self._session)

    def _require_session(self) -> None:
        if not self._session:
            raise AuthError("Login is required to perform this operation.")

    def _loa_headers(self, referer: str) -> Dict[str, str]:
        return {
            "Referer": referer,
            "Origin": self.ORIGIN_LOA,
        }

    def get_home_html(self) -> str:
        """Gets the HTML of the Mi SII home page. Requires prior login."""
        self._require_session()

        try:
            resp = self._session.get("https://misiir.sii.cl/cgi_misii/siihome.cgi", timeout=15)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise AuthError(f"Error getting home HTML: {e}") from e

    def get_annual_report_html(self, year: int) -> str:
        """Gets the annual report of issued fee invoices."""
        self._require_session()

        url = f"{self.BASE_IMT_URL}/TMBCOC_InformeAnualBhe.cgi"
        params = {
            "rut_arrastre": self._creds.rut_num,
            "dv_arrastre": self._creds.dv,
            "cbanoinformeanual": year,
        }

        try:
            resp = self._session.get(url, params=params, timeout=15)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise AuthError(f"Error getting the annual report: {e}") from e

    def get_monthly_report_html(self, year: int, month: int) -> str:
        """Gets the monthly report of issued fee invoices."""
        self._require_session()

        url = f"{self.BASE_IMT_URL}/TMBCOC_InformeMensualBhe.cgi"
        params = {
            "cbanoinformemensual": year,
            "cbmesinformemensual": f"{month:02d}",
            "dv_arrastre": self._creds.dv,
            "pagina_solicitada": 0,
            "rut_arrastre": self._creds.rut_num,
        }

        try:
            resp = self._session.get(url, params=params, timeout=15)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise AuthError(f"Error getting the monthly report: {e}") from e

    def download_invoice_pdf(self, barcode: str) -> bytes:
        """Downloads the PDF of a specific invoice."""
        self._require_session()

        url = f"{self.BASE_IMT_URL}/TMBCOT_ConsultaBoletaPdf.cgi"
        params = {
            "txt_codigobarras": barcode,
            "veroriginal": "si",
            "origen": "PROPIOS",
            "enviar": "si",
        }

        try:
            resp = self._session.get(url, params=params, timeout=20)
            resp.raise_for_status()
            if 'application/pdf' not in resp.headers.get('Content-Type', ''):
                raise AuthError("The response is not a PDF. The session may have expired.")
            return resp.content
        except Exception as e:
            raise AuthError(f"Error downloading the invoice PDF: {e}") from e

    # --- Emisión de Boletas de Honorarios Electrónicas ---

    def get_issuance_init_html(self, modo: int = 1) -> str:
        """Paso E0: valida timbraje y obtiene parámetros iniciales de emisión."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBECN_ValidaTimbrajeContrib.cgi"
        try:
            resp = self._session.get(url, params={"modo": modo}, timeout=20)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error initializing invoice issuance: {e}") from e

    def get_issuance_form_html(self, withholding_type: str, modo: int = 1) -> str:
        """Paso E1: obtiene el formulario de ingreso de datos de la boleta."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBECN_PresentaDatosBoleta.cgi"
        referer = f"{self.BASE_IMT_URL}/TMBECN_ValidaTimbrajeContrib.cgi?modo={modo}"
        data = {
            "rut_arrastre": self._creds.rut_num,
            "dv_arrastre": self._creds.dv,
            "sin_destinatario": "NO",
            "OptTipoRetencion": withholding_type,
        }
        try:
            resp = self._session.post(
                url, data=data, headers=self._loa_headers(referer), timeout=20
            )
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error loading invoice issuance form: {e}") from e

    def post_issuance_preview_html(self, form_data: Dict[str, str]) -> str:
        """Paso E2: envía datos del borrador y obtiene la previsualización (no emite)."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBECN_ConfirmaTimbrajeContrib.cgi"
        referer = f"{self.BASE_IMT_URL}/TMBECN_PresentaDatosBoleta.cgi"
        try:
            resp = self._session.post(
                url, data=form_data, headers=self._loa_headers(referer), timeout=20
            )
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error requesting invoice preview: {e}") from e

    def post_issuance_confirm_html(self, confirm_payload: Dict[str, str]) -> str:
        """Paso E3: confirma y emite definitivamente la boleta en el SII."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBECN_BoletaHonorariosElectronica.cgi"
        referer = f"{self.BASE_IMT_URL}/TMBECN_ConfirmaTimbrajeContrib.cgi"
        try:
            resp = self._session.post(
                url, data=confirm_payload, headers=self._loa_headers(referer), timeout=20
            )
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error confirming invoice issuance: {e}") from e

    # --- Anulación de Boletas de Honorarios Electrónicas ---

    def get_void_init_html(self) -> str:
        """Paso A0: carga la página inicial de anulación."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBANU_PrevalidaAnulacion.cgi"
        try:
            resp = self._session.get(url, timeout=20)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error initializing invoice void: {e}") from e

    def post_void_preview_html(self, invoice_number: int, reason_code: str) -> str:
        """Paso A1: obtiene la previsualización de la boleta a anular (no anula)."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBANU_ConfirmarAnulacion.cgi"
        referer = f"{self.BASE_IMT_URL}/TMBANU_PrevalidaAnulacion.cgi"
        data = {
            "rut_arrastre": self._creds.rut_num,
            "dv_arrastre": self._creds.dv,
            "origen": "SEXTO",
            "Txt_BoletaAnular": str(invoice_number),
            "OptCausaAnulacion": reason_code,
        }
        try:
            resp = self._session.post(
                url, data=data, headers=self._loa_headers(referer), timeout=20
            )
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error requesting void preview: {e}") from e

    def post_void_confirm_html(self, confirm_payload: Dict[str, str]) -> str:
        """Paso A2: confirma y anula definitivamente la boleta en el SII."""
        self._require_session()
        url = f"{self.BASE_IMT_URL}/TMBANU_RecepcionAnulacion.cgi"
        referer = f"{self.BASE_IMT_URL}/TMBANU_ConfirmarAnulacion.cgi"
        try:
            resp = self._session.post(
                url, data=confirm_payload, headers=self._loa_headers(referer), timeout=20
            )
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            raise SiiServiceError(f"Error confirming invoice void: {e}") from e
