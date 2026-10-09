import sys
from getpass import getpass
from pathlib import Path
from urllib.parse import quote, unquote

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def decode_password(encoded_password: str) -> str:
    """Decode a URL-encoded database password."""
    return unquote(encoded_password)


def main() -> None:
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))

    from sqlalchemy.engine import make_url

    from app.core.config import settings

    password = getpass("Enter new database password: ")
    print("Encoded password:", quote(password, safe=""))
    url = make_url(settings.database_url)
    print("Current DATABASE_URL:", url.render_as_string(hide_password=True))

    print("Decoded password:", decode_password("brandBridge_%21%40%23321"));

if __name__ == "__main__":
    main()
