class BHError(Exception):
    """Error base de la librería BH."""


class AuthError(BHError):
    """Error de autenticación o sesión."""


class SiiServiceError(BHError):
    """Error de negocio o respuesta inesperada devuelta por el SII."""


class ValidationError(BHError):
    """Error de validación de datos antes de enviar al SII."""
