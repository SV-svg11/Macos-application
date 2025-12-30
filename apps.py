# app_with_login.py
# Single-file app that shows Login/Signup first, then launches the main "Mac-soft Tool" on successful login.
# The "Game" icon now opens ChessMateAI (embedded) using a relative Stockfish path.

import os
import json
from tkinter import *
from tkinter import messagebox
import tkinter as tk
from tkinter import ttk, filedialog
import platform
import psutil
import subprocess
import webbrowser as wb
import random
from datetime import datetime
from time import strftime
import pygame
import requests
import pyautogui
import threading
import time

# Optional external libs used in the main app:
# screen_brightness_control, comtypes, pycaw, tkcalendar
# They are imported where used so login still works if they're missing.

DATA_FILE = "user_data.json"

# -------------------------
# Helper functions for login
# -------------------------
def save_user(username, password):
    """Save username and password to local JSON file (overwrites existing)."""
    data = {"username": username, "password": password}
    with open(DATA_FILE, "w") as f:
        json.dump(data, f)

def load_user():
    """Load saved user if exists."""
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r") as f:
            try:
                return json.load(f)
            except Exception:
                return None
    return None

# -------------------------
# ChessMateAI (embedded) - uses python-chess and optional Stockfish
# -------------------------
# We'll implement ChessMateWindow as a Toplevel so it runs inside your main Tk app.
# It uses a relative Stockfish path so you can copy the whole folder.

try:
    import chess
    import chess.pgn
except Exception:
    chess = None

# Build relative stockfish path
DEFAULT_STOCKFISH_BIN = "stockfish-windows-x86-64-avx2.exe"  # keep name user used
STOCKFISH_RELATIVE = os.path.join(os.path.dirname(__file__), "stockfish", DEFAULT_STOCKFISH_BIN)
# We'll attempt to import Stockfish only when creating the chess window
try:
    from stockfish import Stockfish
except Exception:
    Stockfish = None

