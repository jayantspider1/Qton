"""Start KIRO Pro's desktop window.

Run with:  start_kiro.bat   (or: %LOCALAPPDATA%\\KIRO_Pro\\venv\\Scripts\\python.exe main.py)
"""
import sys

# Norton (and some company networks) re-sign HTTPS traffic with their own certificate, which only the
# Windows certificate store trusts. truststore makes Python use that store.
try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

import webview  # noqa: E402

from kiro import AGENT_NAME, paths  # noqa: E402
from kiro.app import KiroApi, KiroApp  # noqa: E402


def main():
    holder = {}
    app = KiroApp(window_getter=lambda: holder.get("window"))
    api = KiroApi(app)
    window = webview.create_window(
        AGENT_NAME, url=str(paths.UI_DIR / "index.html"), js_api=api,
        width=1280, height=860, min_size=(900, 600), background_color="#0f1115")
    holder["window"] = window
    window.events.closing += lambda: app.shutdown()
    webview.start(debug="--debug" in sys.argv, private_mode=False,
                  storage_path=str(paths.LOCAL_BASE / "webview"))


if __name__ == "__main__":
    main()
