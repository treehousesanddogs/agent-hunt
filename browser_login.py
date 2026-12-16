"""Open a private browser profile for the user to sign in once."""
import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright
from board_apply import profile_dir

LOGIN_URLS = {
    "linkedin": "https://www.linkedin.com/login",
    "naukri": "https://login.naukri.com/nLogin/Login.php",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("board", choices=LOGIN_URLS)
    board = parser.parse_args().board
    directory = profile_dir(board)
    Path(directory).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(directory, headless=False)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto(LOGIN_URLS[board], wait_until="domcontentloaded")
            print("Sign in in the browser, then close its window to save the session.")
            page.wait_for_event("close", timeout=0)
        finally:
            from playwright.sync_api import Error
            try:
                context.close()
            except Error:
                pass  # The user may already have closed the browser window.


if __name__ == "__main__":
    main()
