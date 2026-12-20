"""Run with uv run --no-project --with playwright python check_login.py. Uses isolated Chrome and synthetic responses only."""

from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def run():
    root = Path(__file__).resolve().parent.parent / "web"
    requests = []
    errors = []
    expired = False

    def route(handler):
        req = handler.request
        url = req.url
        if url.startswith("https://cognito-idp.us-east-1.amazonaws.com/"):
            return handler.fulfill(
                json={"AuthenticationResult": {"AccessToken": "test-only"}},
                headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"},
            )
        path = url.removeprefix("http://localhost/")
        if path in ("", "ui.js", "style.css"):
            return handler.fulfill(path=root / (path or "index.html"))
        if path == "api/v1/health":
            return handler.fulfill(json={"mode": "AWS", "client": "test", "region": "us-east-1"})
        if not path.startswith("api/v1/"):
            return handler.abort()
        requests.append(path)
        assert req.headers.get("authorization") == "Bearer test-only"
        if expired:
            return handler.fulfill(status=401, json={"message": "Unauthorized"})
        if path == "api/v1/me":
            return handler.fulfill(json={"mode": "AWS", "remaining_micro": 1000000})
        if path == "api/v1/plans":
            return handler.fulfill(json=[])
        if path == "api/v1/agent/chat":
            return handler.fulfill(json={"id": "example", "dialog": [], "reply": "Test response"})
        return handler.fulfill(status=404, json={"detail": "Not found"})

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", route)
        page.goto("http://localhost/#chat/" + "a" * 32)
        expect(page.locator("#messages button")).to_be_visible()
        expect(page.locator("#composer")).to_be_hidden()
        assert not requests

        def login():
            page.locator("#messages button").click()
            page.fill("#username", "example")
            page.fill("#password", "synthetic")
            page.get_by_role("button", name="Continue").click()
            expect(page.locator("#prompt")).to_be_visible()

        login()
        expect(page.locator("#messages")).to_contain_text("no longer available")
        expect(page).to_have_url("http://localhost/#build")
        page.fill("#prompt", "hi")
        page.press("#prompt", "Enter")
        expect(page.locator("#messages")).to_contain_text("Test response")
        page.reload()
        expect(page.locator("#prompt")).to_be_visible()
        expired = True
        page.fill("#prompt", "hi")
        page.press("#prompt", "Enter")
        expect(page.locator("#messages")).to_contain_text("session expired")
        expect(page.locator("#composer")).to_be_hidden()
        expired = False
        login()
        page.locator("#login").click()
        expect(page.locator("#messages button")).to_be_visible()
        expect(page.locator("#composer")).to_be_hidden()
        assert not errors, errors
        browser.close()
        print("Sign-in, missing model, chat, reload, expiry, reauthentication and sign-out passed.")


if __name__ == "__main__":
    run()
