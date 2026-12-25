#!/usr/bin/env python3
"""Архив клипов и скриншотов Valorant: что за матч, что в кадре, лучшие моменты отдельными файлами.

  clips.py         описать новое и вырезать моменты
  clips.py --dry   показать описания, ничего не записывая

Содержимое узнаём не по картинке, а по времени: конец записи (время файла) минус длительность даёт отрезок,
а матчи с точным временем каждого убийства уже лежат в базе тренера. Так видно карту, агента, раунд, оружие и попадания в голову.
Из записей длиннее пяти минут раунды от трёх убийств вырезаются без перекодирования. Исходные файлы не меняются.
"""
import gzip, json, os, re, sqlite3, subprocess, sys, time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
ARCHIVE = Path(os.environ.get("CLIPS_DIR", "/srv/files/Клипы Valorant"))
BEST = "Лучшие моменты"
OUT = Path(os.environ.get("CLIPS_JSON", HOME / ".local/share/clips/clips.json"))
DB = os.environ.get("VALCOACH_DB", str(HOME / ".local/share/valcoach/valcoach.db"))
CONF = Path(os.environ.get("VALCOACH_CONF", HOME / ".config/valcoach/config.json"))
VIDEO, IMAGE = {".mp4", ".mkv", ".mov", ".webm"}, {".png", ".jpg", ".jpeg", ".webp"}
LONG, BEFORE, AFTER, SLACK, FREE_GB = 300, 35, 30, 8, 60
# API отсчитывает убийства от начала игры, а started это создание матча, до выбора агентов и загрузки. Разница по 13 матчам
# 21-23.12.2026: от 65 до 112 с, медиана 90,6. Запас по краям такой, чтобы убийство попало в кадр при любой из них.
LAG = 90
QUEUES = {"competitive": "рейтинг", "unrated": "без рейтинга", "swiftplay": "быстрая игра", "deathmatch": "бой насмерть", "premier": "премьер",
          "spikerush": "spike rush", "hurm": "командный бой", "custom": "своя игра"}
MANY = {2: "дабл, 2 убийства", 3: "трипл, тройка, 3 убийства", 4: "квадра, 4 убийства", 5: "эйс, ace, 5 убийств"}


def seconds(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True, timeout=120)
    try:
        return float(r.stdout)
    except ValueError:
        return None         # файл недописан или битый


def rounds_of(row, me):
    """Мои убийства по раундам: {номер: {kills: [(секунда матча, оружие, в голову)], clutch, win}}."""
    m = json.loads(gzip.decompress(row["body"]))
    head = {(r["id"], d["player"]["puuid"]) for r in m["rounds"] for s in r.get("stats", ()) if s["player"]["puuid"] == me
            for d in s["damage_events"] if d["headshots"]}
    out = {}
    for k in m["kills"]:
        if k["killer"]["puuid"] == me and k["killer"]["team"] != k["victim"]["team"]:
            gun = (k.get("weapon") or {}).get("name") or "умение"
            out.setdefault(k["round"], dict(kills=[], clutch=0, win=None))["kills"].append((LAG + k["time_in_match_in_ms"] / 1000, gun, (k["round"], k["victim"]["puuid"]) in head))
    played = [r["id"] for r in m["rounds"] if r.get("result") != "Surrendered"]
    for i, r in zip(played, json.loads(row["perf"] or "{}").get("rounds", [])):
        if i in out:
            out[i].update(clutch=r.get("x", 0), win=r.get("win"))
    for r in out.values():
        r["kills"].sort()
    return out


def matches(c, me, a, b):
    """Матчи, которые пересекаются с отрезком времени."""
    q = "SELECT m.*, r.body FROM matches m JOIN raw r USING(match_id) WHERE m.started < ? AND m.ended > ? ORDER BY m.started"
    return [(m, rounds_of(m, me)) for m in c.execute(q, (b, a - LAG - 60))]


