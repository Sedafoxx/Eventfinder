import os
from instagrapi import Client
from instagrapi.exceptions import LoginRequired, ChallengeRequired

SESSION_FILE = "ig_session.json"
_client = None


def _challenge_code_handler(username: str, choice: int) -> str:
    print(f"\n[ig] Instagram sent a verification code to your email/phone.")
    return input("[ig] Enter the code: ").strip()


def get_client() -> Client:
    global _client
    if _client:
        return _client

    cl = Client()
    cl.delay_range = [1, 3]
    cl.challenge_code_handler = _challenge_code_handler

    username = os.environ["IG_USERNAME"]
    password = os.environ["IG_PASSWORD"]

    if os.path.exists(SESSION_FILE):
        try:
            cl.load_settings(SESSION_FILE)
            cl.login(username, password)
            cl.dump_settings(SESSION_FILE)
            _client = cl
            return cl
        except (LoginRequired, ChallengeRequired):
            os.remove(SESSION_FILE)

    cl.login(username, password)
    cl.dump_settings(SESSION_FILE)
    _client = cl
    return cl


def reset_client():
    global _client
    _client = None
    if os.path.exists(SESSION_FILE):
        os.remove(SESSION_FILE)
