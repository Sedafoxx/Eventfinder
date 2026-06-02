"""Run once to authenticate the bot account and save a session file."""
import os
from dotenv import load_dotenv
load_dotenv()

from instagrapi import Client
from instagrapi.exceptions import ChallengeRequired, BadPassword, TwoFactorRequired

SESSION_FILE = "ig_session.json"

def code_handler(username, choice):
    print(f"\n[!] Instagram sent a verification code.")
    return input("    Enter code here: ").strip()

cl = Client()
cl.delay_range = [1, 3]
cl.challenge_code_handler = code_handler

username = os.environ["IG_USERNAME"]
password = os.environ["IG_PASSWORD"]

print(f"[login] attempting as {username}...")

try:
    cl.login(username, password)
    cl.dump_settings(SESSION_FILE)
    print(f"[login] SUCCESS — logged in as @{cl.username}")
    print(f"[login] session saved to {SESSION_FILE}")
except BadPassword:
    print("[login] FAILED — wrong password")
except TwoFactorRequired:
    print("[login] FAILED — 2FA is on, disable it first")
except ChallengeRequired:
    print("[login] challenge triggered but code handler failed")
    print("        → open instagram.com in browser, log in manually, verify email, then retry")
except Exception as e:
    print(f"[login] FAILED — {type(e).__name__}: {e}")
