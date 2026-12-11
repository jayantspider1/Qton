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

from kiro import AGENT_NAME, paths  # noqa: E402
from kiro.single_instance import SingleInstance  # noqa: E402


def main():
    single = SingleInstance(paths.DATA_DIR, AGENT_NAME)
    state = single.start_or_show()
    if state != "start":
        if state == "hidden":
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, "KIRO Pro is already running, but its window cannot be found.\n\nOpen Task Manager, end "
                      "'Python', then start KIRO again.", AGENT_NAME, 0x40)
        return

    import webview
    from kiro.app import KiroApi, KiroApp
    holder = {}
    app = KiroApp(window_getter=lambda: holder.get("window"))
    api = KiroApi(app)
    window = webview.create_window(
        AGENT_NAME, url=str(paths.UI_DIR / "index.html"), js_api=api,
        width=1280, height=860, min_size=(900, 600), background_color="#0f1115")
    holder["window"] = window
    window.events.closing += app.on_closing
    webview.start(debug="--debug" in sys.argv, private_mode=False,
                  storage_path=str(paths.LOCAL_BASE / "webview"))
    single.release()


if __name__ == "__main__":
    main()
