"""HTTPS certificates for every module that sends requests (src/io/web_*.py)."""


def secure_ssl():
    """Use the Windows certificate store (truststore) for HTTPS, when it is installed.
    Call it before requests is imported (it lives here so that importing it loads nothing else)."""
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
