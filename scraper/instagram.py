from instagrapi import Client
from instagrapi.exceptions import (
    TwoFactorRequired, BadPassword, ChallengeRequired,
    SelectContactPointRecoveryForm,
)
import os

SESSION_FILE = "ig_session.json"

_cl = None
_pending_username = None
_pending_password = None


def _fresh_client() -> Client:
    c = Client()
    c.delay_range = [1, 3]
    return c


def _get_client() -> Client:
    global _cl
    if _cl is None:
        _cl = _fresh_client()
    return _cl


def _do_login(client: Client, username: str, password: str, verification_code: str = None) -> dict:
    try:
        if verification_code:
            client.login(username, password, verification_code=verification_code)
        else:
            client.login(username, password)
        client.dump_settings(SESSION_FILE)
        return {"success": True}
    except TwoFactorRequired:
        return {"success": False, "two_factor": True}
    except ChallengeRequired:
        return {
            "success": False,
            "challenge": True,
            "msg": "Instagram wants to verify it's you. Open your Instagram app, tap 'Was this you?', then retry.",
        }
    except BadPassword:
        return {"success": False, "error": "Wrong username or password."}
    except Exception as e:
        return {"success": False, "error": str(e)}


def login(username: str, password: str, verification_code: str = None) -> dict:
    global _cl, _pending_username, _pending_password
    _pending_username = username
    _pending_password = password

    if os.path.exists(SESSION_FILE):
        try:
            c = _fresh_client()
            c.load_settings(SESSION_FILE)
            c.login(username, password)
            c.dump_settings(SESSION_FILE)
            _cl = c
            return {"success": True}
        except Exception:
            pass

    _cl = _fresh_client()
    return _do_login(_cl, username, password, verification_code)


def login_retry() -> dict:
    global _cl, _pending_username, _pending_password
    if not _pending_username:
        return {"success": False, "error": "No pending login. Enter credentials again."}

    if os.path.exists(SESSION_FILE):
        os.remove(SESSION_FILE)

    _cl = _fresh_client()
    return _do_login(_cl, _pending_username, _pending_password)


def is_logged_in() -> bool:
    try:
        _get_client().account_info()
        return True
    except Exception:
        return False


def get_client() -> Client:
    return _get_client()
