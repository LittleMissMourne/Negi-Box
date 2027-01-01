#!/usr/bin/env python3
"""Negi Box - a mod manager for Hatsune Miku: Project DIVA Mega Mix+
Made by Sylvie4Faith/ELFH. """
import filecmp, gzip, json, os, queue, re, secrets, shutil, subprocess, sys, tempfile, threading, time, webbrowser, zipfile, zlib
from pathlib import Path
try:
    import tkinter as tk
    from tkinter import filedialog, font as tkfont
except ImportError:
    sys.exit("Negi Box needs Tk. Rocky/Fedora: sudo dnf install python3-tkinter   Ubuntu: sudo apt install python3-tk")

VERSION = "1.2"
HERE = Path(__file__).resolve().parent
IMG = HERE / "img"
LANG = json.loads((HERE / "lang.json").read_text(encoding="utf-8"))
SETTINGS = Path.home() / ".negibox.json"
GAME_DIR_NAME = "Hatsune Miku Project DIVA Mega Mix Plus"
WINDOWS = os.name == "nt"

class Oops(Exception):
    """An error with a short code that the window translates."""
    def __init__(self, code, detail=""):
        super().__init__(code); self.code, self.detail = code, detail

# ---------- small file helpers ----------
def read(p):
    return Path(p).read_text(encoding="utf-8-sig", errors="surrogateescape")

def write(p, text):
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(text, encoding="utf-8", errors="surrogateescape")
    os.replace(tmp, p)

def settings():
    try: return json.loads(read(SETTINGS))
    except Exception: return {}

def save_settings(**kw):
    s = settings(); s.update(kw); write(SETTINGS, json.dumps(s, indent=2))

# ---------- tiny TOML edits (only the lines we care about, rest untouched) ----------
def top_part(text):
    # a multi-line array can start a line with "[", so only real [table] headers count
    m = re.search(r"(?m)^\s*\[\[?[A-Za-z0-9_.\"' -]+\]\]?\s*(#.*)?$", text)
    return (text[:m.start()], text[m.start():]) if m else (text, "")

STRING = r'"(?:[^"\\\n]|\\.)*"|\'[^\'\n]*\''

def unquote(s):
    if s[0] == "'": return s[1:-1]
    try: return json.loads(s)
    except ValueError: return s[1:-1]

def get_str(text, key, default=""):
    m = re.search(r"(?m)^[ \t]*%s[ \t]*=[ \t]*(%s)" % (key, STRING), top_part(text)[0])
    return unquote(m.group(1)) if m else default

def get_bool(text, key, default=True):
    m = re.search(r"(?m)^[ \t]*%s[ \t]*=[ \t]*(true|false)" % key, top_part(text)[0])
    return m.group(1) == "true" if m else default

def set_bool(text, key, value):
    top, rest = top_part(text)
    word = "true" if value else "false"
    top, n = re.subn(r"(?m)^([ \t]*%s[ \t]*=[ \t]*)(true|false)" % key, r"\g<1>" + word, top, count=1)
    if not n: top = "%s = %s\n%s" % (key, word, top)
    return top + rest

PRIORITY = re.compile(r"(?m)^[ \t]*priority[ \t]*=[ \t]*\[(?:\s|,|#[^\n]*|%s)*\]" % STRING)

def priority_list(game):
    cfg = game / "config.toml"
    m = PRIORITY.search(read(cfg)) if cfg.is_file() else None
    if not m: return []
    body = m.group(0).split("[", 1)[1]
    return [unquote(x) for x in re.findall(STRING, re.sub(r"(?m)^\s*#.*$", "", body))]

def write_priority(game, names):
    cfg = game / "config.toml"; text = read(cfg)
    line = "priority = [%s]" % ", ".join(json.dumps(n, ensure_ascii=False) for n in names)
    m = PRIORITY.search(text)
    if m: text = text[:m.start()] + line + text[m.end():]
    else:
        top, rest = top_part(text)
        text = top.rstrip("\n") + "\n" + line + "\n" + rest
    write(cfg, text)

def add_to_priority(game, folder):
    """If the loader has a priority list, only listed mods load, so add ours."""
    names = priority_list(game)
    if names and folder not in names: write_priority(game, names + [folder])

def tidy_priority(game, mods):
    """Lists hand-copied mods too, and puts Thumbnail Splitter first as its page asks."""
    if not (game / "config.toml").is_file(): return
    folders = [m["folder"] for m in mods]
    old = priority_list(game)
    split = [f for f in folders if "thumbnailsplitter" in re.sub(r"[^a-z]", "", f.lower())]
    if not old and not split: return
    names = old or folders
    names = names + [f for f in folders if f not in names]
    names = split + [n for n in names if n not in split]
    if names != old: write_priority(game, names)

