"""Launch from repository root: python -m tools.annotation_facility."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    import tkinter as tk
    from tkinter import messagebox

    from app.database.session import SessionLocal

    from .manager import Manager
    from .service import Service

    root = tk.Tk()
    try:
        Manager(root, Service(SessionLocal))
    except Exception:
        messagebox.showerror(
            "Startup failed",
            "Check Docker, DATABASE_URL and migration 0012_annotation_facility. "
            "See this tool's README.",
        )
        root.destroy()
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
