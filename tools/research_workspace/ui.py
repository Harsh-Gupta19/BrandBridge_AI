"""Preserved research launch API; default to named datasets and keep raw operations in Advanced."""
from __future__ import annotations

import tkinter as tk


def launch(connections: str|None=None, output: str|None=None, initial: str='collections', advanced: bool=False) -> None:
    """Launch the dataset console or the existing technical workbench explicitly."""
    if advanced:
        from .technical_ui import launch as technical_launch
        technical_launch(connections,output,initial)
        return
    from .desktop import Desktop
    root=tk.Tk();Desktop(root,connections,output);root.mainloop()
