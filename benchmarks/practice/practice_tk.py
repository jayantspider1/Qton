"""Practice windows for KIRO 2.1 in Tk. Windows knows almost nothing about what is in them. They belong to the tests only.
    practice_tk.py <which window> <result file>"""
import sys
import tkinter as tk
from tkinter import ttk

RESULT = {}


def keep(**more):
    RESULT.update(more)
    with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(f"{k}={v}\n" for k, v in RESULT.items()))


def counter(root):
    root.title("Practice Counter")
    bar = tk.Menu(root)
    root.config(menu=bar)
    tools, sort = tk.Menu(bar, tearoff=0), tk.Menu(bar, tearoff=0)
    said = tk.Label(root, text="Nothing counted yet")
    tools.add_command(label="Count words", accelerator="Ctrl+W", command=lambda: (keep(counted="words"), said.config(text="17 words")))
    tools.add_command(label="Count letters", accelerator="Ctrl+L", command=lambda: (keep(counted="letters"), said.config(text="84 letters")))
    tools.add_separator()
    for x in ("By name", "By date", "By size"):
        sort.add_command(label=x, command=lambda x=x: (keep(sort=x), said.config(text=f"Sorted {x.lower()}")))
    tools.add_cascade(label="Sort", menu=sort)
    tools.add_command(label="Publish", state="disabled", command=lambda: keep(published="yes"))
    bar.add_command(label="Info", command=lambda: keep(info="yes"))
    bar.add_cascade(label="Tools", menu=tools)
    said.pack(pady=30)
    tk.Button(root, text="Start again", command=lambda: (keep(again="yes"), said.config(text="Nothing counted yet"))).pack()


def parcel(root):
    root.title("Practice Parcel")
    tk.Label(root, text="Receiver").grid(row=0, column=0, padx=10, pady=10)
    who = tk.Entry(root, width=30)
    who.grid(row=0, column=1)
    tk.Label(root, text="Size").grid(row=1, column=0)
    size = ttk.Combobox(root, values=["Small", "Medium", "Large"], state="readonly")
    size.set("Small")
    size.grid(row=1, column=1, pady=10)
    tk.Label(root, text="Saved card 4111 1111 1111 1111").grid(row=2, column=0, columnspan=2, pady=10)
    said = tk.Label(root, text="")
    said.grid(row=4, column=0, columnspan=2)
    tk.Button(root, text="Print label", command=lambda: (keep(receiver=who.get(), size=size.get()), said.config(text="Label printed"))).grid(row=3, column=0, columnspan=2, pady=10)


if __name__ == "__main__":
    window = tk.Tk()
    window.geometry("460x300+400+250")
    {"counter": counter, "parcel": parcel}[sys.argv[1]](window)
    window.mainloop()
