from typing import Dict, Optional, Union
import re
import requests
from adapters.sii_api.client import SiiPasswordAuthAdapter
from adapters.sii_api.utils import build_session_with_retries
from application.services.js_parsing_service import JsParsingService
from application.services.parsing_service import ParsingService
from application.services.sii_service import SiiService
from domain.exceptions import ValidationError
from domain.models import (
    Credentials,
    AnnualReport,
    MonthlyReport,
    WithholdingType,
    VoidReason,
    IssuanceContext,
    InvoiceDraft,
    IssuancePreview,
    IssuedInvoice,
    VoidPreview,
    VoidReceipt,
)


class BH:
    """Facade to interact with the SII Fee Invoices services."""

    def __init__(self, rut: str, password: str, session: Optional[requests.Session] = None):
        """
        Initializes the Facade, performs login, and configures the services.

        Args:
            rut: Taxpayer RUT (e.g., "12345678-9").
            password: Tax password.
            session: (Optional) Requests session to reuse.
        """
        rut_num, dv = self._normalize_rut(rut)
        self._credentials = Credentials(rut_num=rut_num, dv=dv, password=password)
        self._session = session or build_session_with_retries()

        # Service composition
        auth_adapter = SiiPasswordAuthAdapter(creds=self._credentials)
        js_parser = JsParsingService()
        self._parsing_service = ParsingService(js_parser=js_parser)
        self._sii_service = SiiService(
            auth_adapter=auth_adapter,
            session=self._session,
            creds=self._credentials
        )

        # Inject the service into the parser so models can use it
        self._parsing_service.set_sii_service(self._sii_service)

        # Perform login on initialization
        self._sii_service.login()

    def _normalize_rut(self, rut: str) -> tuple[str, str]:
        """Normalizes and validates a RUT string to (number, dv)."""
        if '-' not in rut:
            raise ValueError("RUT must be in the format 12345678-9")
        num, dv = rut.rsplit('-', 1)
        num = num.replace('.', '').strip()
        dv = dv.strip().upper()
        if not num.isdigit() or not dv:
            raise ValueError("Invalid RUT.")
        return num, dv

    def get_issued_invoices(self, year: int, month: Optional[int] = None) -> Union[AnnualReport, MonthlyReport]:
        """
        Gets the report of issued invoices, either annual or monthly.

        Args:
            year: Year to consult.
            month: (Optional) Month to consult. If omitted, returns the annual report.

        Returns:
            AnnualReport if month is None, otherwise MonthlyReport.
        """
        if month:
            html = self._sii_service.get_monthly_report_html(year, month)
            return self._parsing_service.parse_monthly_report_from_html(html)
        else:
            html = self._sii_service.get_annual_report_html(year)
            return self._parsing_service.parse_annual_report_from_html(html)

    # --- Emisión ---

    def get_issuance_context(
        self, withholding_type: WithholdingType = WithholdingType.RECIPIENT
    ) -> IssuanceContext:
        """Obtiene el contexto de emisión (domicilios registrados, glosa, fecha SII)."""
        init_html = self._sii_service.get_issuance_init_html(modo=1)
        form_html = self._sii_service.get_issuance_form_html(withholding_type.value, modo=1)
        return self._parsing_service.parse_issuance_context_from_html(init_html, form_html)

    def _validate_draft(self, draft: InvoiceDraft) -> tuple[str, str]:
        try:
            rec_num, rec_dv = self._normalize_rut(draft.recipient.rut)
        except ValueError as e:
            raise ValidationError(f"RUT de receptor inválido: {e}") from e

        if rec_num == self._credentials.rut_num:
            raise ValidationError("No puede emitir una boleta hacia su propio RUT.")
        if not draft.recipient.name.strip():
            raise ValidationError("El nombre del receptor es obligatorio.")
        if not draft.services:
            raise ValidationError("Debe incluir al menos una prestación.")
        for i, line in enumerate(draft.services, start=1):
            if not line.description.strip():
                raise ValidationError(f"La descripción de la prestación {i} es obligatoria.")
            if len(line.description) > 100:
                raise ValidationError(f"La descripción de la prestación {i} supera los 100 caracteres.")
            if line.amount <= 0 or line.amount > 99_999_999:
                raise ValidationError(f"El monto de la prestación {i} debe estar entre 1 y 99.999.999.")
        if draft.issue_date and not re.match(r"^\d{2}/\d{2}/\d{4}$", draft.issue_date):
            raise ValidationError("issue_date debe tener formato DD/MM/YYYY.")
        return rec_num, rec_dv

    def preview_invoice(self, draft: InvoiceDraft) -> IssuancePreview:
        """
        Previsualiza una boleta de honorarios en el SII sin emitirla.

        Devuelve los montos calculados por el SII (bruto, retención, líquido)
        y un objeto listo para confirmar con `issue_invoice(preview)`.
        """
        rec_num, rec_dv = self._validate_draft(draft)
        context = self.get_issuance_context(withholding_type=draft.withholding_type)

        if draft.issuer_address_id:
            address = next(
                (a for a in context.addresses if a.address_id == draft.issuer_address_id),
                None,
            )
            if not address:
                raise ValidationError(f"Domicilio de emisor no encontrado: {draft.issuer_address_id}")
        elif context.addresses:
            address = context.addresses[0]
        else:
            raise ValidationError("El emisor no tiene domicilios registrados en el SII.")

        if draft.issue_date:
            day, month, year = draft.issue_date.split("/")
        else:
            day, month, year = context.current_day, context.current_month, context.current_year

        glosa_flag = "si" if draft.show_activity_gloss else "no"
        num_rows = max(4, len(draft.services))

        form_data: Dict[str, str] = {
            "dia_actual": context.current_day,
            "mes_actual": context.current_month,
            "anio_actual": context.current_year,
            "rut_arrastre": self._credentials.rut_num,
            "dv_arrastre": self._credentials.dv,
            "sin_destinatario": "NO",
            "OptTipoRetencion": draft.withholding_type.value,
            "hdn_muestra_glosa": glosa_flag,
            "hdn_glosa_actividad": context.activity_gloss,
            "rdb_glosa": glosa_flag,
            "cbo_domicilio": address.address_id,
            "txt_comuna": "",
            "txt_telefono": address.phone,
            "txt_fax": address.fax,
            "cbo_dia_boleta": day,
            "cbo_mes_boleta": month,
            "cbo_anio_boleta": year,
            "txt_rut_destinatario": rec_num,
            "txt_dv_destinatario": rec_dv,
            "txt_nombres_destinatario": draft.recipient.name.strip(),
            "txt_domicilio_destinatario": draft.recipient.address.strip(),
            "cod_region": draft.recipient.region_code,
            "cbo_comuna": draft.recipient.commune_code,
            "txt_comuna_destinatario": (draft.recipient.commune_name or draft.recipient.address).strip(),
            "cantidad_filas_ingreso": str(num_rows),
        }

        for i in range(1, num_rows + 1):
            if i <= len(draft.services):
                form_data[f"desc_prestacion_{i}"] = draft.services[i - 1].description.strip()
                form_data[f"valor_prestacion_{i}"] = str(draft.services[i - 1].amount)
            else:
                form_data[f"desc_prestacion_{i}"] = ""
                form_data[f"valor_prestacion_{i}"] = ""

        preview_html = self._sii_service.post_issuance_preview_html(form_data)
        return self._parsing_service.parse_issuance_preview_from_html(preview_html)

    def issue_invoice(self, preview: IssuancePreview) -> IssuedInvoice:
        """
        Emite definitivamente la boleta previamente previsualizada.

        IMPORTANTE: esta acción es irreversible en el SII (solo puede anularse después).
        """
        if not preview._confirm_payload:
            raise ValidationError("El preview no contiene datos de confirmación válidos.")
        result_html = self._sii_service.post_issuance_confirm_html(preview._confirm_payload)
        return self._parsing_service.parse_issued_invoice_from_html(result_html, preview)

    # --- Anulación ---

    def preview_void_invoice(self, invoice_number: int, reason: VoidReason) -> VoidPreview:
        """
        Previsualiza la anulación de una boleta en el SII sin anularla.

        Devuelve un `VoidPreview` listo para confirmar con `void_invoice(preview)`.
        """
        if invoice_number <= 0:
            raise ValidationError("El número de boleta debe ser mayor a 0.")
        self._sii_service.get_void_init_html()
        preview_html = self._sii_service.post_void_preview_html(invoice_number, reason.value)
        return self._parsing_service.parse_void_preview_from_html(preview_html, reason)

    def void_invoice(self, preview: VoidPreview) -> VoidReceipt:
        """
        Anula definitivamente la boleta previamente previsualizada.

        IMPORTANTE: esta acción es irreversible en el SII.
        """
        if not preview._confirm_payload:
            raise ValidationError("El preview de anulación no contiene datos de confirmación válidos.")
        result_html = self._sii_service.post_void_confirm_html(preview._confirm_payload)
        return self._parsing_service.parse_void_receipt_from_html(result_html, preview.number)
