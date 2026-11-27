import sys

from circuit_lab.app import CircuitLabApp


if __name__ == "__main__":
    if sys.version_info < (3, 12):
        raise SystemExit("Circuit Lab には Python 3.12 以上が必要です。")
    CircuitLabApp().mainloop()