def plural(n, one, few, many):
    return one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def describe(c, me, start, end, image):
    """Заголовок, текст для поиска и отметки «секунда записи: что произошло»."""
    titles, texts, marks = [], [], []
    for m, rounds in matches(c, me, start, end):
        res = {"win": "победа", "loss": "поражение"}.get(m["result"], "ничья")
        total, best, lines = 0, 0, []
        for n, r in sorted(rounds.items()):
            seen = [k for k in r["kills"] if start - SLACK <= m["started"] + k[0] <= end + SLACK]
            if not seen:
                continue
            total += len(seen)
            best = max(best, len(seen))
            guns = ", ".join(dict.fromkeys(k[1] for k in seen))
            heads = sum(k[2] for k in seen)
            what = MANY.get(len(seen), f"{len(seen)} {plural(len(seen), 'убийство', 'убийства', 'убийств')}") + f", {guns}"
            what += f", в голову {heads}" if heads else ""
            if r["clutch"] and len(seen) == len(r["kills"]):
                what += f", клатч 1 на {r['clutch']}" + (" выигран" if r["win"] else " проигран")
            lines.append(f"Раунд {n + 1}: {what}.")
            marks.append(dict(t=max(0, round(m["started"] + seen[0][0] - start)), kills=len(seen), text=f"раунд {n + 1}: {what}",
                              match=m["match_id"], round=n, a=m["started"] + seen[0][0], b=m["started"] + seen[-1][0], map=m["map"], agent=m["agent"]))
        titles.append(f"{m['map']}, {m['agent']}" + ("" if image or not total else f", {total} {plural(total, 'убийство', 'убийства', 'убийств')}"))
        when = datetime.fromtimestamp(m["started"])
        texts.append(f"Valorant, карта {m['map']}, агент {m['agent']}, {QUEUES.get(m['queue'], m['queue'])}, {res} {m['won']}:{m['lost']}, "
                     f"матч {when:%d.%m.%Y %H:%M}, {m['kills']}/{m['deaths']}/{m['assists']}. " + " ".join(lines))
    if not titles:
        return "Valorant, матч не найден", "Valorant. В базе тренера нет матча на это время: меню, стрельбище или матч ещё не загружен.", []
    return " · ".join(titles), "\n".join(texts), marks


def cut(src, start, mark, done):
    """Раунд отдельным файлом. Время файла ставится на конец отрезка, поэтому он описывается так же, как любая запись."""
    key = f"{mark['match']}:{mark['round']}"
    if key in done:
        return None
    when = datetime.fromtimestamp(mark["a"])
    out = ARCHIVE / BEST / (re.sub(r"[^\w .-]", "", f"{when:%Y-%m-%d %H-%M} {mark['map']} {mark['agent']} {mark['kills']} "
                                                   f"{plural(mark['kills'], 'убийство', 'убийства', 'убийств')}") + f" р{mark['round'] + 1}.mp4")
    a = max(0, mark["a"] - start - BEFORE)
    length = mark["b"] - start + AFTER - a
    out.parent.mkdir(exist_ok=True)
    tmp = out.with_name("." + out.name)
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{a:.2f}", "-i", str(src), "-t", f"{length:.2f}", "-map", "0:v:0", "-map", "0:a?",
                        "-c", "copy", "-movflags", "+faststart", str(tmp)], capture_output=True, text=True, timeout=600)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        print(f"не вырезан {out.name}: {r.stderr[-200:]}", file=sys.stderr)
        return None
    end = start + a + length
    os.utime(tmp, (end, end))
    tmp.replace(out)
    done.append(key)
    return out


def main():
    dry = "--dry" in sys.argv
    if not ARCHIVE.is_dir():
        return print("папки с клипами ещё нет")
    me = json.loads(CONF.read_text())["puuid"]
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        old = json.loads(OUT.read_text())
    except (OSError, ValueError):
        old = []
    known = {x["path"]: x for x in old}
    state = OUT.with_name("cuts.json")
    done = json.loads(state.read_text()) if state.exists() else []
    st = os.statvfs(ARCHIVE)
    room = st.f_bavail * st.f_frsize / 1e9 > FREE_GB
    queue = [p for p in sorted(ARCHIVE.rglob("*")) if p.suffix.lower() in VIDEO | IMAGE and not any(x.startswith(".") for x in p.relative_to(ARCHIVE).parts)]
    out, new = [], 0
    while queue:
        p = queue.pop(0)
        s, image = p.stat(), p.suffix.lower() in IMAGE
        k = known.get(str(p))
        same = k and (k["mtime"], k["size"]) == (int(s.st_mtime), s.st_size)
        length = 0 if image else k["length"] if same else seconds(p)
        if length is None:
            print(f"длительность не читается, пропускаю: {p.name}", file=sys.stderr)
            continue
        start = s.st_mtime - length
        title, text, marks = describe(c, me, start, s.st_mtime, image)
        out.append(dict(path=str(p), mtime=int(s.st_mtime), size=s.st_size, length=length, image=image, at=int(start), title=title, text=text,
                        marks=[dict(t=x["t"], text=x["text"], kills=x["kills"]) for x in marks]))
        new += not same
        if not dry and room and length > LONG and p.parent.name != BEST:
            for x in marks:
                made = x["kills"] >= 3 and cut(p, start, x, done)
                if made and made not in queue:
                    queue.append(made)
    if dry:
        for x in out:
            print(f"\n{Path(x['path']).name}  {time.strftime('%d.%m %H:%M', time.localtime(x['at']))}, {x['length'] / 60:.1f} мин\n  {x['title']}\n  " + x["text"].replace("\n", "\n  "))
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for f, data in ((state, done), (OUT, out)):
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        tmp.replace(f)
    print(f"в архиве {len(out)}, новых {new}")
    if new and os.environ.get("INVOCATION_ID"):      # запущено таймером: новое должно сразу находиться поиском
        subprocess.run(["systemctl", "--user", "start", "--no-block", "find-index.service"])


if __name__ == "__main__":
    main()
