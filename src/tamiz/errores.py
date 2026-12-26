class ErrorTamiz(Exception):
    """Base de todos los errores previstos; la CLI los muestra sin traza."""


class ErrorConfiguracion(ErrorTamiz):
    pass


class ErrorMedio(ErrorTamiz):
    """El archivo no se pudo leer o no contiene imagen utilizable."""


class ErrorOperacion(ErrorTamiz):
    """Una operación sobre archivos se abortó sin dejar cambios a medias."""


class ErrorDependencia(ErrorTamiz):
    """Falta un programa externo o un extra opcional."""
