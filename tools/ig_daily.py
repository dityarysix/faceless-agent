#!/usr/bin/env python3
# Pemicu harian posting Reels Instagram: hanya memposting entri yang ADA di daftar putih (content/shorts/ig_schedule.json)
# dan yang waktunya jatuh dalam jendela saat ini. Yang dilakukan sebenarnya dikerjakan tools/post_reel.py.
# Pemakaian: python3 tools/ig_daily.py SCHEDULE.json --mode primary|backup [--dry-run [--now ISO8601Z]]
#   primary: berjalan 20 menit sebelum publishAt; entri dengan publishAt dalam 0-30 menit ke depan -> post_reel --publish-at T --not-after T+20m
#   backup : berjalan ~30 menit setelah publishAt; entri dengan publishAt 25-95 menit lalu -> post_reel --not-after T+90m (langsung memposting bila belum ada)
# Pengaman: daftar putih dengan sha256 caption, nomor hari, dan publishAt harus cocok dengan berkas meta; --now hanya untuk --dry-run;
# post_reel sendiri menolak memposting dobel (--skip-if-posted) dan menolak bila terlambat.
import argparse, datetime, hashlib, json, os, subprocess, sys

UTC = datetime.timezone.utc
FMT = "%Y-%m-%dT%H:%M:%SZ"

def parse(s):
    return datetime.datetime.strptime(s, FMT).replace(tzinfo=UTC)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("schedule")
    ap.add_argument("--mode", required=True, choices=["primary", "backup"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", help="hanya untuk --dry-run: anggap sekarang = waktu ini (ISO 8601 UTC)")
    a = ap.parse_args()
    if a.now and not a.dry_run:
        sys.exit("--now hanya boleh bersama --dry-run")
    now = parse(a.now) if a.now else datetime.datetime.now(UTC)
    root = os.path.dirname(os.path.dirname(os.path.abspath(a.schedule)))  # content/shorts/x.json -> content/
    root = os.path.dirname(root)  # repo root
    sch = json.load(open(a.schedule, encoding="utf-8"))
    entries = sch["entries"]
    rc = 0
    picked = 0
    for e in entries:
        T = parse(e["publishAt"])
        mins = (T - now).total_seconds() / 60  # positif = belum waktunya
        if a.mode == "primary":
            hit = 0 <= mins <= 30
        else:
            hit = -95 <= mins <= -25
        if not hit:
            continue
        picked += 1
        meta_path = os.path.join(root, e["meta"])
        meta = json.load(open(meta_path, encoding="utf-8"))
        problems = []
        if meta.get("day") != e["day"]:
            problems.append("nomor hari tidak cocok")
        if meta.get("publishAt") != e["publishAt"]:
            problems.append("publishAt tidak cocok")
        if hashlib.sha256(meta["caption"].encode("utf-8")).hexdigest() != e["caption_sha256"]:
            problems.append("sha256 caption tidak cocok dengan daftar putih")
        if not e.get("approval"):
            problems.append("tidak ada catatan persetujuan")
        if problems:
            print(f"Hari {e['day']}: DITOLAK ({'; '.join(problems)})")
            rc = 1
            continue
        cmd = [sys.executable, "-I", os.path.join(root, "tools", "post_reel.py"), meta_path, "--skip-if-posted"]
        if a.mode == "primary":
            cmd += ["--publish-at", e["publishAt"], "--not-after", (T + datetime.timedelta(minutes=20)).strftime(FMT)]
        else:
            cmd += ["--not-after", (T + datetime.timedelta(minutes=90)).strftime(FMT)]
        if a.dry_run:
            cmd.append("--dry-run")
        print(f"Hari {e['day']}: menjalankan {' '.join(cmd[2:])}", flush=True)
        r = subprocess.run(cmd)
        if r.returncode != 0:
            print(f"Hari {e['day']}: post_reel keluar dengan kode {r.returncode}")
            rc = 1
    if not picked:
        print(f"Tidak ada entri dalam jendela {a.mode} (sekarang {now.strftime(FMT)}).")
    sys.exit(rc)

if __name__ == "__main__":
    main()