# ---------- finding the game ----------
def steam_roots():
    h = Path.home()
    roots = [h/".local/share/Steam", h/".steam/steam", h/".var/app/com.valvesoftware.Steam/.local/share/Steam",
             h/"snap/steam/common/.local/share/Steam", h/"Library/Application Support/Steam"]
    if WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.insert(0, Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError: pass
        roots.append(Path(r"C:\Program Files (x86)\Steam"))
    return roots

def find_game():
    for root in steam_roots():
        libs = [root]
        vdf = root / "steamapps/libraryfolders.vdf"
        if vdf.is_file():
            libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', read(vdf))]
        for lib in libs:
            game = lib / "steamapps/common" / GAME_DIR_NAME
            if game.is_dir(): return str(game.resolve())
    return ""

def game_dir():
    p = settings().get("game", "")
    if not p or not Path(p).is_dir(): raise Oops("nogame")
    return Path(p)

def mods_dir(game):
    cfg = game / "config.toml"
    name = get_str(read(cfg), "mods", "mods") if cfg.is_file() else "mods"
    return game / (name or "mods")

# ---------- the mod list ----------
def mod_path(folder):
    base = mods_dir(game_dir())
    if not folder or folder in (".", "..") or "/" in folder or "\\" in folder: raise Oops("badmod")
    p = base / folder
    if not p.is_dir(): raise Oops("badmod")
    return p

def list_mods(base):
    out = []
    for d in sorted(base.iterdir(), key=lambda p: p.name.lower()) if base.is_dir() else []:
        cfg = d / "config.toml"
        if not d.is_dir() or d.name.startswith("."): continue
        try: text = read(cfg) if cfg.is_file() else None
        except OSError: text = None
        out.append({"folder": d.name, "ok": text is not None,
                    "name": (text and get_str(text, "name")) or d.name,
                    "author": text and get_str(text, "author") or "",
                    "version": text and get_str(text, "version") or "",
                    "enabled": text is not None and get_bool(text, "enabled"),
                    "dll": any(d.glob("*.dll"))})
        out[-1]["kind"] = category(d, d.name + " " + out[-1]["name"])
    return out

def state():
    s = settings()
    game = s.get("game") if s.get("game") and Path(s["game"]).is_dir() else ""
    if not game:
        game = find_game()
        if game: save_settings(game=game)
    r = {"game": game, "lang": s.get("lang", "en"), "linux": sys.platform.startswith("linux"),
         "mods": [], "hasMods": False, "loader": False, "loaderOn": True, "isGame": False}
    if game:
        g = Path(game); base = mods_dir(g); cfg = g / "config.toml"
        try: tidy_priority(g, list_mods(base))
        except OSError: pass
        r.update(isGame=any(g.glob("Diva*.exe")), hasMods=base.is_dir(), mods=list_mods(base),
                 loader=(g/"dinput8.dll").is_file() and cfg.is_file(),
                 loaderOn=get_bool(read(cfg), "enabled") if cfg.is_file() else True)
    return r

def toggle(folder, on):
    d = mod_path(folder); cfg = d / "config.toml"
    if not cfg.is_file(): raise Oops("noconfig")
    write(cfg, set_bool(read(cfg), "enabled", on))
    if on: add_to_priority(game_dir(), folder)

# ---------- mod profiles (saved sets of on/off) ----------
def profiles():
    return settings().get("profiles", {})

def save_profile(name):
    p = profiles()
    p[name] = {m["folder"]: m["enabled"] for m in list_mods(mods_dir(game_dir())) if m["ok"]}
    save_settings(profiles=p)

def load_profile(name):
    """Mods that are not in the profile are switched off. Returns ones that are gone."""
    want = profiles()[name]
    here = [m for m in list_mods(mods_dir(game_dir())) if m["ok"]]
    for m in here:
        on = want.get(m["folder"], False)
        if on != m["enabled"]: toggle(m["folder"], on)
    return sorted(f for f, on in want.items() if on and f not in {m["folder"] for m in here})

def delete_profile(name):
    p = profiles(); p.pop(name, None); save_settings(profiles=p)

# ---------- sorting mods by what they are ----------
CATEGORIES = ("song", "module", "ui", "patch", "other")
WORDS = [  # checked in this order, so a "module pack" is a module and not a song pack
    ("patch", r"\b(patch(es)?|fix(es)?|expatch|splitter|thumbnails?|restore(d)?|limit|loader)\b"),
    ("module", r"\b(modules?|costumes?|outfits?|skins?|hoodie|dress|uniform|hair)\b"),
    ("ui", r"\b(ui|hud|theme|font|loading|menu|background|cursor)\b"),
    ("song", r"\b(songs?|pack|pv|cover|vocals?|chart|mix|remix)\b"),
]

def category(folder, names):
    """Goes by the name first. If the name says nothing, looks at which game files are inside."""
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", names)
    words = (words + " " + names).lower().replace("_", " ")
    for kind, pattern in WORDS:
        if re.search(pattern, words): return kind
    if any(folder.glob("rom*/mod_pv_db.txt")): return "song"
    if any(folder.glob("rom*/mod_gm_module_tbl.farc")): return "module"
    return "other"

# ---------- checking mods against each other ----------
def load_order(game, mods):
    """Enabled mods, the one that wins first (the loader's priority list, else A-Z)."""
    on = [m["folder"] for m in mods if m["enabled"]]
    names = priority_list(game)
    return sorted(on, key=lambda f: (names.index(f) if f in names else len(names), f.lower()))

def farc_files(path):
    data = Path(path).read_bytes()
    magic = data[:4]
    if magic not in (b"FArc", b"FArC"): return
    end = 8 + int.from_bytes(data[4:8], "big"); pos = 12
    while pos < end:
        z = data.find(b"\0", pos)
        if z <= pos: return
        pos = z + 1
        count = 3 if magic == b"FArC" else 2
        nums = [int.from_bytes(data[pos + i*4:pos + i*4 + 4], "big") for i in range(count)]
        pos += count * 4
        blob = data[nums[0]:nums[0] + nums[1]]
        if blob[:2] == b"\x1f\x8b": blob = gzip.decompress(blob)
        yield blob

def module_ids(path):
    ids, names = {}, {}
    for blob in farc_files(path):
        for n, key, value in re.findall(r"(?m)^module\.(\d+)\.(id|name)=(.*?)\r?$", blob.decode("utf-8", "replace")):
            (ids if key == "id" else names)[n] = value.strip()
    return {v: names.get(n, v) for n, v in ids.items()}

def song_ids(path):
    found = {}
    for pv, key, value in re.findall(r"(?m)^pv_(\d+)\.(song_name(?:_en)?)=(.*?)\r?$", read(path)):
        if key == "song_name_en" or int(pv) not in found: found[int(pv)] = value
    return found

def game_files(folder):
    """What a mod puts into the game. Files named mod_* are merged by the loader, so they can share."""
    files, songs, modules, broken = {}, {}, {}, []
    for d, _, names in os.walk(folder):
        parts = Path(d).relative_to(folder).parts
        rom = next((i for i, p in enumerate(parts) if p.lower() == "rom" or p.lower().startswith("rom_")), None)
        if rom is None: continue
        for n in names:
            p = Path(d) / n; low = n.lower()
            try:
                if low == "mod_pv_db.txt": songs.update(song_ids(p))
                elif low == "mod_gm_module_tbl.farc": modules.update(module_ids(p))
                elif not low.startswith("mod_"):
                    files["/".join(parts[rom:] + (n,)).lower()] = p
            except (OSError, ValueError, EOFError, zlib.error): broken.append(n)
    return files, songs, modules

def same_file(a, b):
    try: return a.stat().st_size == b.stat().st_size and a.stat().st_size < 30_000_000 and filecmp.cmp(a, b, shallow=False)
    except OSError: return False

def scan(game):
    """Returns (clashes, has_songs). A clash is (kind, winner, loser, examples)."""
    game = Path(game); base = mods_dir(game)
    order = load_order(game, list_mods(base))
    info = {f: game_files(base / f) for f in order}
    out = []
    for i, a in enumerate(order):
        for b in order[i+1:]:
            (fa, sa, ma), (fb, sb, mb) = info[a], info[b]
            songs = sorted(set(sa) & set(sb))
            if songs: out.append(("song", a, b, ["%d: %s / %s" % (k, sa[k], sb[k]) for k in songs]))
            mods_ = sorted(set(ma) & set(mb))
            if mods_: out.append(("module", a, b, ["%s: %s / %s" % (k, ma[k], mb[k]) for k in mods_]))
            files = sorted(k for k in set(fa) & set(fb) if not same_file(fa[k], fb[k]))
            if files: out.append(("file", a, b, files))
    return out, any(v[1] for v in info.values())

def launch_option_ok():
    """Linux: True/False if Steam's settings show the DivaModLoader launch option, None if unknown."""
    seen = None
    for root in steam_roots():
        for cfg in root.glob("userdata/*/config/localconfig.vdf"):
            try: text = read(cfg)
            except OSError: continue
            for m in re.finditer(r'"1761390"\s*\{', text):
                depth, i = 1, m.end()
                while i < len(text) and depth:
                    depth += {"{": 1, "}": -1}.get(text[i], 0); i += 1
                block = text[m.end():i]
                if '"LaunchOptions"' in block or '"Playtime"' in block:
                    if re.search(r'"LaunchOptions"[^\n]*WINEDLLOVERRIDES[^\n]*dinput8', block): return True
                    seen = False
    return seen

# ---------- the game process ----------
def game_running():
    try:
        if WINDOWS:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq DivaMegaMix.exe"], capture_output=True, text=True,
                               errors="replace", creationflags=0x08000000, timeout=10)
            return "divamegamix" in r.stdout.lower()
        for p in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                if b"divamegamix.exe" in p.read_bytes().lower(): return True
            except OSError: pass
    except (OSError, subprocess.TimeoutExpired): pass
    return False

