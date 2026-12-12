import re
import json
import quickjs
from bs4 import BeautifulSoup

_JS_PRELUDE = """
function formatMiles(v, sep) { return v == null ? "" : String(v); }
function uppercase(v) { return v == null ? "" : String(v).toUpperCase(); }
function obtieneComuna(c) { return c == null ? "" : String(c); }
function nombreMes(m) { return m == null ? "" : String(m); }
function Trim(v) { return v == null ? "" : String(v).trim(); }
"""


class JsParsingService:
    """Servicio para parsear y ejecutar JavaScript extraído del HTML."""

    def _execute_js(self, html: str, array_name: str) -> dict:
        """Motor de ejecución de JS para extraer un objeto desde el HTML."""
        soup = BeautifulSoup(html, 'html.parser')
        scripts = soup.find_all('script')
        js_code = None
        for s in scripts:
            text = s.string or s.get_text()
            if text and f'var {array_name} = new Array();' in text:
                js_code = text
                break

        if not js_code:
            raise ValueError(f"No se encontró el script con `{array_name}` en el HTML.")

        # Reemplaza todas las declaraciones `var X = new Array();` por objetos literales `{}`
        js_code = re.sub(r'var\s+(\w+)\s*=\s*new\s+Array\(\)\s*;', r'var \1 = {};', js_code)

        js_to_execute = f"{_JS_PRELUDE}\n{js_code}\nJSON.stringify({array_name});"

        context = quickjs.Context()
        result_json = context.eval(js_to_execute)
        return json.loads(result_json)

    def extract_js_object(self, html: str, array_name: str) -> dict:
        """Extrae un objeto JS genérico declarado con `new Array()` desde el HTML."""
        return self._execute_js(html, array_name)

    def parse_xml_values(self, html: str) -> dict:
        """Extrae el objeto `xml_values` del HTML del SII."""
        return self._execute_js(html, 'xml_values')

    def parse_arr_informe_mensual(self, html: str) -> dict:
        """Extrae el objeto `arr_informe_mensual` del HTML del informe mensual."""
        return self._execute_js(html, 'arr_informe_mensual')

    def parse_informe_mensual_globals(self, html: str) -> dict:
        """Extrae `xml_values` del informe mensual, que contiene los totales."""
        return self._execute_js(html, 'xml_values')

    def parse_arr_direcciones(self, html: str) -> dict:
        """Extrae `arr_direcciones` del formulario de emisión."""
        return self._execute_js(html, 'arr_direcciones')

    def parse_arr_detalle_boleta(self, html: str) -> dict:
        """Extrae `arr_detalle_boleta` de la previsualización de emisión."""
        return self._execute_js(html, 'arr_detalle_boleta')
