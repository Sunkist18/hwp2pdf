class Hwp2PdfError(Exception):
    pass


class AuthError(Hwp2PdfError):
    pass


class UploadError(Hwp2PdfError):
    pass


class ConvertError(Hwp2PdfError):
    pass
