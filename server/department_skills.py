"""Kỹ năng đi lên: kỹ năng một người làm ra vào bộ não của phòng, kỹ năng của phòng vào bộ não của trường.

Chỉ kỹ năng đi, không có ghi chú, trí nhớ hay cuộc trò chuyện nào đi theo. Mỗi chặng có một cách đi (`up`):
- "auto": đi ngay khi kỹ năng có mặt hoặc đổi. Mặc định cho chặng cá nhân lên phòng.
- "review": một bản sao nằm chờ, người phụ trách nơi nhận đọc rồi mới cho vào. Mặc định cho chặng phòng lên trường, vì AI
  của quản trị chạy với toàn quyền trên máy và sẽ làm theo mọi kỹ năng nằm trong bộ não trường.
- "off": không đi.

Quy tắc:
- Kỹ năng có sẵn của phần mềm và kỹ năng đang tắt không đi. Xoá ở nơi gửi không xoá ở nơi nhận.
- Không bao giờ tự ghi đè thứ mình không gửi: nơi nhận đã có kỹ năng cùng tên của người khác, hoặc bản đã gửi vừa được sửa
  ở nơi nhận, thì bản mới nằm chờ dù đang ở chế độ "auto". Người duyệt chọn thay bản cũ hay giữ cả hai.
- Bản chờ là một bản sao riêng. Thứ được cho vào đúng là thứ người duyệt đã đọc, nơi gửi có sửa sau đó cũng không lọt vào.
- Liên kết (symlink) trong thư mục kỹ năng bị bỏ qua, kỹ năng quá lớn thì không đi và được ghi lý do.

Trạng thái ở STATE_DIR/.departments-skills.json, bản chờ ở STATE_DIR/skill-inbox/<mã>/."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

import departments as dep
import localefmt

MAX_FILES, MAX_BYTES = 200, 5 * 1024 * 1024
SETTLE_S = 45.0                      # a skill still being written in a chat is left alone this long
SWEEP_S = 60.0
FULL_S = 1800.0                      # every department once in a while, for skills made outside a chat
WAITING_MAX = 500

_lock = threading.RLock()
_touch: dict = {}                    # person -> when it last asked something
_thread = None
_full_at = 0.0


def _path() -> Path:
    return dep._state_dir() / ".departments-skills.json"


def _inbox() -> Path:
    return dep._state_dir() / "skill-inbox"


def _read() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(d.get("sent"), dict) and isinstance(d.get("waiting"), dict):
            return d
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as e:
        print(f"[skills] cannot read the record, starting a new one: {type(e).__name__}: {e}", file=sys.stderr)
    return {"sent": {}, "waiting": {}}


def _write(d: dict) -> None:
    dep._replace(_path(), d, sync=True)


# ---- one skill folder -------------------------------------------------------------------------------------------------

def _files(folder: Path) -> list:
    """The plain files of a skill, [(relative path, path)] in order. Raises ValueError when it is too large to travel."""
    out, size = [], 0
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not (Path(root) / x).is_symlink())
        for n in sorted(names):
            p = Path(root) / n
            if n.startswith(".") or p.is_symlink() or not p.is_file():
                continue
            size += p.stat().st_size
            out.append((p.relative_to(folder).as_posix(), p))
            if len(out) > MAX_FILES or size > MAX_BYTES:
                raise ValueError("too large")
    return out


def _hash(folder: Path) -> str:
    h = hashlib.sha256()
    for rel, p in _files(folder):
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def _copy(src: Path, dst: Path) -> None:
    """Put `src` in place of `dst` whole: copied beside it, then renamed over it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{secrets.token_hex(4)}")
    try:
        for rel, p in _files(src):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, tmp / rel)
        if dst.is_dir():
            shutil.rmtree(dst)
        os.replace(tmp, dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _own_skills(root: Path) -> list:
    """The skills made in this brain and switched on, by folder name."""
    import skill_router
    import system_sync
    base = root / "skills"
    try:
        return sorted(p.name for p in base.iterdir()
                      if p.is_dir() and not p.is_symlink() and skill_router.valid_slug(p.name)
                      and (p / "SKILL.md").is_file() and not system_sync.is_system_skill(p.name)
                      and not (base / ".disabled" / p.name).exists())
    except OSError:
        return []


def _where(root: Path, slug: str):
    """The folder a skill of that name already has in a brain, switched on or off, else None."""
    for p in (root / "skills" / slug, root / "skills" / ".disabled" / slug):
        if p.is_dir():
            return p
    return None


def _mirror(root: Path) -> None:
    import system_sync
    system_sync.mirror_skills(root)


def _meta(folder: Path) -> tuple:
    import skill_router
    try:
        meta, _ = skill_router.read_frontmatter_only(folder / "SKILL.md")
    except Exception:  # noqa: BLE001 - a broken head still travels under its folder name
        meta = {}
    return str(meta.get("name") or folder.name)[:80], str(meta.get("description") or "")[:300]


# ---- one step up ------------------------------------------------------------------------------------------------------

def _climb(d, src: Path, dst: Path, up: str, to: str, by: str) -> int:
    """Send what is new in `src` to `dst`. `to`: whose decision it is, a department id or "" for the school. Returns how
    many things changed."""
    changed = 0
    if up == "off" or not src.is_dir() or not dst.is_dir() or src == dst:
        return 0
    for slug in _own_skills(src):
        key = f"{src.name}|{slug}"
        rec = d["sent"].get(key) or {}
        folder = src / "skills" / slug
        try:
            now = _hash(folder)
        except ValueError:
            if rec.get("why") != "large":
                d["sent"][key] = {**rec, "why": "large", "to": to, "by": by, "at": round(time.time())}
                changed += 1
            continue
        except OSError:
            continue
        if rec.get("hash") == now and rec.get("to") == to:
            continue                                     # sent, waiting or refused already, as it is now
        name = rec.get("as") or slug if rec.get("to") == to else slug
        there = _where(dst, name)
        try:
            have = _hash(there) if there else ""
        except (OSError, ValueError):
            have = "?"
        fresh = {"hash": now, "to": to, "by": by, "at": round(time.time()), "as": name, "out": rec.get("out", ""), "why": ""}
        if have == now:
            d["sent"][key] = {**fresh, "out": now, "state": "sent"}
        elif up == "auto" and (not there or have == rec.get("out")):
            _copy(folder, there or dst / "skills" / name)
            _mirror(dst)
            d["sent"][key] = {**fresh, "out": now, "state": "sent"}
        else:
            for old in [i for i, w in d["waiting"].items() if w["key"] == key]:       # only the newest version waits
                _drop_waiting(d, old)
            if len(d["waiting"]) >= WAITING_MAX:
                continue
            wid = secrets.token_hex(8)
            _copy(folder, _inbox() / wid)
            title, about = _meta(_inbox() / wid)
            d["waiting"][wid] = {"key": key, "to": to, "by": by, "slug": slug, "as": name, "hash": now, "name": title,
                                 "about": about, "at": round(time.time()), "clash": bool(there), "dst": dst.name}
            d["sent"][key] = {**fresh, "state": "waiting"}
        changed += 1
    return changed


def _drop_waiting(d, wid) -> None:
    d["waiting"].pop(wid, None)
    if re.fullmatch(r"[0-9a-f]{16}", str(wid)):
        shutil.rmtree(_inbox() / wid, ignore_errors=True)


def school_root() -> Path:
    """The brain that gathers what departments send up: the one the owner picked, else the install's own."""
    name = dep._load()["school"]["brain"]
    if name:
        return dep._brains_dir() / name
    import main
    return Path(main._default_brain_dir())


def climb_person(uid) -> int:
    import own_sub_brain
    r = dep.rights_of(uid)
    if not r:
        return 0
    up = dep._load()["departments"][r["dept"]]["up"]
    n = 0
    with _lock:
        d = _read()
        for own in own_sub_brain.find(uid):
            n += _climb(d, Path(own["path"]), dep._brains_dir() / r["brain"], up, r["dept"], uid)
        if n:
            _write(d)
    return n


def climb_department(did) -> int:
    data = dep._load()
    one = data["departments"].get(did)
    if not one:
        return 0
    with _lock:
        d = _read()
        n = _climb(d, dep._brains_dir() / one["brain"], school_root(), data["school"]["up"], "", did)
        if n:
            _write(d)
    return n


# ---- the person who decides -------------------------------------------------------------------------------------------

def _mine(actor, w) -> bool:
    mine = dep.scope(actor)
    return w["to"] == mine if mine else w["to"] == ""


def _by_name(w) -> str:
    if w["to"] == "":
        return (dep._load()["departments"].get(w["by"]) or {}).get("name") or w["by"]
    import accounts
    return (accounts.get(w["by"]) or {}).get("name") or w["by"]


def waiting(actor) -> list:
    """What waits for this person: for the owner what departments send to the school, for a head what its people send."""
    with _lock:
        d = _read()
    return sorted(({"id": i, "name": w["name"], "about": w["about"], "from": _by_name(w), "at": w["at"], "clash": w["clash"],
                    "slug": w["as"]} for i, w in d["waiting"].items() if _mine(actor, w)), key=lambda x: -x["at"])


def _one(actor, d, wid) -> dict:
    w = d["waiting"].get(str(wid or ""))
    if not w or not _mine(actor, w):
        raise dep.DepartmentError("unknown", "Kỹ năng này không còn chờ duyệt.", "This skill is not waiting any more.")
    return w


def look(actor, wid) -> dict:
    """What the reviewer reads before deciding: the instructions, and every other file by name with its text."""
    with _lock:
        w = _one(actor, _read(), wid)
        folder = _inbox() / wid
        files = []
        for rel, p in _files(folder):
            data = p.read_bytes()
            text = "" if b"\0" in data[:4096] else data[:60000].decode("utf-8", errors="replace")
            files.append({"path": rel, "size": len(data), "text": text, "cut": len(data) > 60000})
    files.sort(key=lambda f: (f["path"] != "SKILL.md", f["path"]))
    return {"id": wid, "name": w["name"], "from": _by_name(w), "clash": w["clash"], "slug": w["as"], "files": files}


def decide(actor, wid, how) -> None:
    """`how`: "accept" (in place of the one there when names clash), "keep_both" (beside it, under another name) or
    "refuse"."""
    if how not in ("accept", "keep_both", "refuse"):
        raise dep.DepartmentError("bad_action", "Không có lệnh này.", "No such command.")
    with _lock:
        d = _read()
        w = _one(actor, d, wid)
        rec = d["sent"].setdefault(w["key"], {})
        if how == "refuse":
            rec["state"] = "refused"
        else:
            dst = dep._brains_dir() / w["dst"] if w["to"] else school_root()
            if w["to"] and dst.name != (dep._load()["departments"].get(w["to"]) or {}).get("brain"):
                raise dep.DepartmentError("unknown", "Kỹ năng này không còn chờ duyệt.", "This skill is not waiting any more.")
            name = w["as"]
            if how == "keep_both":
                n = 2
                while _where(dst, f"{w['slug'][:50]}-{n}"):
                    n += 1
                name = f"{w['slug'][:50]}-{n}"
            _copy(_inbox() / wid, _where(dst, name) or dst / "skills" / name)
            _mirror(dst)
            rec.update({"state": "sent", "as": name, "out": w["hash"], "to": w["to"], "hash": rec.get("hash") or w["hash"]})
        _drop_waiting(d, wid)
        _write(d)


def of_person(uid) -> list:
    """The skills a person made and where each one is on its way up."""
    import own_sub_brain
    with _lock:
        d = _read()
    out = []
    for own in own_sub_brain.find(uid):
        root = Path(own["path"])
        for slug in _own_skills(root):
            rec = d["sent"].get(f"{root.name}|{slug}") or {}
            out.append({"name": _meta(root / "skills" / slug)[0], "state": rec.get("why") or rec.get("state") or "new"})
    return out


def of_department(did) -> list:
    one = dep._load()["departments"].get(did)
    if not one:
        return []
    with _lock:
        d = _read()
    root = dep._brains_dir() / one["brain"]
    names = {(v.get("as"), v.get("to")): v.get("by") for v in d["sent"].values() if v.get("state") == "sent"}
    out = []
    for slug in _own_skills(root):
        rec = d["sent"].get(f"{root.name}|{slug}") or {}
        uid = names.get((slug, did))
        out.append({"name": _meta(root / "skills" / slug)[0], "state": rec.get("why") or rec.get("state") or "new",
                    "from": _by_name({"to": did, "by": uid}) if uid else ""})
    return out


# ---- when -------------------------------------------------------------------------------------------------------------

def touched(uid) -> None:
    """A person asked something, so a skill may have been made (departments.turn_refusal)."""
    _touch[str(uid)] = time.monotonic()


def sweep(everything=False) -> int:
    """People who asked something a moment ago, then their departments. Never raises."""
    global _full_at
    now, n = time.monotonic(), 0
    ready = [u for u, at in list(_touch.items()) if everything or now - at >= SETTLE_S]
    full = everything or now - _full_at >= FULL_S
    depts = set(dep._load()["departments"]) if full else set()
    if full:
        _full_at = now
    before = {i for i in _read()["waiting"]} if ready or depts else set()
    for uid in (list(dep._load()["people"]) if everything else ready):
        _touch.pop(uid, None)
        try:
            n += climb_person(uid)
            r = dep.rights_of(uid)
            if r:
                depts.add(r["dept"])
        except Exception as e:  # noqa: BLE001 - one person's broken folder never stops the others
            print(f"[skills] of {uid}: {type(e).__name__}: {e}", file=sys.stderr)
    for did in depts:
        try:
            n += climb_department(did)
        except Exception as e:  # noqa: BLE001
            print(f"[skills] of department {did}: {type(e).__name__}: {e}", file=sys.stderr)
    if n:
        _tell(before)
    return n


def _tell(before) -> None:
    """One line in the bell of whoever has something new to decide."""
    import identity
    import inbox
    new = [w for i, w in _read()["waiting"].items() if i not in before]
    for to in {w["to"] for w in new}:
        n = sum(1 for w in new if w["to"] == to)
        heads = [identity.OWNER_ID] if to == "" else [u for u, p in dep._load()["people"].items()
                                                     if p["dept"] == to and p["role"] == dep.HEAD]
        for uid in heads:
            try:
                inbox.add(localefmt.chu("Có {n} kỹ năng chờ bạn duyệt. Mở trang Phòng ban để xem.",
                                        "{n} skills wait for you. Open the Departments page.", n=n), kind="system",
                          title=localefmt.chu("Kỹ năng chờ duyệt", "Skills to review"), source=dep.SLUG, user_id=uid,
                          group="department-skills", channel=f"ext:{dep.PAGE}/#ky-nang")
            except Exception as e:  # noqa: BLE001 - the page shows them all the same
                print(f"[skills] bell: {type(e).__name__}: {e}", file=sys.stderr)


def start() -> None:
    """One quiet thread for the whole run (the plugin starts it). UNETI_SKILL_SWEEP=0 leaves it out, for tests."""
    global _thread
    if _thread is not None or os.environ.get("UNETI_SKILL_SWEEP") == "0":
        return

    def run():
        while True:
            time.sleep(SWEEP_S)
            try:
                sweep()
            except Exception as e:  # noqa: BLE001
                print(f"[skills] sweep: {type(e).__name__}: {e}", file=sys.stderr)
    _thread = threading.Thread(target=run, daemon=True, name="uneti-department-skills")
    _thread.start()
