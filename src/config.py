
from dataclasses import dataclass
from pathlib import Path
import sys


# Application settings
DEFAULT_SERVER_PORT = 6767

# TFTP settings
BLOCK_SIZE = 512
TRANSFER_MODE = "octet"

# Network settings
TIMEOUT = 3.0
MAX_RETRIES = 2

# TFTP opcodes
OP_RRQ = 1
OP_WRQ = 2
OP_DATA = 3
OP_ACK = 4
OP_ERROR = 5

# TFTP error codes
ERROR_UNDEFINED = 0
ERROR_FILE_NOT_FOUND = 1
ERROR_ACCESS_VIOLATION = 2
ERROR_DISK_FULL = 3
ERROR_ILLEGAL_OPERATION = 4
ERROR_UNKNOWN_TID = 5
ERROR_FILE_EXISTS = 6


@dataclass
class AppConfig:
    """Runtime application configuration."""

    local_ip: str | None = None
    server_ip: str | None = None
    server_port: int = DEFAULT_SERVER_PORT


def get_app_directory() -> Path:
    """Return directory containing the application executable."""

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parents[1]


def get_client_files_directory() -> Path:
    """Return path to the client_files directory."""

    return get_app_directory() / "client_files"
