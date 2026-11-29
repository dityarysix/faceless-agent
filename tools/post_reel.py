#!/usr/bin/env python3
# Posting Reels ke Instagram lewat Graph API (Instagram API with Unified Login, host graph.facebook.com).
# Auth: bila variabel IG_ACCESS_TOKEN diset, dikirim sebagai "Authorization: Bearer"; bila tidak, skrip mengandalkan
# proksi jaringan yang menyuntikkan kredensial (nilai token tidak pernah dicetak atau ditulis ke berkas).
# Pemakaian: python3 tools/post_reel.py META.json [--dry-run] [--publish-at ISO8601Z] [--skip-if-posted] [--not-after ISO8601Z] [--container-only]
# META.json: {"ig_user_id": "...", "video_url": "https://... (publik)", "caption": "...", "share_to_feed": true, "is_ai_generated": true}
# Alur: buat container REELS -> tunggu status FINISHED -> (opsional) tunggu --publish-at -> media_publish.
import argparse, datetime, json, os, sys, time, urllib.error, urllib.parse, urllib.request

HOST = "https://graph.facebook.com"
API = os.environ.get("IG_API_VERSION", "v27.0")

def call(method, path, params=None, body=None):
    url = f"{HOST}/{API}/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"Content-Type": "application/json"}
    tok = os.environ.get("IG_ACCESS_TOKEN", "")
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            err = json.load(e).get("error", {})
            detail = f"{err.get('message', '')} (code {err.get('code')}, subcode {err.get('error_subcode')})"
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise RuntimeError(f"jaringan: {type(e).__name__}: {e}")

def recent_media(ig, n=10):
    return call("GET", f"{ig}/media", {"fields": "id,caption,timestamp,permalink,media_product_type", "limit": n}).get("data", [])

def already_posted(ig, caption):
    key = caption.strip()[:50]
    for m in recent_media(ig):
        if (m.get("caption") or "").strip().startswith(key):
            return m
    return None

def main():
    ap = argparse.ArgumentParser(description="Posting Reels ke Instagram (Graph API).")
    ap.add_argument("meta")
    ap.add_argument("--dry-run", action="store_true", help="tampilkan rencana tanpa membuat container atau memposting")
    ap.add_argument("--publish-at", help="waktu publikasi ISO 8601 UTC, mis. 2026-12-07T23:00:00Z (maksimal 2 jam ke depan)")
    ap.add_argument("--skip-if-posted", action="store_true", help="lewati jika caption yang sama sudah ada di 10 media terbaru")
    ap.add_argument("--not-after", help="jangan memposting setelah waktu ini (ISO 8601 UTC, mis. 2026-12-08T01:00:00Z)")
    ap.add_argument("--container-only", action="store_true", help="buat container dan tunggu FINISHED, lalu berhenti tanpa memposting (uji format video)")
    a = ap.parse_args()
    with open(a.meta, encoding="utf-8") as f:
        meta = json.load(f)
    ig, caption, video_url = meta["ig_user_id"], meta["caption"], meta["video_url"]
    if not video_url.startswith("https://"):
        sys.exit("video_url harus HTTPS dan publik")
    if len(caption) > 2200:
        sys.exit("caption melebihi 2200 karakter")
    pub = None
    if a.publish_at:
        pub = datetime.datetime.strptime(a.publish_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    body = {"media_type": "REELS", "video_url": video_url, "caption": caption,
            "share_to_feed": bool(meta.get("share_to_feed", True)), "is_ai_generated": bool(meta.get("is_ai_generated", True))}
    if a.dry_run:
        print(json.dumps({"akun": ig, "api": API, "publish_at": a.publish_at, "container": {k: (v if k != "caption" else v[:80] + "...") for k, v in body.items()}}, ensure_ascii=False, indent=1))
        return
    na = None
    if a.not_after:
        na = datetime.datetime.strptime(a.not_after, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)

    def too_late():
        now = datetime.datetime.now(datetime.timezone.utc)
        if pub and now > pub + datetime.timedelta(minutes=15):
            return "terlambat lebih dari 15 menit dari --publish-at"
        if na and now > na:
            return "melewati --not-after"
        return None

    if a.skip_if_posted:
        m = already_posted(ig, caption)
        if m:
            print(f"Sudah diposting, dilewati: {m.get('permalink')} ({m.get('timestamp')})")
            return
    if pub and pub > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2):
        sys.exit("--publish-at lebih dari 2 jam ke depan: container kedaluwarsa dalam 24 jam, jalankan lebih dekat ke waktunya")
    if pub and datetime.datetime.now(datetime.timezone.utc) > pub + datetime.timedelta(minutes=10):
        sys.exit("Terlambat lebih dari 10 menit dari --publish-at; diserahkan ke tugas cadangan (tanpa --publish-at)")
    if too_late():
        sys.exit(f"Tidak memposting: {too_late()}")
    if meta.get("video_bytes"):
        try:
            with urllib.request.urlopen(urllib.request.Request(video_url, method="HEAD"), timeout=30) as r:
                n = int(r.headers.get("Content-Length", "-1"))
        except Exception as e:
            sys.exit(f"Video publik tidak bisa diakses: {type(e).__name__}: {e}")
        if n != int(meta["video_bytes"]):
            sys.exit(f"Ukuran video di URL ({n}) tidak sama dengan yang diharapkan ({meta['video_bytes']})")
    cid = call("POST", f"{ig}/media", body=body)["id"]
    print(f"Container dibuat: {cid}")
    deadline = time.time() + 12 * 60
    errs = 0
    while True:
        try:
            st = call("GET", cid, {"fields": "status_code,status"})
            errs = 0
        except RuntimeError as e:
            errs += 1
            print(f"polling gagal ({errs}/5): {e}")
            if errs >= 5 or time.time() > deadline:
                sys.exit("Polling status container gagal atau melewati batas waktu")
            time.sleep(30)
            continue
        code = st.get("status_code")
        print(f"status_code: {code}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED") or time.time() > deadline:
            sys.exit(f"Container tidak siap: status_code={code} status={st.get('status')}")
        time.sleep(30)
    if a.container_only:
        print("Container FINISHED. Mode --container-only: tidak diposting.")
        return
    if pub:
        while True:
            left = (pub - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
            if left <= 0:
                break
            time.sleep(min(left, 20))
    if too_late():
        sys.exit(f"Tidak memposting: {too_late()}; diserahkan ke tugas cadangan")
    m = already_posted(ig, caption)
    if m:
        print(f"Sudah diposting oleh proses lain, tidak diposting ulang: {m.get('permalink')} ({m.get('timestamp')})")
        return
    media_id = None
    for attempt in range(1, 4):
        if too_late():
            sys.exit(f"Tidak memposting (percobaan {attempt}): {too_late()}")
        try:
            media_id = call("POST", f"{ig}/media_publish", body={"creation_id": cid})["id"]
            break
        except RuntimeError as e:
            print(f"media_publish gagal (percobaan {attempt}): {e}")
            m = already_posted(ig, caption)
            if m:
                media_id = m["id"]; print("Ternyata sudah terposting."); break
            time.sleep(20)
    if not media_id:
        sys.exit("Gagal memposting setelah 3 percobaan")
    try:
        info = call("GET", media_id, {"fields": "permalink,media_product_type,timestamp"})
    except RuntimeError as e:
        info = {}
        print(f"(info tambahan gagal dibaca: {e})")
    print(f"DIPOSTING: id={media_id} | jenis={info.get('media_product_type')} | waktu={info.get('timestamp')} | {info.get('permalink')}")

if __name__ == "__main__":
    main()