def launch_game(game):
    if WINDOWS: return os.startfile("steam://rungameid/1761390")
    flatpak = shutil.which("flatpak") and (Path.home() / ".var/app/com.valvesoftware.Steam").is_dir() \
        and (".var/app/com.valvesoftware.Steam" in game or not shutil.which("steam"))
    if flatpak: cmd = ["flatpak", "run", "com.valvesoftware.Steam", "-applaunch", "1761390"]
    elif shutil.which("steam"): cmd = ["steam", "-applaunch", "1761390"]
    else: cmd = ["xdg-open", "steam://rungameid/1761390"]
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

# ---------- unpacking ----------
def extractors(archive, dest):
    a, d = str(archive), str(dest)
    for exe in ("bsdtar",):
        if shutil.which(exe): yield [exe, "-xf", a, "-C", d]
    sevens = [shutil.which(x) for x in ("7z", "7zz", "7za")]
    if WINDOWS:
        sevens += [os.path.join(os.environ.get(v, ""), "7-Zip", "7z.exe") for v in ("ProgramFiles", "ProgramFiles(x86)")]
        tar = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tar.exe")
        if os.path.isfile(tar): yield [tar, "-xf", a, "-C", d]
    for exe in sevens:
        if exe and os.path.isfile(exe): yield [exe, "x", "-y", "-o" + d, a]
    if shutil.which("unrar"): yield ["unrar", "x", "-y", "-p-", a, d + os.sep]
    if shutil.which("unar"): yield ["unar", "-q", "-f", "-D", "-o", d, a]

def real_name(name):
    """Zips that don't say how names are stored are usually UTF-8, or Shift-JIS from Japanese PCs."""
    try: raw = name.encode("cp437")
    except UnicodeError: return name
    for encoding in ("utf-8", "cp932"):
        try: return raw.decode(encoding)
        except UnicodeError: pass
    return name

def unpack(archive, dest):
    if zipfile.is_zipfile(archive):
        try:
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    if not info.flag_bits & 0x800: info.filename = real_name(info.filename)
                    z.extract(info, dest)
            return
        except (RuntimeError, NotImplementedError, zipfile.BadZipFile):
            pass  # password or unusual compression: let an outside tool try
    for cmd in extractors(archive, dest):
        shutil.rmtree(dest, ignore_errors=True); dest.mkdir()
        try:
            flags = {"creationflags": 0x08000000} if WINDOWS else {}
            if subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=900, **flags).returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired): pass
    raise Oops("unpack")

def find_mods(root):
    """Return the folders inside an unpacked archive that are actual mods."""
    found = []
    for d, subs, files in os.walk(root):
        lower = [f.lower() for f in files]
        if "config.toml" in lower or any(s.lower() == "rom" or s.lower().startswith("rom_") for s in subs):
            found.append(Path(d)); subs[:] = []
    return found

