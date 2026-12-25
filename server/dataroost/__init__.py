"""DataRoost: a local-first JSON sync hub.

The package is deliberately small and pure Python: it only imports the
standard library, ``starlette`` and ``uvicorn``.  See ``docs/architecture.md``
for the runtime binary gate that this constraint protects.
"""

__version__ = "0.1.0"
SERVER_VERSION = __version__
PROTOCOL_VERSION = 1

__all__ = ["__version__", "SERVER_VERSION", "PROTOCOL_VERSION"]