class ChessMateWindow(tk.Toplevel):
    SQUARE_BASE = 72
    LIGHT = "#f5f5dc"
    DARK = "#b58863"
    HIGHLIGHT = "#f3f36b"
    LAST_MOVE = "#a8d08d"
    FONT_FAMILY = "San Francisco" if os.name == "posix" else "Segoe UI"
    UNICODE = {
        'P': '♙', 'N': '♘', 'B': '♗', 'R': '♖', 'Q': '♕', 'K': '♔',
        'p': '♟', 'n': '♞', 'b': '♝', 'r': '♜', 'q': '♛', 'k': '♚'
    }

    def __init__(self, master=None, stockfish_path=STOCKFISH_RELATIVE):
        super().__init__(master=master)
        self.title("♛ ChessMateAI — MacOS Edition")
        self.geometry("1120x720")
        self.minsize(920, 560)
        self.configure(bg="#e0e0e0")

        self.square_size = self.SQUARE_BASE

        if chess is None:
            messagebox.showerror("Missing dependency", "python-chess is required to run the chess game. Install with: pip install python-chess")
            # create a minimal fallback window and return
            self.destroy()
            return

        self.board = chess.Board()
        self.selected = None
        self.flip = False

        # Bot and Stockfish engine
        self.stockfish_path = stockfish_path
        self.sf = None
        self._init_stockfish()

        self.bot_enabled = True if self.sf else False
        self.bot_color = chess.BLACK
        self.bot_thread = None
        self.bot_stop = threading.Event()
        self.bot_thinking_dots_job = None
        self.thinking_ticks = 0

        self._build_ui()
        self._render_board()
        # --- After rendering pieces and updating info ---
        self._update_info()

        # --- Game state check ---
        if self.board.is_checkmate():
            winner = "Black" if self.board.turn == chess.WHITE else "White"
            messagebox.showinfo("Checkmate", f"♔ Checkmate! {winner} wins!")
        elif self.board.is_stalemate():
            messagebox.showinfo("Draw", "It's a stalemate! Game drawn.")
        elif self.board.is_insufficient_material():
            messagebox.showinfo("Draw", "Draw by insufficient material.")
        elif self.board.is_check():
            self.status_var.set("Check!")


    def _init_stockfish(self):
        if Stockfish is None:
            self.sf = None
            return
        if os.path.exists(self.stockfish_path):
            try:
                self.sf = Stockfish(self.stockfish_path, parameters={"Skill Level": 10})
            except Exception:
                self.sf = None
        else:
            # try searching in the stockfish folder for any executable
            sf_dir = os.path.join(os.path.dirname(__file__), "stockfish")
            if os.path.isdir(sf_dir):
                for fname in os.listdir(sf_dir):
                    fpath = os.path.join(sf_dir, fname)
                    if os.path.isfile(fpath) and ("stockfish" in fname.lower()):
                        try:
                            self.sf = Stockfish(fpath, parameters={"Skill Level": 10})
                            self.stockfish_path = fpath
                            break
                        except Exception:
                            self.sf = None
            else:
                self.sf = None

    # --- UI Build ---
    def _build_ui(self):
        top = tk.Frame(self, bg="#f0f0f0", bd=0, highlightthickness=0)
        top.pack(side=tk.TOP, fill=tk.X, padx=8, pady=8)

        btn_style = {"bg":"#ffffff", "fg":"#222", "bd":0, "relief":"ridge", "font":(self.FONT_FAMILY,10), "padx":10,"pady":5}

        tk.Button(top, text="New Game", command=self.new_game, **btn_style).pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Undo", command=self.undo, **btn_style).pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Flip Board", command=self.flip_board, **btn_style).pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Save PGN", command=self.save_pgn, **btn_style).pack(side=tk.LEFT, padx=4)
        tk.Button(top, text="Toggle Bot", command=self.toggle_bot, **btn_style).pack(side=tk.LEFT, padx=4)

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(top, textvariable=self.status_var, font=(self.FONT_FAMILY,10,"italic"), bg="#f0f0f0").pack(side=tk.RIGHT, padx=8)

        main = tk.Frame(self, bg="#e0e0e0")
        main.pack(fill=tk.BOTH, expand=True)

        board_frame = tk.Frame(main, bg="#e0e0e0")
        board_frame.pack(side=tk.LEFT, padx=12, pady=12)
        self.canvas = tk.Canvas(board_frame, width=8*self.square_size, height=8*self.square_size, bd=0, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self.on_click)
        self.canvas.bind("<Configure>", lambda e: self._on_resize(e))

        right = tk.Frame(main, bg="#e0e0e0")
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=8, pady=8)

        moves_box = tk.LabelFrame(right, text="Moves", bg="#ffffff", fg="#222", font=(self.FONT_FAMILY,10,"bold"))
        moves_box.pack(fill=tk.BOTH, expand=True)
        self.move_list = tk.Listbox(moves_box, activestyle="none", font=(self.FONT_FAMILY,10), bg="#fdfdfd")
        self.move_list.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        sb = tk.Scrollbar(moves_box, command=self.move_list.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.move_list.config(yscrollcommand=sb.set)

        info_box = tk.LabelFrame(right, text="Info", bg="#ffffff", fg="#222", font=(self.FONT_FAMILY,10,"bold"))
        info_box.pack(fill=tk.X, pady=(8,0))
        self.turn_var = tk.StringVar(value="White to move")
        tk.Label(info_box, textvariable=self.turn_var, bg="#ffffff", font=(self.FONT_FAMILY,10)).pack(anchor="w")

        fen_box = tk.Frame(right, bg="#e0e0e0", pady=4)
        fen_box.pack(fill=tk.X, pady=(8,0))
        tk.Label(fen_box, text="FEN:", bg="#e0e0e0").pack(side=tk.LEFT)
        self.fen_entry = tk.Entry(fen_box)
        self.fen_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        tk.Button(fen_box, text="Set", command=self.set_fen, **btn_style).pack(side=tk.LEFT, padx=4)
        tk.Button(fen_box, text="Load", command=self.load_fen, **btn_style).pack(side=tk.LEFT, padx=4)

    # --- Board rendering & helpers ---
    def _on_resize(self, event):
        size = min(event.width, event.height)
        sq = max(40, size//8)
        if sq != self.square_size:
            self.square_size = sq
            self.canvas.config(width=8*sq, height=8*sq)
            self._render_board()

    def _render_board(self):
        self.canvas.delete("all")
        s = self.square_size
        for rank in range(8):
            for file in range(8):
                if not self.flip:
                    f = file; r = 7-rank
                else:
                    f = 7-file; r = rank
                color = self.LIGHT if (f+r)%2==0 else self.DARK
                self.canvas.create_rectangle(file*s, rank*s, (file+1)*s, (rank+1)*s, fill=color, outline=color)

        if self.board.move_stack:
            last = self.board.move_stack[-1]
            self._highlight_move(last, self.LAST_MOVE)

        if self.selected is not None:
            self._highlight_square(self.selected, self.HIGHLIGHT)
            for mv in self.board.legal_moves:
                if mv.from_square==self.selected:
                    self._highlight_square(mv.to_square, self.HIGHLIGHT)

        for sq in chess.SQUARES:
            p = self.board.piece_at(sq)
            if p:
                f = chess.square_file(sq)
                r = chess.square_rank(sq)
                canvas_file = f if not self.flip else 7-f
                canvas_rank = 7-r if not self.flip else r
                cx = canvas_file*s + s//2
                cy = canvas_rank*s + s//2
                glyph = self.UNICODE.get(p.symbol(), "?")
                font_sz = max(18, int(s*0.62))
                self.canvas.create_text(cx, cy, text=glyph, font=(self.FONT_FAMILY,font_sz))

        for i in range(8):
            self.canvas.create_text(i*s+6, 8*s-6, text=chr(ord('a')+i), anchor="sw", font=(self.FONT_FAMILY,9))
            self.canvas.create_text(6, i*s+6, text=str(8-i), anchor="nw", font=(self.FONT_FAMILY,9))

        self._update_info()

    def _highlight_square(self, square, color):
        f = chess.square_file(square)
        r = chess.square_rank(square)
        canvas_file = f if not self.flip else 7-f
        canvas_rank = 7-r if not self.flip else r
        x1 = canvas_file*self.square_size; y1 = canvas_rank*self.square_size
        x2 = x1+self.square_size; y2 = y1+self.square_size
        self.canvas.create_rectangle(x1,y1,x2,y2,fill=color,outline=color)

    def _highlight_move(self, move, color):
        self._highlight_square(move.from_square, color)
        self._highlight_square(move.to_square, color)

    def _update_info(self):
        self.turn_var.set("White to move" if self.board.turn else "Black to move")
        self.move_list.delete(0, tk.END)
        tmp = chess.Board()
        idx = 1
        line = ""
        for mv in self.board.move_stack:
            san = tmp.san(mv)
            if tmp.turn==chess.WHITE:
                line = f"{idx}. {san}"
            else:
                line = f"{line}   {san}"
                idx+=1
                self.move_list.insert(tk.END,line)
                line=""
            tmp.push(mv)
        if line:
            self.move_list.insert(tk.END,line)

    # --- Input handling ---
    def on_click(self, event):
        file = event.x // self.square_size
        rank = event.y // self.square_size
        f = file if not self.flip else 7-file
        r = 7-rank if not self.flip else rank
        sq = chess.square(f,r)
        piece = self.board.piece_at(sq)
        if self.selected is None:
            if piece is None or piece.color != self.board.turn: return
            self.selected = sq
            self._render_board()
            return
        move = chess.Move(self.selected, sq)
        if self.board.piece_type_at(self.selected) == chess.PAWN and chess.square_rank(sq) in (0,7):
            p = simpledialog.askstring("Promotion","Promote to (q,r,b,n):",parent=self)
            if p:
                move = chess.Move(self.selected,sq,promotion={'q':chess.QUEEN,'r':chess.ROOK,'b':chess.BISHOP,'n':chess.KNIGHT}.get(p.lower()[0],chess.QUEEN))
            else:
                self.selected=None; self._render_board(); return
        if move in self.board.legal_moves:
            self.board.push(move)
            self.selected=None
            self._render_board()
            if self.bot_enabled and self.board.turn==self.bot_color and self.sf:
                self._start_bot_thread()
        else:
            self.selected = sq if piece and piece.color==self.board.turn else None
            self._render_board()

    # --- Game controls ---
    def new_game(self):
        if self.bot_enabled and self.bot_thread and self.bot_thread.is_alive(): self.stop_bot()
        self.board.reset()
        self.selected=None
        self._render_board()

    def undo(self):
        if self.board.move_stack: self.board.pop()
        self.selected=None
        self._render_board()

    def flip_board(self):
        self.flip = not self.flip
        self._render_board()

    def save_pgn(self):
        game=chess.pgn.Game(); node=game; game.headers["Event"]="ChessMateAI MacOS export"
        for mv in self.board.move_stack: node=node.add_variation(mv)
        pgn_text=str(game)
        file = filedialog.asksaveasfilename(defaultextension=".pgn",filetypes=[("PGN","*.pgn"),("All files","*.*")])
        if not file: return
        with open(file,"w",encoding="utf-8") as fh: fh.write(pgn_text)
        messagebox.showinfo("Saved",f"PGN saved to {file}")

    def load_fen(self):
        fen=simpledialog.askstring("Load FEN","Enter FEN:",parent=self)
        if not fen: return
        try: self.board.set_fen(fen); self._render_board()
        except Exception as e: messagebox.showerror("Invalid FEN",str(e))

    def set_fen(self):
        fen=simpledialog.askstring("Set FEN","Enter FEN:",parent=self,initialvalue=self.board.fen())
        if not fen: return
        try: self.board.set_fen(fen); self.selected=None; self._render_board()
        except Exception as e: messagebox.showerror("Invalid FEN",str(e))

    # --- Bot (Stockfish) ---
    def toggle_bot(self):
        if not self.sf:
            messagebox.showwarning("Stockfish not found", "Stockfish engine not available — bot disabled.")
            return
        self.bot_enabled = not self.bot_enabled
        if self.bot_enabled:
            if self.board.turn==self.bot_color: self._start_bot_thread()
        else:
            self.stop_bot()

    def stop_bot(self):
        if self.bot_thread and self.bot_thread.is_alive():
            self.bot_stop.set(); self.bot_thread.join()
        self.bot_thread=None; self.bot_stop.clear(); self.status_var.set("Ready")

    def _start_bot_thread(self):
        if self.bot_thread and self.bot_thread.is_alive(): return
        self.bot_thread=threading.Thread(target=self._bot_move, daemon=True)
        self.bot_thread.start(); self.thinking_ticks=0; self._bot_thinking_animation()

    def _bot_thinking_animation(self):
        if self.bot_thread and self.bot_thread.is_alive():
            dots="."*(self.thinking_ticks%4)
            self.status_var.set(f"Stockfish thinking{dots}")
            self.thinking_ticks+=1
            self.bot_thinking_dots_job=self.after(400,self._bot_thinking_animation)
        else:
            self.status_var.set("Ready")
            if hasattr(self,'bot_thinking_dots_job'):
                try: self.after_cancel(self.bot_thinking_dots_job)
                except Exception: pass

    def _bot_move(self):
        if self.bot_stop.is_set(): return
        if not self.sf: return
        try:
            self.sf.set_fen_position(self.board.fen())
            move = self.sf.get_best_move()
            if move:
                mv=chess.Move.from_uci(move)
                if mv in self.board.legal_moves:
                    time.sleep(random.uniform(0.3,0.8))
                    self.board.push(mv)
        except Exception:
            pass
        try:
            self.after(0, self._render_board)
        except Exception:
            pass

# -------------------------
# Main app (original repaired_app)
# -------------------------
def run_auth_window():
    auth_root = Tk()
    auth_root.title("Login & Signup System")
    auth_root.geometry("420x400")
    auth_root.config(bg="#e3f2fd")

    def clear_frame():
        for widget in auth_root.winfo_children():
            widget.destroy()

    def show_login_page():
        clear_frame()
        Label(auth_root, text="User Login", font=("Arial", 20, "bold"), bg="#e3f2fd", fg="#0d47a1").pack(pady=15)

        Label(auth_root, text="Username:", font=("Arial", 12), bg="#e3f2fd").pack(pady=5)
        username_entry = Entry(auth_root, width=30, font=("Arial", 12))
        username_entry.pack()

        Label(auth_root, text="Password:", font=("Arial", 12), bg="#e3f2fd").pack(pady=5)
        password_entry = Entry(auth_root, width=30, font=("Arial", 12), show="*")
        password_entry.pack()

        def login():
            user = load_user()
            if user:
                if username_entry.get() == user.get("username") and password_entry.get() == user.get("password"):
                    messagebox.showinfo("Login Success", f"Welcome, {user['username']}!")
                    auth_root.destroy()
                    # Launch main app after successful login
                    launch_main_app()
                else:
                    messagebox.showerror("Error", "Invalid username or password!")
            else:
                messagebox.showwarning("No Account", "No account found. Please sign up first.")
                show_signup_page()

        def reset():
            username_entry.delete(0, END)
            password_entry.delete(0, END)

        Button(auth_root, text="Login", font=("Arial", 12, "bold"), bg="#64b5f6", fg="white",
               width=10, command=login).pack(pady=10)
        Button(auth_root, text="Reset", font=("Arial", 12, "bold"), bg="#81c784", fg="white",
               width=10, command=reset).pack(pady=5)
        Button(auth_root, text="Sign Up", font=("Arial", 12, "bold"), bg="#ffb74d", fg="white",
               width=10, command=show_signup_page).pack(pady=10)
        Button(auth_root, text="Exit", font=("Arial", 12, "bold"), bg="#e57373", fg="white",
               width=10, command=auth_root.destroy).pack(pady=5)

    def show_signup_page():
        clear_frame()
        Label(auth_root, text="Create Account", font=("Arial", 20, "bold"), bg="#e3f2fd", fg="#0d47a1").pack(pady=15)

        Label(auth_root, text="New Username:", font=("Arial", 12), bg="#e3f2fd").pack(pady=5)
        username_entry = Entry(auth_root, width=30, font=("Arial", 12))
        username_entry.pack()

        Label(auth_root, text="New Password:", font=("Arial", 12), bg="#e3f2fd").pack(pady=5)
        password_entry = Entry(auth_root, width=30, font=("Arial", 12), show="*")
        password_entry.pack()

        def register():
            username = username_entry.get().strip()
            password = password_entry.get().strip()

            if not username or not password:
                messagebox.showwarning("Input Error", "Please fill in all fields.")
                return

            save_user(username, password)
            messagebox.showinfo("Success", "Account created successfully! You can now log in.")
            show_login_page()

        Button(auth_root, text="Register", font=("Arial", 12, "bold"), bg="#64b5f6", fg="white",
               width=10, command=register).pack(pady=10)

        Button(auth_root, text="Back to Login", font=("Arial", 12, "bold"), bg="#ffb74d", fg="white",
               width=15, command=show_login_page).pack(pady=10)

    # Start page depending on existing data
    if load_user():
        show_login_page()
    else:
        show_signup_page()

    auth_root.mainloop()

# -------------------------
# Main app (original repaired_app)
# -------------------------
def launch_main_app():
    # imports that might be optional are placed here to avoid requiring them for the login screen
    try:
        import screen_brightness_control as pct
    except Exception:
        pct = None

    # pycaw audio control support (windows only)
    audio_volume = None
    try:
        from ctypes import cast, POINTER
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        device = AudioUtilities.GetSpeakers()
        interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        audio_volume = cast(interface, POINTER(IAudioEndpointVolume))
    except Exception:
        audio_volume = None

    # tkcalendar is optional; weather app uses requests and an API key file
    try:
        from tkcalendar import Calendar
    except Exception:
        Calendar = None

    # Build the main window
    root = tk.Tk()
    root.title("Mac-soft Tool")
    root.geometry("850x500+300+170")
    root.configure(bg="#292e2e")

    # optional icon
    try:
        image_icon = tk.PhotoImage(file="icon.png")
        root.iconphoto(False, image_icon)
    except Exception:
        pass

    Body = tk.Frame(root, width=900, height=600, bg="#d6d6d6")
    Body.pack(pady=20, padx=20)

    # LHS
    LHS = tk.Frame(Body, width=310, height=435, bg="#f4f5f5", highlightbackground="#adacb1", highlightthickness=1)
    LHS.place(x=10, y=10)

    try:
        photo = tk.PhotoImage(file="laptop.png")
        myimage = tk.Label(LHS, image=photo, background="#f4f5f5")
        myimage.place(x=2, y=20)
    except Exception:
        myimage = tk.Label(LHS, text="(logo)", background="#f4f5f5")
        myimage.place(x=2, y=20)

    my_system = platform.uname()
    l1 = tk.Label(LHS, text=my_system.node, bg="#f4f5f5", font=("Arial", 15), justify="center")
    l1.place(x=20, y=200)
    l2 = tk.Label(LHS, text=f"Version:{my_system.version}", bg="#f4f5f5", font=("Arial", 8), justify="center")
    l2.place(x=20, y=225)
    l3 = tk.Label(LHS, text=f"System:{my_system.system}", bg="#f4f5f5", font=("Arial", 15), justify="center")
    l3.place(x=20, y=250)
    l4 = tk.Label(LHS, text=f"Machine:{my_system.machine}", bg="#f4f5f5", font=("Arial", 15), justify="center")
    l4.place(x=20, y=285)

    ram_gb = round(psutil.virtual_memory().total / 1_000_000_000, 2)
    l5 = tk.Label(LHS, text=f"Total RAM installed: {ram_gb} GB", bg="#f4f5f5", font=("Arial", 12), justify="center")
    l5.place(x=20, y=310)

    l6 = tk.Label(LHS, text=f"Processor:{my_system.processor}", bg="#f4f5f5", font=("Arial", 8, "bold"), justify="center")
    l6.place(x=20, y=340)

    # RHS
    RHS = tk.Frame(Body, width=470, height=230, bg="#f4f5f5", highlightbackground="#adacb1", highlightthickness=1)
    RHS.place(x=330, y=10)

    system = tk.Label(RHS, text="MACOS Application offline", font=("Arial", 15), bg="#f4f5f5")
    system.place(x=10, y=10)

    # Battery helper
    def convertTime(seconds):
        try:
            seconds = int(seconds)
            if seconds < 0:
                return "Unknown"
            minutes, seconds = divmod(seconds, 60)
            hours, minutes = divmod(minutes, 60)
            return "%d:%02d:%02d" % (hours, minutes, seconds)
        except Exception:
            return "Unknown"

    def update_battery():
        try:
            battery = psutil.sensors_battery()
        except Exception:
            battery = None

        if battery is None:
            lbl.config(text="N/A")
            lbl_plug.config(text="Plug in: N/A")
            lbl_time.config(text="Time remaining: N/A")
            root.after(5000, update_battery)
            return

        percent = battery.percent
        secsleft = battery.secsleft
        time_str = convertTime(secsleft)

        lbl.config(text=f"{percent}%")
        lbl_plug.config(text=f"Plug in: {battery.power_plugged}")
        lbl_time.config(text=f"{time_str} remaining")

        try:
            if battery.power_plugged:
                battery_png = tk.PhotoImage(file="charging.png")
            else:
                battery_png = tk.PhotoImage(file="battery.png")
            battery_label.config(image=battery_png)
            battery_label.image = battery_png
        except Exception:
            pass

        lbl.after(1000, update_battery)

    battery_label = tk.Label(RHS, bg="#f4f5f5")
    battery_label.place(x=15, y=50)

    lbl = tk.Label(RHS, font=("Arial", 40, "bold"), bg="#f4f5f5")
    lbl.place(x=200, y=40)
    lbl_plug = tk.Label(RHS, font=("Arial", 10), bg="#f4f5f5")
    lbl_plug.place(x=20, y=100)
    lbl_time = tk.Label(RHS, font=("Arial", 15), bg="#f4f5f5")
    lbl_time.place(x=200, y=100)

    update_battery()

    # Speaker
    lbl_speaker = tk.Label(RHS, text="Speaker", font=('arial', 10, 'bold'), bg="#f4f5f5")
    lbl_speaker.place(x=10, y=150)
    volume_value = tk.DoubleVar(value=60)  # scale uses 0..100

    def volume_changed(value):
        try:
            v = float(value)
            scalar = max(0.0, min(1.0, v / 100.0))
            if audio_volume is not None:
                audio_volume.SetMasterVolumeLevelScalar(scalar, None)
        except Exception:
            pass

    volume = ttk.Scale(RHS, from_=100, to=0, orient="horizontal", command=volume_changed, variable=volume_value)
    volume.place(x=90, y=150)
    volume.set(60)

    # Brightness (optional: requires screen_brightness_control)
    lbl_brightness = tk.Label(RHS, text="Brightness", bg="#f4f5f5")
    lbl_brightness.place(x=10, y=190)
    current_value = tk.DoubleVar(value=50)

    def brightness_changed(value):
        try:
            v = float(value)
            v_int = int(max(0, min(100, v)))
            if pct:
                pct.set_brightness(v_int)
        except Exception:
            pass

    brightness = ttk.Scale(RHS, from_=0, to=100, orient='horizontal', command=brightness_changed, variable=current_value)
    brightness.place(x=90, y=190)
    brightness.set(50)

    # Apps
    def calendar_app():
        if Calendar is None:
            messagebox.showerror("Missing Dependency", "tkcalendar not installed.")
            return

        def SelectDate():
            myDate = mycal.get_date()
            selectedDate = tk.Label(app3, text=myDate)
            selectedDate.pack(padx=2, pady=2)

        app3 = tk.Toplevel(root)
        app3.geometry("300x300")
        app3.title("CALENDAR EXPERT")
        app3.configure(bg="light blue")
        try:
            myimage = tk.PhotoImage(file="App3.png")
            app3.iconphoto(False, myimage)
        except Exception:
            pass

        mycal = Calendar(app3, setmode='day', date_pattern='d/m/yy')
        mycal.pack(padx=15, pady=15)
        open_cal = tk.Button(app3, text="select date", command=SelectDate)
        open_cal.pack(padx=15, pady=15)

    def weather_app():
        url_api = "https://api.openweathermap.org/data/2.5/weather?q={}&appid={}"
        api_file = 'weather.key'
        api_key = None
        if os.path.exists(api_file):
            from configparser import ConfigParser
            file_a = ConfigParser()
            file_a.read(api_file)
            try:
                api_key = file_a['api_key']['key']
            except Exception:
                api_key = None

        def weather_find(city):
            if not api_key:
                messagebox.showerror("API Key", "weather.key not found or invalid")
                return None
            final = requests.get(url_api.format(city, api_key))
            if final.status_code == 200:
                json_file = final.json()
                city_name = json_file.get('name', '')
                country_name = json_file.get('sys', {}).get('country', '')
                k_temperature = json_file.get('main', {}).get('temp', 0)
                c_temperature = k_temperature - 273.15
                f_temperature = (k_temperature - 273.15) * 9 / 5 + 32
                weather_display = json_file.get('weather', [{}])[0].get('main', '')
                result = (city_name, country_name, c_temperature, f_temperature, weather_display)
                return result
            else:
                return None

        def print_weather():
            city = search_city.get().strip()
            if not city:
                messagebox.showerror("Error", "Please enter city name")
                return
            weather = weather_find(city)
            if weather:
                location_entry['text'] = '{}, {}'.format(weather[0], weather[1])
                temperature_entry['text'] = '{:.2f} C, {:.2f} F'.format(weather[2], weather[3])
                weather_entry['text'] = weather[4]
            else:
                messagebox.showerror("Error101", 'please enter a valid city name . Cannot find :(')

        app1 = tk.Toplevel(root)
        app1.geometry('700x400')
        app1.title('Weather app')
        app1.configure(bg="#f4f5f5")
        app1.resizable(False, False)

        search_city = tk.StringVar()
        enter_city = tk.Entry(app1, textvariable=search_city, fg="blue", font=('Arial', 30, 'bold'))
        enter_city.pack(pady=10)
        search_button = tk.Button(app1, text="SEARCH WEATHER ! ", width=20, bg="red", fg='white', font=('arial', 25, 'bold'),
                                  command=print_weather)
        search_button.pack(pady=10)
        location_entry = tk.Label(app1, text='', font=('arial', 25, 'bold'), bg="lightblue")
        location_entry.pack(pady=5)
        temperature_entry = tk.Label(app1, text="", font=('arial', 20, 'bold'), bg='lightblue')
        temperature_entry.pack(pady=5)
        weather_entry = tk.Label(app1, text="", font=('arial', 20, 'bold'), bg='lightblue')
        weather_entry.pack(pady=5)

    def clock_app():
        app2 = tk.Toplevel(root)
        app2.geometry("850x110+300+10")
        app2.title('clock')
        app2.configure(bg='#292e2e')
        app2.resizable(False, False)

        def update_clock():
            text = strftime('%I:%M:%S %p')
            lbl_clock.config(text=text)
            lbl_clock.after(1000, update_clock)

        lbl_clock = tk.Label(app2, font=("digital-7", 40, 'bold'), width=20, bg="#f4f5f5", fg="#292e2e")
        lbl_clock.pack(anchor='center', pady=20)
        update_clock()

    button_mode = True

    def mode():
        nonlocal button_mode
        button_mode = not button_mode
        if not button_mode:  # dark mode
            bg_main = "#292e2e"
            fg_label = "#d6d6d6"
            lhs_bg = "#292e2e"
        else:  # light mode
            bg_main = "#f4f5f5"
            fg_label = "#292e2e"
            lhs_bg = "#f4f5f5"

        LHS.config(bg=lhs_bg)
        try:
            myimage.config(bg=lhs_bg)
        except Exception:
            pass
        for lbl_widget in (l1, l2, l3, l4, l5, l6):
            lbl_widget.config(bg=lhs_bg, fg=fg_label)
        RHB.config(bg=bg_main)
        apps.config(bg=bg_main, fg=fg_label)

    # --- REPLACED: game() now launches ChessMateWindow (embedded ChessMateAI) ---
    def game():
        # Open the chess window in the same process (Toplevel). Ensure python-chess is installed.
        if chess is None:
            messagebox.showerror("Missing dependency", "python-chess is required for the chess game. Install with: pip install python-chess")
            return
        # create Toplevel chess window
        ChessMateWindow(master=root, stockfish_path=STOCKFISH_RELATIVE)

    def take_screenshot():
        if pyautogui is None:
            messagebox.showerror("Dependency missing", "pyautogui is required for screenshots. Install with: pip install pyautogui")
            return
        root.iconify()
        myscreenshot = pyautogui.screenshot()
        file_path = filedialog.asksaveasfilename(defaultextension='.png')
        if file_path:
            myscreenshot.save(file_path)
        root.deiconify()

    def open_file_explorer():
        # Cross-platform open folder
        folder = r"C:\path\of\folder\file"
        if os.path.exists(folder):
            try:
                if platform.system() == "Windows":
                    os.startfile(folder)
                elif platform.system() == "Darwin":  # macOS
                    subprocess.Popen(["open", folder])
                else:  # linux
                    subprocess.Popen(["xdg-open", folder])
                return
            except Exception:
                pass
        # fallback: ask user to choose folder
        messagebox.showinfo("Open", "Path not found — choose a folder manually.")
        filedialog.askdirectory()

    def open_google():
        wb.open_new_tab('https://www.google.com/')

    def open_youtube():
        wb.open_new_tab('https://www.youtube.com/')

    def close_window():
        root.destroy()

    # RHB buttons
    RHB = tk.Frame(Body, width=470, height=190, bg="#f4f5f5", highlightbackground="#adacb1", highlightthickness=1)
    RHB.place(x=330, y=255)

    apps = tk.Label(RHB, text="Apps", font=("Arial", 15), bg="#f4f5f5")
    apps.place(x=10, y=10)

    def safe_photo(path):
        try:
            return tk.PhotoImage(file=path)
        except Exception:
            return None

    app1_image = safe_photo("App1.png")
    app1 = tk.Button(RHB, image=app1_image, bd=0, command=weather_app) if app1_image else tk.Button(RHB, text="Weather", bd=0, command=weather_app)
    app1.place(x=15, y=50)

    app2_image = safe_photo("App2.png")
    app2 = tk.Button(RHB, image=app2_image, bd=0, command=clock_app) if app2_image else tk.Button(RHB, text="Clock", bd=0, command=clock_app)
    app2.place(x=100, y=50)

    app3_image = safe_photo("App3.png")
    app3 = tk.Button(RHB, image=app3_image, bd=0, command=calendar_app) if app3_image else tk.Button(RHB, text="Calendar", bd=0, command=calendar_app)
    app3.place(x=185, y=50)

    app4_image = safe_photo("App4.png")
    app4 = tk.Button(RHB, image=app4_image, bd=0, command=mode) if app4_image else tk.Button(RHB, text="Mode", bd=0, command=mode)
    app4.place(x=270, y=50)

    app5_image = safe_photo("App5.png")
    app5 = tk.Button(RHB, image=app5_image, bd=0, command=game) if app5_image else tk.Button(RHB, text="Game", bd=0, command=game)
    app5.place(x=355, y=50)

    app6_image = safe_photo("App6.png")
    app6 = tk.Button(RHB, image=app6_image, bd=0, command=take_screenshot) if app6_image else tk.Button(RHB, text="Screenshot", bd=0, command=take_screenshot)
    app6.place(x=15, y=120)

    app7_image = safe_photo("App7.png")
    app7 = tk.Button(RHB, image=app7_image, bd=0, command=open_file_explorer) if app7_image else tk.Button(RHB, text="Files", bd=0, command=open_file_explorer)
    app7.place(x=100, y=120)

    app8_image = safe_photo("App8.png")
    app8 = tk.Button(RHB, image=app8_image, bd=0, command=open_google) if app8_image else tk.Button(RHB, text="Chrome", bd=0, command=open_google)
    app8.place(x=185, y=120)

    app9_image = safe_photo("App9.png")
    app9 = tk.Button(RHB, image=app9_image, bd=0, command=open_youtube) if app9_image else tk.Button(RHB, text="YouTube", bd=0, command=open_youtube)
    app9.place(x=270, y=120)

    app10_image = safe_photo("App10.png")
    app10 = tk.Button(RHB, image=app10_image, bd=0, command=close_window) if app10_image else tk.Button(RHB, text="Close", bd=0, command=close_window)
    app10.place(x=355, y=120)

    root.mainloop()

# -------------------------
# Run the auth window then app
# -------------------------
if __name__ == "__main__":
    run_auth_window()