def install(archive, filename, replace):
    game = game_dir(); base = mods_dir(game)
    if not base.is_dir(): raise Oops("nomods")
    with tempfile.TemporaryDirectory(prefix=".negibox-", dir=str(game)) as tmp:
        out = Path(tmp) / "x"; out.mkdir()
        unpack(archive, out)
        for p in out.rglob("*"):
            if p.is_symlink(): p.unlink()
        # DivaModLoader itself goes beside the game, not into mods
        loader = next(iter(out.rglob("dinput8.dll")), None)
        if loader and (loader.parent / "config.toml").is_file():
            shutil.copy2(loader, game / "dinput8.dll")
            if not (game / "config.toml").exists():
                shutil.copy2(loader.parent / "config.toml", game / "config.toml")
            return {"loader": True}
        mods = find_mods(out)
        if not mods: raise Oops("notmod")
        stem = re.sub(r"\.(zip|7z|rar)$", "", filename, flags=re.I)
        plan = []
        for src in mods:
            name = stem if src == out else src.name
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(". ") or "mod"
            taken, number, first = {d.name.lower() for _, d in plan}, 2, name
            while name.lower() in taken: name, number = "%s (%d)" % (first, number), number + 1
            plan.append((src, base / name))
        clash = [d.name for _, d in plan if d.exists()]
        if clash and not replace: return {"exists": clash}
        for src, dst in plan:
            cfg = src / "config.toml"
            if not cfg.is_file():
                real = next((f for f in src.iterdir() if f.name.lower() == "config.toml"), None)
                if real: real.rename(cfg)
                else: write(cfg, 'enabled = true\nname = %s\ninclude = ["."]\n' % json.dumps(dst.name, ensure_ascii=False))
            if dst.exists():
                old = dst / "config.toml"
                if old.is_file(): write(cfg, set_bool(read(cfg), "enabled", get_bool(read(old), "enabled")))
                park(dst)
            shutil.move(str(src), str(dst))
            add_to_priority(game, dst.name)
        return {"added": [d.name for _, d in plan], "dll": any(any(d.glob("*.dll")) for _, d in plan)}

def park(folder):
    """Removed and replaced mods are kept here instead of being deleted."""
    bin_ = game_dir() / "negibox_removed"; bin_.mkdir(exist_ok=True)
    shutil.move(str(folder), str(bin_ / ("%s (%s-%s)" % (folder.name, time.strftime("%Y%m%d-%H%M%S"), secrets.token_hex(2)))))

# ---------- opening things ----------
def open_thing(target):
    if WINDOWS: os.startfile(target)
    else: subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])

def system_dialog(kind, title, start, idle):
    """Use the desktop's own file window on Linux when there is one. None = not available."""
    if not sys.platform.startswith("linux"): return None
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    for tool in (("kdialog", "zenity") if kde else ("zenity", "kdialog")):
        if not shutil.which(tool): continue
        if tool == "zenity":
            cmd = ["zenity", "--file-selection", "--title=" + title, "--filename=" + start + "/"]
            cmd += ["--directory"] if kind == "folder" else ["--multiple", "--separator=\n", "--file-filter=Mods | *.zip *.7z *.rar *.ZIP *.7Z *.RAR"]
        elif kind == "folder":
            cmd = ["kdialog", "--title", title, "--getexistingdirectory", start]
        else:
            cmd = ["kdialog", "--title", title, "--multiple", "--separate-output", "--getopenfilename", start, "*.zip *.7z *.rar *.ZIP *.7Z *.RAR"]
        with tempfile.TemporaryFile("w+", errors="surrogateescape") as out:
            try: p = subprocess.Popen(cmd, stdout=out, stderr=subprocess.DEVNULL)
            except OSError: continue
            try:
                while p.poll() is None: idle(); time.sleep(0.03)
            except tk.TclError:  # the window was closed
                p.kill(); return []
            out.seek(0)
            if p.returncode in (0, 1): return [x for x in out.read().split("\n") if x]
    return None

# ---------- the window ----------
BG, FG, DIM, BLUE, LINE, BOX = "#000000", "#dfe6ff", "#9aa6c8", "#7fb0ff", "#2a3766", "#0d1020"
HELPERS_EX, HELPERS_TS = "https://gamebanana.com/mods/388083", "https://gamebanana.com/mods/625557"
LINKS = [("GameBanana", "https://gamebanana.com/games/16522"),
         ("DIVA Mod Archive", "https://divamodarchive.com"),
         ("DivaModLoader", "https://github.com/blueskythlikesclouds/DivaModLoader/releases"),
         ("ExPatch", HELPERS_EX), ("Thumbnail Splitter", HELPERS_TS)]
HELPERS = [("ExPatch", "expatch", "https://gamebanana.com/mods/388083"),
           ("Thumbnail Splitter", "thumbnailsplitter", "https://gamebanana.com/mods/625557")]
LAUNCH = 'WINEDLLOVERRIDES="dinput8.dll=n,b" %command%'
EMPTY = {"game": "", "linux": False, "mods": [], "hasMods": False, "loader": False, "loaderOn": True, "isGame": False}
NAMES = {"en": "English", "es": "Español", "ru": "Русский", "ja": "日本語", "zh": "简体中文"}

