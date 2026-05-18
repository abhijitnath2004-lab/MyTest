"""
Helper to generate a Fyers v3 access token.

Two paths are supported:

1. Manual flow (recommended for first-time users):
   - Run this file directly.
   - It prints a login URL.
   - Open the URL, log in, and Fyers redirects you to your redirect-URI with
     a query param `auth_code=...`.
   - Paste that auth_code back into the prompt.
   - The script exchanges it for an access token and prints it.

2. Programmatic use:
   - Call `generate_access_token(auth_code)` from your own code.
"""

from __future__ import annotations

from fyers_apiv3 import fyersModel

import config


def build_session() -> fyersModel.SessionModel:
    """Construct a Fyers SessionModel using values from config.py."""
    return fyersModel.SessionModel(
        client_id=config.CLIENT_ID,
        secret_key=config.SECRET_KEY,
        redirect_uri=config.REDIRECT_URI,
        response_type="code",
        grant_type="authorization_code",
    )


def get_login_url() -> str:
    """Return the URL the user should open in a browser to log in."""
    return build_session().generate_authcode()


def generate_access_token(auth_code: str) -> str:
    """
    Exchange an auth_code (from the Fyers redirect URL) for an access token.
    """
    session = build_session()
    session.set_token(auth_code)
    response = session.generate_token()

    if "access_token" not in response:
        raise RuntimeError(f"Failed to get access token: {response}")

    return response["access_token"]


def get_fyers_client(access_token: str) -> fyersModel.FyersModel:
    """Build a ready-to-use FyersModel client."""
    return fyersModel.FyersModel(
        client_id=config.CLIENT_ID,
        token=access_token,
        is_async=False,
        log_path="",
    )


if __name__ == "__main__":
    print("Open this URL in your browser, log in, and copy the `auth_code`:")
    print(get_login_url())
    code = input("\nPaste auth_code here: ").strip()
    token = generate_access_token(code)
    print("\nAccess token (set this as FYERS_ACCESS_TOKEN env var):\n")
    print(token)
