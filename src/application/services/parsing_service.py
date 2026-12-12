from __future__ import annotations
import re
from typing import Dict, List, Optional, TYPE_CHECKING
from bs4 import BeautifulSoup
from domain.exceptions import SiiServiceError
from domain.models import (
    InvoiceDetail,
    MonthlyInvoiceSummary,
    AnnualReport,
    MonthlyReport,
    AnnualTotals,
    WithholdingType,
    VoidReason,
    ServiceLine,
    IssuerAddress,
    IssuanceContext,
    IssuancePreview,
    IssuedInvoice,
    VoidPreview,
    VoidReceipt,
)
from application.services.js_parsing_service import JsParsingService

if TYPE_CHECKING:
    from application.services.sii_service import SiiService


class ParsingService:
    """Service to parse and transform invoice data."""

    def __init__(self, js_parser: JsParsingService):
        self._js_parser = js_parser
        self._sii_service: SiiService | None = None

    def set_sii_service(self, sii_service: SiiService) -> None:
        """Injects the SiiService so models can use it."""
        self._sii_service = sii_service

    def _safe_int(self, value: any, default: int = 0) -> int:
        """Safely converts a value to an integer."""
        if value is None or value == '':
            return default
        try:
            return int(str(value).replace('.', '').strip())
        except (ValueError, TypeError):
            return default

    def _extract_sii_error_message(self, html: str) -> str:
        """Extracts a human-readable error message from a SII error HTML page."""
        soup = BeautifulSoup(html, 'html.parser')
        for tag in soup(['script', 'style']):
            tag.decompose()
        text = re.sub(r'\s+', ' ', soup.get_text(' ')).strip()
        for marker in ('Sr. Contribuyente:', 'Sr. Usuario:'):
            if marker in text:
                return text.split(marker, 1)[1].strip()[:300]
        return text[:300] or "Respuesta inesperada del SII."

    def _parse_xml_or_raise_sii_error(self, html: str) -> dict:
        try:
            return self._js_parser.parse_xml_values(html)
        except ValueError as e:
            msg = self._extract_sii_error_message(html)
            raise SiiServiceError(msg) from e

    def parse_annual_report_from_html(self, html: str) -> AnnualReport:
        """Parses the HTML to extract the complete annual report."""
        data = self._js_parser.parse_xml_values(html)

        totals = AnnualTotals(
            gross_fee=self._safe_int(data.get('tot1')),
            third_party_withholding=self._safe_int(data.get('tot2')),
            taxpayer_withholding=self._safe_int(data.get('tot3')),
            start_folio_annual=self._safe_int(data.get('tot4')) if data.get('tot4') else None,
            end_folio_annual=self._safe_int(data.get('tot5')) if data.get('tot5') else None,
            issued_count=self._safe_int(data.get('tot6')),
            voided_count=self._safe_int(data.get('tot7')),
            net_amount=self._safe_int(data.get('sumtot'))
        )

        months = []
        month_map = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
        for month_abbr in month_map:
            months.append(MonthlyInvoiceSummary(
                month=month_abbr.capitalize(),
                gross_fee=self._safe_int(data.get(f'{month_abbr}1')),
                third_party_withholding=self._safe_int(data.get(f'{month_abbr}2')),
                taxpayer_withholding=self._safe_int(data.get(f'{month_abbr}3')),
                start_folio=self._safe_int(data.get(f'{month_abbr}4')) if data.get(f'{month_abbr}4') else None,
                end_folio=self._safe_int(data.get(f'{month_abbr}5')) if data.get(f'{month_abbr}5') else None,
                issued_count=self._safe_int(data.get(f'{month_abbr}6')),
                voided_count=self._safe_int(data.get(f'{month_abbr}7')),
                net_amount=self._safe_int(data.get(f'sum{month_abbr}'))
            ))

        return AnnualReport(
            taxpayer_name=data.get('nombre_contribuyente', '').strip(),
            rut=f"{data.get('rut_arrastre', '')}-{data.get('dv_arrastre', '')}",
            year=self._safe_int(data.get('anio_consulta')),
            is_professional_partnership=data.get('es_sociedad_profesionales') == 'SI',
            totals=totals,
            months=months
        )

    def parse_monthly_report_from_html(self, html: str) -> MonthlyReport:
        """Parses the HTML to extract the detailed monthly report."""
        globals_data = self._js_parser.parse_informe_mensual_globals(html)
        invoices_data = self._js_parser.parse_arr_informe_mensual(html)

        invoices = []
        total_invoices = self._safe_int(globals_data.get('total_boletas'))
        for i in range(1, total_invoices + 1):
            invoices.append(InvoiceDetail(
                number=self._safe_int(invoices_data.get(f'nroboleta_{i}')),
                issuer=invoices_data.get(f'usuemisor_{i}', '').strip(),
                issue_date=invoices_data.get(f'fechaemision_{i}', ''),
                recipient_rut=f"{invoices_data.get(f'rutreceptor_{i}', '')}-{invoices_data.get(f'dvreceptor_{i}', '')}",
                recipient_name=invoices_data.get(f'nombrereceptor_{i}', '').strip(),
                total_fee=self._safe_int(invoices_data.get(f'totalhonorarios_{i}')),
                issuer_withholding=self._safe_int(invoices_data.get(f'retencion_emisor_{i}')),
                recipient_withholding=self._safe_int(invoices_data.get(f'retencion_receptor_{i}')),
                net_amount=self._safe_int(invoices_data.get(f'honorariosliquidos_{i}')),
                status=invoices_data.get(f'estado_{i}', ''),
                barcode=invoices_data.get(f'codigobarras_{i}', ''),
                void_date=invoices_data.get(f'fechaanulacion_{i}') if invoices_data.get(f'fechaanulacion_{i}', ' ').strip() else None,
                _sii_service=self._sii_service
            ))

        return MonthlyReport(
            taxpayer_name=globals_data.get('nombre_contribuyente', '').strip(),
            rut=f"{globals_data.get('rut_arrastre', '')}-{globals_data.get('dv_arrastre', '')}",
            year=self._safe_int(globals_data.get('anio_consulta')),
            month=self._safe_int(globals_data.get('mes_consulta')),
            total_invoices=total_invoices,
            total_fees=self._safe_int(globals_data.get('suma_honorarios')),
            total_issuer_withholding=self._safe_int(globals_data.get('suma_retencion_emisor')),
            total_recipient_withholding=self._safe_int(globals_data.get('suma_retencion_receptor')),
            total_net_amount=self._safe_int(globals_data.get('suma_liquido')),
            invoices=invoices
        )

    # --- Emisión ---

    def parse_issuance_context_from_html(self, init_html: str, form_html: str) -> IssuanceContext:
        """Parses E0 + E1 HTML pages to extract emitter addresses and issuance metadata."""
        init_data = self._parse_xml_or_raise_sii_error(init_html)
        form_data = self._parse_xml_or_raise_sii_error(form_html)
        dir_data = self._js_parser.parse_arr_direcciones(form_html)

        addresses: List[IssuerAddress] = []
        idx = 1
        while f'iddir{idx}' in dir_data:
            addresses.append(IssuerAddress(
                address_id=str(dir_data.get(f'iddir{idx}', '')).strip(),
                description=str(dir_data.get(f'descdir{idx}', '')).strip(),
                commune_code=str(dir_data.get(f'cod_comuna{idx}', '')).strip(),
                phone=str(dir_data.get(f'fono{idx}', '')).strip(),
                fax=str(dir_data.get(f'fax{idx}', '')).strip(),
            ))
            idx += 1

        raw_wt = str(form_data.get('tipo_retencion', WithholdingType.RECIPIENT.value))
        try:
            withholding_type = WithholdingType(raw_wt)
        except ValueError:
            withholding_type = WithholdingType.RECIPIENT

        last_num = self._safe_int(form_data.get('num_ult_boleta'))

        return IssuanceContext(
            taxpayer_name=str(form_data.get('razon_social', '')).strip(),
            rut=str(form_data.get('rut_contribuyente', '')).strip(),
            activity_gloss=str(form_data.get('glosa_actividad', '')).strip(),
            is_professional_partnership=init_data.get('es_sociedad_profesionales') == 'SI',
            withholding_type=withholding_type,
            current_day=str(form_data.get('dia_actual', '')).zfill(2),
            current_month=str(form_data.get('mes_actual', '')).zfill(2),
            current_year=str(form_data.get('anio_actual', '')),
            last_invoice_number=last_num if last_num > 0 else None,
            last_invoice_date=str(form_data.get('fecha_ult_boleta', '')).strip() or None,
            addresses=addresses,
        )

    def parse_issuance_preview_from_html(self, html: str) -> IssuancePreview:
        """Parses E2 (TMBECN_ConfirmaTimbrajeContrib.cgi) into an IssuancePreview."""
        data = self._parse_xml_or_raise_sii_error(html)
        detail = self._js_parser.parse_arr_detalle_boleta(html)

        services: List[ServiceLine] = []
        idx = 1
        while f'desc_prestacion_{idx}' in detail:
            services.append(ServiceLine(
                description=str(detail.get(f'desc_prestacion_{idx}', '')).strip(),
                amount=self._safe_int(detail.get(f'valor_prestacion_{idx}')),
            ))
            idx += 1

        count = len(services)
        raw_wt = str(data.get('tipo_retencion', WithholdingType.RECIPIENT.value))
        try:
            withholding_type = WithholdingType(raw_wt)
        except ValueError:
            withholding_type = WithholdingType.RECIPIENT

        recipient_name = str(data.get('nombres_apellidos_destinatario', '')).strip()
        if not recipient_name:
            recipient_name = str(data.get('nombres_destinatario', '')).strip()

        confirm_payload: Dict[str, str] = {
            "dia_actual": str(data.get('dia_actual', '')),
            "mes_actual": str(data.get('mes_actual', '')),
            "anio_actual": str(data.get('anio_actual', '')),
            "rut_arrastre": str(data.get('rut_arrastre', '')),
            "dv_arrastre": str(data.get('dv_arrastre', '')),
            "OptTipoRetencion": withholding_type.value,
            "cantidad_filas_ingreso": str(count),
            "CantidadFilas": str(count),
            "cbo_domicilio": str(data.get('id_domicilio', '')),
            "cbo_dia_boleta": str(data.get('dia', '')),
            "cbo_mes_boleta": str(data.get('mes', '')),
            "cbo_anio_boleta": str(data.get('ano', '')),
            "txt_rut_destinatario": str(data.get('rut_destinatario', '')),
            "txt_dv_destinatario": str(data.get('dv_destinatario', '')),
            "txt_nombres_destinatario": str(data.get('nombres_apellidos_destinatario', '')),
            "txt_domicilio_destinatario": str(data.get('domicilio_destinatario', '')),
            "txt_comuna_destinatario": str(data.get('comuna_destinatario', '')),
            "hdn_muestra_glosa": str(data.get('muestra_glosa', 'no')),
            "hdn_glosa_actividad": str(data.get('glosa_actividad', '')),
            "sin_destinatario": str(data.get('sin_destinatario', 'NO')),
            "txt_email_contribuyente": str(data.get('email_contribuyente', '')),
            "origen": "SEPTIMO",
        }
        for i, line in enumerate(services, start=1):
            confirm_payload[f"desc_prestacion_{i}"] = str(detail.get(f'desc_prestacion_{i}', line.description))
            confirm_payload[f"valor_prestacion_{i}"] = str(detail.get(f'valor_prestacion_{i}', line.amount))

        dia = str(data.get('dia', '')).zfill(2)
        mes = str(data.get('mes', '')).zfill(2)
        ano = str(data.get('ano', ''))

        return IssuancePreview(
            taxpayer_name=str(data.get('nombres_apellidos', '')).strip(),
            rut=f"{data.get('rut_arrastre', '')}-{data.get('dv_arrastre', '')}",
            recipient_rut=str(data.get('rut_completo_destinatario', '')).strip(),
            recipient_name=recipient_name,
            recipient_address=str(data.get('domicilio_destinatario', '')).strip(),
            recipient_commune=str(data.get('comuna_destinatario', '')).strip(),
            issue_date=f"{dia}/{mes}/{ano}",
            withholding_type=withholding_type,
            withholding_rate=str(data.get('PorcentajeRetencion', '')).strip(),
            gross_amount=self._safe_int(data.get('Monto_Boleta')),
            withholding_amount=self._safe_int(data.get('Monto_Retencion')),
            net_amount=self._safe_int(data.get('Monto_Liquido')),
            services=services,
            _confirm_payload=confirm_payload,
        )

    def parse_issued_invoice_from_html(self, html: str, preview: IssuancePreview) -> IssuedInvoice:
        """Parses E3 (TMBECN_BoletaHonorariosElectronica.cgi) confirmation HTML."""
        folio: Optional[int] = None
        barcode = ""
        issue_date = preview.issue_date

        try:
            data = self._js_parser.parse_xml_values(html)
            folio = self._safe_int(data.get('nro_boleta')) or self._safe_int(data.get('numero_boleta')) or None
            barcode = str(data.get('cod_barras') or data.get('codigobarras') or '').strip()
            if data.get('fecha_hora_atencion'):
                issue_date = str(data.get('fecha_hora_atencion')).strip()
        except ValueError:
            pass

        if not folio:
            m = re.search(r'bhe_\d+-(\d+)\.html', html)
            if not m:
                m = re.search(r'BOLETA DE HONORARIOS ELECTR[OÓ]NICA\s*N\s*[°º]\s*(\d+)', html, re.I)
            if m:
                folio = int(m.group(1))

        if not barcode:
            m = re.search(r'txt_codigobarras=([A-Za-z0-9]+)', html)
            if m:
                barcode = m.group(1)

        if not folio:
            raise SiiServiceError(self._extract_sii_error_message(html))

        return IssuedInvoice(
            number=folio,
            barcode=barcode,
            issue_date=issue_date,
            recipient_rut=preview.recipient_rut,
            recipient_name=preview.recipient_name,
            gross_amount=preview.gross_amount,
            withholding_amount=preview.withholding_amount,
            net_amount=preview.net_amount,
            _sii_service=self._sii_service,
        )

    # --- Anulación ---

    def parse_void_preview_from_html(self, html: str, reason: VoidReason) -> VoidPreview:
        """Parses A1 (TMBANU_ConfirmarAnulacion.cgi) into a VoidPreview."""
        data = self._parse_xml_or_raise_sii_error(html)

        number = self._safe_int(data.get('nro_boleta'))
        if not number:
            raise SiiServiceError(self._extract_sii_error_message(html))

        codigo_causa = str(data.get('codigo_causa') or reason.value).strip()
        rut_ctr = str(data.get('rut_ctr') or data.get('rut_contribuyente', '')).replace('.', '').strip()
        dv_ctr = str(data.get('dv_ctr') or data.get('dv_contribuyente', '')).strip()

        confirm_payload: Dict[str, str] = {
            "rut_arrastre": rut_ctr,
            "dv_arrastre": dv_ctr,
            "Txt_CodigoCausa": codigo_causa,
            "Txt_BoletaAnular": str(number),
        }

        rut_rec = str(data.get('rut_receptor2') or data.get('rut_receptor', '')).replace('.', '').strip()
        dv_rec = str(data.get('dv_receptor', '')).strip()
        issue_date = str(data.get('fecha_hora_atencion', '')).strip()
        if not issue_date and data.get('dia_atencion'):
            issue_date = f"{str(data.get('dia_atencion')).zfill(2)}/{str(data.get('mes_atencion')).zfill(2)}/{data.get('anio_atencion')}"

        return VoidPreview(
            number=number,
            barcode=str(data.get('cod_barras', '')).strip(),
            recipient_rut=f"{rut_rec}-{dv_rec}" if rut_rec else "",
            recipient_name=str(data.get('nombres_destinatario', '')).strip(),
            issue_date=issue_date,
            gross_amount=self._safe_int(data.get('Monto_Boleta')),
            withholding_amount=self._safe_int(data.get('Monto_Retencion')),
            net_amount=self._safe_int(data.get('Monto_Liquido')),
            reason=reason,
            _confirm_payload=confirm_payload,
        )

    def parse_void_receipt_from_html(self, html: str, invoice_number: int) -> VoidReceipt:
        """Parses A2 (TMBANU_RecepcionAnulacion.cgi) confirmation HTML."""
        soup = BeautifulSoup(html, 'html.parser')
        for tag in soup(['script', 'style']):
            tag.decompose()
        text = re.sub(r'\s+', ' ', soup.get_text(' ')).strip()

        tx_match = re.search(r'N[uú]mero de transacci[oó]n\s*:?\s*(\d+)', text, re.I)
        success_match = re.search(r'(Hoy\s+\d{2}/\d{2}/\d{4},?\s+se ha anulado exitosamente[^.]*\.)', text, re.I)

        if not tx_match and not success_match:
            raise SiiServiceError(self._extract_sii_error_message(html))

        tx = tx_match.group(1) if tx_match else ""
        msg = success_match.group(1) if success_match else text[:300]
        return VoidReceipt(
            number=invoice_number,
            transaction_number=tx,
            message=msg,
        )