class App:
    def __init__(self, root):
        self.root = root
        self.lang = settings().get("lang", "en")
        if self.lang not in LANG: self.lang = "en"
        self.busy = False; self.picking = False; self.s = dict(EMPTY); self.running = False; self.starting = 0; self.clashes = []; self.scanned = None; self.asked = ""; self.message = ("", False); self.frame = None
        self.search = tk.StringVar(); self.search.trace_add("write", lambda *a: self.fill_list())
        have = set(tkfont.families())
        want = {"en": ["Verdana", "DejaVu Sans"], "es": ["Verdana", "DejaVu Sans"], "ru": ["Verdana", "DejaVu Sans"], "ja": ["MS UI Gothic", "Meiryo", "Noto Sans CJK JP"],
                "zh": ["Microsoft YaHei", "Noto Sans CJK SC"]}
        self.fonts = {k: next((f for f in v + ["DejaVu Sans", "Noto Sans"] if f in have), "Helvetica") for k, v in want.items()}
        self.pics = {n: tk.PhotoImage(file=str(IMG / (n + ".png"))) for n in ("miku", "rinlen", "icon", "icon-small", "panel-miku", "panel-twins")}
        root.report_callback_exception = lambda kind, e, tb: self.say(self.error(e), True)
        root.title("Negi Box"); root.configure(bg=BG); root.minsize(820, 600)
        root.geometry("1120x%d" % min(850, root.winfo_screenheight() - 80))
        root.iconphoto(True, self.pics["icon"])
        if WINDOWS:
            try: root.iconbitmap(str(HERE / "icon.ico"))
            except tk.TclError: pass
        self.size = None
        root.bind("<Configure>", self.resized)
        root.bind("<FocusIn>", lambda e: e.widget is root and not self.busy and self.refresh())
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"): root.bind_all(ev, self.wheel)
        self.build(); self.refresh(); self.watch()
        root.after(400, self.offer_folder)

    def t(self, key, **kw):
        text = LANG[self.lang].get(key) or LANG["en"].get(key, key)
        for k, v in kw.items(): text = text.replace("{%s}" % k, str(v))
        return text

    def font(self, size=14, *style):
        return (self.fonts[self.lang], -size) + style

    # small widget helpers
    def label(self, parent, text="", size=14, color=FG, style=(), **kw):
        return tk.Label(parent, text=text, bg=BG, fg=color, font=self.font(size, *style), **kw)

    def button(self, parent, text, command, bg=BOX, fg=FG, edge="#44558c", size=14, padx=10, **kw):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg, font=self.font(size),
                         activebackground="#1b2550" if bg in (BOX, BG) else "#a9caff" if fg == BG else "#3a69e0",
                         activeforeground=BG if fg == BG else "#ffffff", relief="flat", bd=0, highlightthickness=1,
                         highlightbackground=bg, highlightcolor="#ffffff", padx=padx, pady=3, cursor="hand2", **kw)

    def entry(self, parent, var=None, **kw):
        return tk.Entry(parent, textvariable=var, bg=BOX, fg=FG, insertbackground=FG, relief="flat", font=self.font(),
                        highlightthickness=1, highlightbackground=BOX, highlightcolor=BLUE, **kw)

    def picture(self, parent, name):
        return tk.Label(parent, image=self.pics[name], bg=BG, bd=0)

    def heading(self, parent, text):
        self.label(parent, text, 13, BLUE, ("bold",), anchor="w").pack(fill="x", pady=(10, 0))

    def build(self):
        if self.frame: self.frame.destroy()
        self.listed = None
        f = self.frame = tk.Frame(self.root, bg=BG); f.pack(fill="both", expand=True, padx=16)
        head = tk.Frame(f, bg=BG); head.pack(fill="x", pady=(10, 4))
        tk.Label(head, image=self.pics["icon-small"], bg=BG).pack(side="left", padx=(0, 10))
        names = tk.Frame(head, bg=BG); names.pack(side="left")
        tk.Label(names, text="Negi Box ☆", bg=BG, fg=BLUE, font=("DejaVu Sans" if not WINDOWS else "Trebuchet MS", -30, "bold italic")).pack(anchor="w")
        self.label(names, self.t("sub") + " · made by Sylvie4Faith/ELFH", 12, DIM).pack(anchor="w")
        pick = tk.StringVar(value=NAMES[self.lang])
        menu = tk.OptionMenu(head, pick, *NAMES.values(), command=self.set_lang)
        menu.configure(bg=BOX, fg=FG, activebackground="#1b2550", activeforeground="#ffffff", relief="flat",
                       highlightthickness=0, font=self.font(13))
        menu["menu"].configure(bd=0, activeborderwidth=0, bg=BOX, fg=FG, font=self.font(13))
        menu.pack(side="right")

        self.label(f, "Negi Box " + VERSION + " · Sylvie4Faith/ELFH · " + self.t("fan"), 11, "#6f7a9e").pack(side="bottom", pady=(0, 6))
        cols = tk.Frame(f, bg=BG); cols.pack(fill="both", expand=True, pady=6)

        side = tk.Frame(cols, bg=BG, width=220); side.pack(side="left", fill="y", padx=(0, 18)); side.pack_propagate(False)
        self.picture(side, "panel-miku").pack()
        self.heading(side, self.t("folder"))
        self.path = self.label(side, size=12, anchor="w", justify="left", wraplength=216); self.path.pack(fill="x")
        self.button(side, self.t("change"), self.change_folder, size=13).pack(anchor="w", pady=3)
        self.loader = self.label(side, size=12, color=DIM, anchor="w", justify="left", wraplength=216); self.loader.pack(fill="x")
        self.heading(side, self.t("get"))
        for name, url in LINKS:
            l = self.label(side, "♪ " + name, 13, "#8cc4ff", ("underline",), anchor="w", cursor="hand2"); l.pack(fill="x")
            l.bind("<Button-1>", lambda e, u=url: webbrowser.open(u))
        if sys.platform.startswith("linux"):
            self.heading(side, self.t("linux"))
            self.label(side, self.t("linuxHelp"), 11, DIM, anchor="w", justify="left", wraplength=216).pack(fill="x")
            self.button(side, self.t("copy"), self.copy, size=13).pack(anchor="w", pady=3)
        self.twins = self.picture(side, "panel-twins")

        self.art = tk.Frame(cols, bg=BG, width=170)
        for n in ("miku", "rinlen"): tk.Label(self.art, image=self.pics[n], bg=BG, bd=0).pack(pady=(0, 10))

        main = self.main = tk.Frame(cols, bg=BG); main.pack(side="left", fill="both", expand=True)
        bar = tk.Frame(main, bg=BG); bar.pack(fill="x")
        self.add_b = self.button(bar, self.t("add"), self.add, bg="#2b55c4", fg="#ffffff", edge=BLUE, padx=18); self.add_b.pack(side="left")
        self.play_b = self.button(bar, self.t("play"), self.play); self.play_b.pack(side="left", padx=8, fill="y")
        self.open_b = self.button(bar, self.t("open"), self.open_mods); self.open_b.pack(side="left", fill="y")
        self.check_b = self.button(bar, self.t("check"), self.report); self.check_b.pack(side="left", padx=8, fill="y")
        self.status = self.label(main, size=13, color=DIM, anchor="w"); self.status.pack(fill="x", pady=(6, 0))
        self.msg = self.label(main, color="#ffe08a", size=13, anchor="w", justify="left"); self.msg.pack(fill="x", pady=4)
        self.msg.bind("<Configure>", lambda e: self.msg.configure(wraplength=e.width - 8))
        prof = tk.Frame(main, bg=BG); prof.pack(fill="x", pady=(0, 6))
        self.label(prof, self.t("profile"), 13, DIM).pack(side="left", padx=(0, 6))
        self.prof = tk.StringVar(value=self.t("noprof"))
        self.prof_menu = tk.OptionMenu(prof, self.prof, "")
        self.prof_menu.configure(bg=BOX, fg=FG, activebackground="#1b2550", activeforeground="#ffffff", relief="flat",
                                 highlightthickness=0, font=self.font(13), width=18)
        self.prof_menu["menu"].configure(bd=0, activeborderwidth=0, bg=BOX, fg=FG, font=self.font(13))
        self.prof_menu.pack(side="left")
        self.save_b = self.button(prof, self.t("saveprof"), self.save_prof, size=13); self.save_b.pack(side="left", padx=6)
        self.del_b = self.button(prof, self.t("delprof"), self.del_prof, size=13); self.del_b.pack(side="left")
        tools = tk.Frame(main, bg=BG); tools.pack(fill="x")
        self.label(tools, self.t("search"), 13, DIM).pack(side="left", padx=(0, 6))
        self.alloff_b = self.button(tools, self.t("alloff"), lambda: self.all(False), size=13); self.alloff_b.pack(side="right")
        self.allon_b = self.button(tools, self.t("allon"), lambda: self.all(True), size=13); self.allon_b.pack(side="right", padx=6)
        self.count = self.label(tools, size=12, color=DIM); self.count.pack(side="right", padx=6)
        self.entry(tools, self.search, width=8).pack(side="left", fill="x", expand=True)
        self.label(main, self.t("hint"), 12, DIM, anchor="w", justify="left", name="hint").pack(side="bottom", fill="x")
        hint = main.nametowidget("hint"); hint.bind("<Configure>", lambda e: hint.configure(wraplength=e.width - 8))
        box = tk.Frame(main, bg=BG); box.pack(fill="both", expand=True)
        self.scroll = bar = tk.Scrollbar(box, highlightthickness=0, bg=BOX, troughcolor=BG, activebackground="#1b2550", relief="flat", bd=0, width=12)
        self.canvas = tk.Canvas(box, bg=BG, highlightthickness=0, yscrollcommand=bar.set)
        bar.configure(command=self.canvas.yview); self.canvas.pack(side="left", fill="both", expand=True)
        def scrolled(lo, hi):
            bar.set(lo, hi)
            if float(lo) <= 0 and float(hi) >= 1: bar.pack_forget()
            elif not bar.winfo_ismapped(): bar.pack(side="right", fill="y", before=self.canvas)
        self.canvas.configure(yscrollcommand=scrolled)
        self.list = tk.Frame(self.canvas, bg=BG)
        item = self.canvas.create_window(0, 0, window=self.list, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(item, width=e.width))
        self.list.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=(0, 0, e.width, e.height)))
        self.say(*self.message)
        self.size = None; self.root.after_idle(self.resized)

    def resized(self, e=None):
        if e is not None and e.widget is not self.root: return
        size = (self.root.winfo_width() >= 1000, self.root.winfo_height() >= 830)
        if size == self.size: return
        self.size = size
        self.art.pack_forget(); self.twins.pack_forget()
        if size[0]: self.art.pack(side="right", fill="y", padx=(18, 0), before=self.main)
        if size[1]: self.twins.pack(side="bottom")

    def wheel(self, e):
        if str(e.widget).startswith(str(self.canvas)) and self.list.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-2 if (e.num == 4 or e.delta > 0) else 2, "units")

    def say(self, text, bad=False):
        self.message = (text, bad); self.msg.configure(text=text, fg="#ff9aa8" if bad else "#ffe08a")

    def error(self, e):
        if isinstance(e, Oops): return self.t(e.code) + (" " + e.detail if e.detail else "")
        if isinstance(e, PermissionError): return self.t("locked")
        return "%s %s" % (self.t("other"), e)

    def do(self, fn, *args):
        try: fn(*args)
        except Exception as e: self.say(self.error(e), True)
        self.refresh()

    def refresh(self):
        try: self.s = state()
        except Exception as e:
            self.say(self.error(e), True); self.s = dict(EMPTY)
        s = self.s
        self.path.configure(text=s["game"] or self.t("nogame"))
        self.loader.configure(text="" if not s["game"] else self.t("notgame") if not s["isGame"] else self.t("noloader") if not s["loader"]
                              else self.t("loaderOff") if not s["loaderOn"] else self.t("loaderOk"))
        for b in (self.add_b, self.open_b, self.allon_b, self.alloff_b):
            b.configure(state="normal" if s["game"] and not self.busy else "disabled")
        self.fill_list(); self.fill_profiles(); self.show_game(); self.start_scan()
        self.check_b.configure(state="normal" if s["game"] and not self.busy else "disabled")

    def fill_profiles(self):
        saved = profiles(); now = {m["folder"]: m["enabled"] for m in self.s["mods"] if m["ok"]}
        match = [n for n, p in saved.items() if p == now]
        if self.prof.get() not in match:
            self.prof.set(match[0] if match else self.t("noprof"))
        menu = self.prof_menu["menu"]; menu.delete(0, "end")
        for n in sorted(saved, key=str.lower):
            menu.add_command(label=n, command=lambda n=n: self.use_prof(n))
        ready = bool(self.s["game"]) and not self.busy
        self.prof_menu.configure(state="normal" if ready and saved else "disabled")
        self.save_b.configure(state="normal" if ready and now else "disabled")
        self.del_b.configure(state="normal" if ready and self.prof.get() in saved else "disabled")

    def use_prof(self, name):
        try:
            gone = load_profile(name)
            self.prof.set(name)
            self.say(self.t("applied", n=name) + ("\n" + self.t("missing", n=", ".join(gone)) if gone else ""))
        except Exception as e: self.say(self.error(e), True)
        self.refresh()

    def save_prof(self):
        old = self.prof.get() if self.prof.get() in profiles() else ""
        name = self.ask(self.t("nameit"), old or None, True)
        if not name: return
        if name in profiles() and not self.ask(self.t("askOver", n=name)): return
        try: save_profile(name)
        except Exception as e: return self.say(self.error(e), True)
        self.prof.set(name); self.say(self.t("saved", n=name)); self.refresh()

    def del_prof(self):
        name = self.prof.get()
        if self.ask(self.t("askDelProf", n=name)): self.do(delete_profile, name)

    def fill_list(self):
        mods = self.s["mods"]; q = self.search.get().lower()
        self.count.configure(text=self.t("count", on=sum(m["enabled"] for m in mods), all=len(mods)))
        shown = [m for m in mods if q in (m["name"] + " " + m["folder"] + " " + m["author"]).lower()]
        now = repr((self.s["game"], shown, self.clashes, self.busy))
        if now == self.listed: return
        self.listed = now
        place = self.canvas.yview()[0]
        for w in self.list.winfo_children(): w.destroy()
        if not shown:
            self.label(self.list, self.t("nogame" if not self.s["game"] else "nomatch" if mods else "empty"), 13, DIM, wraplength=380).pack(pady=30)
        shown.sort(key=lambda m: (CATEGORIES.index(m["kind"]), m["name"].lower()))
        last = None
        for m in shown:
            if m["kind"] != last:
                last = m["kind"]
                self.label(self.list, self.t("cat_" + last), 13, BLUE, ("bold",), anchor="w").pack(fill="x", pady=(10, 0))
            row = tk.Frame(self.list, bg=BG); row.pack(fill="x", pady=6)
            on = m["enabled"]
            b = self.button(row, self.t("on" if on else "off"), lambda m=m: self.do(toggle, m["folder"], not m["enabled"]),
                            bg=BLUE if on else BOX, fg=BG if on else FG, edge=BLUE if on else "#44558c", width=4)
            if not m["ok"] or self.busy: b.configure(state="disabled")
            b.pack(side="left", padx=(2, 12))
            d = self.button(row, self.t("remove"), lambda m=m: self.remove(m), bg=BG, fg="#8791b5", edge=BG, size=13)
            if self.busy: d.configure(state="disabled")
            d.pack(side="right", padx=4)
            info = tk.Frame(row, bg=BG); info.pack(side="left", fill="x", expand=True)
            extra = [m["version"] and "v" + re.sub("^[vV]", "", m["version"]), m["author"] and self.t("by") + " " + m["author"],
                     m["dll"] and ".dll", not m["ok"] and self.t("noconfig")]
            for text, size, color, style in ((m["name"], 14, FG if on else DIM, ("bold",)), (" · ".join(x for x in extra if x), 12, DIM, ())):
                if not text: continue
                l = self.label(info, text, size, color, style, anchor="w", justify="left"); l.pack(fill="x")
                l.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width - 6))
            others = sorted({b if a == m["folder"] else a for _, a, b, _ in self.clashes if m["folder"] in (a, b)})
            if others:
                l = self.label(info, "⚠ " + self.t("clashWith", n=", ".join(others)), 12, "#ffd27a", anchor="w", justify="left"); l.pack(fill="x")
                l.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width - 6))
        self.list.update_idletasks()
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), self.list.winfo_reqheight()))
        self.canvas.yview_moveto(place)

    def ask(self, text, start=None, typing=False):
        win = tk.Toplevel(self.root, bg="#121730", highlightthickness=0)
        win.title("Negi Box"); win.transient(self.root); win.resizable(False, False)
        answer = tk.BooleanVar(value=False)
        tk.Label(win, text=text, bg="#121730", fg=FG, font=self.font(), wraplength=420, justify="left").pack(padx=24, pady=18)
        name = tk.StringVar(value=start or ""); got = []
        if typing:
            box = self.entry(win, name, width=30); box.pack(padx=24, pady=(0, 14))
        row = tk.Frame(win, bg="#121730"); row.pack(anchor="e", padx=16, pady=(0, 14))
        def end(v):
            if v: got.append(name.get().strip()[:40])
            answer.set(v); win.destroy()
        self.button(row, self.t("cancel" if typing else "no"), lambda: end(False), width=8).pack(side="left", padx=6)
        self.button(row, self.t("ok" if typing else "yes"), lambda: end(True), width=8).pack(side="left")
        win.bind("<Escape>", lambda e: end(False))
        win.update_idletasks()
        win.geometry("+%d+%d" % (self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2,
                                 self.root.winfo_rooty() + 180))
        win.wait_visibility(); win.grab_set(); win.focus_set()
        if typing:
            box.focus_set(); win.bind("<Return>", lambda e: end(True))
        self.root.wait_window(win)
        if typing: return got[0] if got else ""
        return answer.get()

    # the game
    def show_game(self):
        if self.running: text, state, status = "running", "disabled", "runningMsg"
        elif self.starting: text, state, status = "starting", "disabled", "startingMsg"
        else: text, state, status = "play", "normal", ""
        self.play_b.configure(text=self.t(text), state=state if self.s["game"] else "disabled")
        self.status.configure(text=("● " + self.t(status)) if status else "", fg="#8fe3a0" if self.running else DIM)

    def watch(self):
        """Looks every few seconds whether the game is open, without freezing the window."""
        result = queue.Queue()
        threading.Thread(target=lambda: result.put(game_running()), daemon=True).start()
        def check():
            if result.empty(): return self.root.after(200, check)
            now = result.get(); was = self.running; self.running = now
            if now: self.starting = 0
            elif self.starting and time.time() - self.starting > 120:
                self.starting = 0; self.say(self.t("nostart"), True)
            if was and not now: self.say("")
            self.show_game(); self.root.after(3000, self.watch)
        check()

    def play(self):
        try:
            launch_game(self.s["game"]); self.starting = time.time(); self.say("")
        except Exception as e: self.say(self.error(e), True)
        self.show_game()

    # conflicts
    def start_scan(self):
        s = self.s
        if not s["game"]: return
        key = (s["game"], tuple((m["folder"], m["enabled"]) for m in s["mods"]))
        if key == self.scanned: return
        self.scanned = key; result = queue.Queue()
        def work():
            try: result.put(scan(s["game"]))
            except Exception as e: result.put(e)
        threading.Thread(target=work, daemon=True).start()
        def check():
            if key != self.scanned: return
            if result.empty(): return self.root.after(200, check)
            r = result.get()
            self.clashes = [] if isinstance(r, Exception) else r[0]
            self.fill_list()
        check()

    def report(self):
        self.root.configure(cursor="watch"); self.root.update_idletasks()
        try: clashes, songs = scan(self.s["game"])
        except Exception as e: return self.say(self.error(e), True)
        finally: self.root.configure(cursor="")
        s = self.s; lines = []; need = []
        if not s["loader"]: lines.append(self.t("noloader"))
        elif not s["loaderOn"]: lines.append(self.t("loaderOff"))
        if s["linux"]:
            ok = launch_option_ok()
            if ok is False: lines.append(self.t("noLaunch") + "\n" + LAUNCH)
        if songs:
            have = " ".join(re.sub(r"[^a-z]", "", (m["folder"] + m["name"]).lower()) for m in s["mods"] if m["enabled"])
            need = [(n, u) for n, k, u in HELPERS if k not in have]
            if need: lines.append(self.t("needs") + "".join("\n  %s: %s" % x for x in need))
        for kind, a, b, items in clashes:
            more = "\n  ... +%d" % (len(items) - 6) if len(items) > 6 else ""
            lines.append(self.t("clash_" + kind, a=a, b=b) + "".join("\n  " + x for x in items[:6]) + more)
        if not lines: lines = [self.t("allGood")]
        lines.append(self.t("checkNote"))
        win = tk.Toplevel(self.root, bg="#121730"); win.title(self.t("check")); win.transient(self.root)
        win.geometry("640x440+%d+%d" % (self.root.winfo_rootx() + max(0, (self.root.winfo_width() - 640) // 2), self.root.winfo_rooty() + 120))
        win.bind("<Escape>", lambda e: win.destroy()); win.focus_set()
        self.button(win, self.t("ok"), win.destroy, width=8).pack(side="bottom", pady=10)
        if need:
            row = tk.Frame(win, bg="#121730"); row.pack(side="bottom")
            for name, url in need:
                self.button(row, self.t("getHelper", n=name), lambda u=url: webbrowser.open(u), bg="#2b55c4", fg="#ffffff").pack(side="left", padx=5)
        text = tk.Text(win, bg="#121730", fg=FG, font=self.font(13), wrap="word", bd=0, highlightthickness=0, padx=16, pady=14)
        text.insert("1.0", "\n\n".join(lines)); text.configure(state="disabled"); text.pack(fill="both", expand=True)

    # actions
    def set_lang(self, name):
        self.lang = next(k for k, v in NAMES.items() if v == name)
        save_settings(lang=self.lang); self.message = ("", False)
        self.root.after_idle(lambda: (self.build(), self.refresh()))

    def offer_folder(self):
        s = self.s
        if s["game"] and s["isGame"] and not s["hasMods"] and self.asked != s["game"]:
            self.asked = s["game"]
            if self.ask(self.t("askMods")): self.do(lambda: mods_dir(game_dir()).mkdir(exist_ok=True))

    def pick(self, kind, start):
        title = self.t("pick" if kind == "folder" else "add").lstrip("+ ")
        self.picking = True
        try: got = system_dialog(kind, title, start, self.root.update)
        finally: self.picking = False
        if got is not None: return got
        if kind == "folder":
            p = filedialog.askdirectory(parent=self.root, title=title, initialdir=start)
            return [p] if p else []
        return list(self.root.tk.splitlist(filedialog.askopenfilenames(parent=self.root, title=title, initialdir=start,
                    filetypes=[("Mods", "*.zip *.7z *.rar *.ZIP *.7Z *.RAR"), ("*", "*")])))

    def change_folder(self):
        if self.picking or self.busy: return
        got = self.pick("folder", self.s["game"] or str(Path.home()))
        if got and Path(got[0]).is_dir():
            save_settings(game=str(Path(got[0]).resolve())); self.asked = ""; self.say(""); self.refresh(); self.offer_folder()

    def add(self):
        if self.picking or self.busy: return
        if not self.s["hasMods"]:
            if not self.ask(self.t("askMods")): return self.say(self.t("nomods"), True)
            self.do(lambda: mods_dir(game_dir()).mkdir(exist_ok=True))
        start = settings().get("lastdir") or str(Path.home() / "Downloads")
        if not Path(start).is_dir(): start = str(Path.home())
        files = self.pick("files", start)
        if files:
            save_settings(lastdir=str(Path(files[0]).parent))
            self.busy = True; self.refresh(); self.next_file(files, [], False)

    def next_file(self, files, notes, bad, replace=False):
        """Unpack one file in the background so the window stays responsive."""
        if not files:
            self.busy = False; self.say("\n".join(notes), bad); return self.refresh()
        path = Path(files[0]); result = queue.Queue()
        self.say(self.t("working", n=path.name))
        def work():
            try: result.put(install(path, path.name, replace))
            except Exception as e: result.put(e)
        threading.Thread(target=work, daemon=True).start()
        def check():
            if result.empty(): return self.root.after(100, check)
            r = result.get(); failed = bad
            if isinstance(r, Exception):
                notes.append(path.name + ": " + self.error(r)); failed = True
            elif "exists" in r:
                if self.ask(self.t("askReplace", n=", ".join(r["exists"]))):
                    return self.next_file(files, notes, bad, True)
            else:
                if r.get("loader"): notes.append(self.t("loaderDone"))
                if r.get("added"): notes.append(self.t("added", n=", ".join(r["added"])))
                if r.get("dll"): notes.append(self.t("dll"))
            self.next_file(files[1:], notes, failed)
        check()

    def all(self, on):
        def run():
            failed = None
            for m in list_mods(mods_dir(game_dir())):
                if not m["ok"]: continue
                try: toggle(m["folder"], on)
                except OSError as e: failed = e
            if failed: raise failed
        self.do(run)

    def remove(self, m):
        if self.ask(self.t("askRemove", n=m["name"])): self.do(lambda: park(mod_path(m["folder"])))

    def open_mods(self):
        g = game_dir(); self.do(open_thing, str(mods_dir(g) if mods_dir(g).is_dir() else g))

    def copy(self):
        self.root.clipboard_clear(); self.root.clipboard_append(LAUNCH); self.say(self.t("copied") + "  " + LAUNCH)

def main():
    root = tk.Tk(className="NegiBox")
    if os.environ.get("APPDIR"):
        # AppImage: Tk is loaded now, so don't hand our private paths to Steam, file pickers and the browser
        for k in ("TCL_LIBRARY", "TK_LIBRARY", "TKPATH", "SSL_CERT_FILE"): os.environ.pop(k, None)
    App(root)
    root.mainloop()

if __name__ == "__main__":
    main()
