"""Measure a single Circuit Lab startup through the first Tk screen update."""

import time
from unittest.mock import patch

def main():
    started = time.perf_counter()
    from circuit_lab.app import CircuitLabApp

    app = CircuitLabApp()
    try:
        app.update_idletasks()
        app.update()
        elapsed = time.perf_counter() - started
        width, height = app.winfo_screenwidth(), app.winfo_screenheight()
        print(f"アプリ読込から初回画面更新まで: {elapsed:.3f} 秒 / 画面 {width}×{height}")
    finally:
        with patch("circuit_lab.app.save_settings"):
            app._close()


if __name__ == "__main__":
    main()
