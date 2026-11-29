#!/usr/bin/env python3
# Unggah short terjadwal ke YouTube (selalu private + publishAt), resumable upload.
# Kredensial hanya dari variabel lingkungan YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN (tidak pernah dicetak).
# Pemakaian: python3 tools/upload_schedule.py content/shorts/upload_meta_8_14.json [--dry-run] [--only HARI,HARI] [--force]
# Video yang di berkas meta sudah punya "videoId" dilewati (cegah duplikat) kecuali memakai --force.
import argparse, datetime, json, os, sys, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMEOUT = 600

def env(name):
    v = os.environ.get(name, "")
    if not v:
        sys.exit(f"Variabel lingkungan {name} belum diset")
    return v

def access_token():
    data = urllib.parse.urlencode({"client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
                                   "refresh_token": env("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"}).encode()
    with urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data, timeout=60) as r:
        tok = json.load(r).get("access_token", "")
    if not tok:
        sys.exit("Gagal mendapatkan access token")
    return tok

def body_for(meta, v):
    lang = meta.get("defaultLanguage")
    snippet = {"title": v["title"], "description": v["description"]}
    if lang:
        snippet.update({"defaultLanguage": lang, "defaultAudioLanguage": lang})
    return {"snippet": snippet,
            "status": {"privacyStatus": "private", "publishAt": v["publishAt"],
                       "selfDeclaredMadeForKids": meta.get("selfDeclaredMadeForKids", False),
                       "containsSyntheticMedia": meta.get("containsSyntheticMedia", True)}}

def upload(token, meta, v):
    path = v["_path"]
    size = os.path.getsize(path)
    body = json.dumps(body_for(meta, v)).encode()
    init = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    with urllib.request.urlopen(init, timeout=TIMEOUT) as r:
        location = r.headers.get("Location")
    if not location:
        raise RuntimeError("tidak ada URL unggah")
    if not location.startswith("https://www.googleapis.com/upload/youtube/v3/"):
        raise RuntimeError("URL unggah tidak dikenal")
    with open(path, "rb") as f:
        put = urllib.request.Request(location, data=f.read(), method="PUT",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4"})
        with urllib.request.urlopen(put, timeout=TIMEOUT) as r:
            res = json.load(r)
    st = res.get("status", {})
    print(f"Hari {v['day']} | videoId: {res.get('id', 'n/a')} | privacyStatus: {st.get('privacyStatus', 'n/a')} | "
          f"uploadStatus: {st.get('uploadStatus', 'n/a')} | publishAt: {st.get('publishAt', 'n/a')}")
    got = st.get("publishAt", "").replace(".000Z", "Z")
    if st.get("privacyStatus") != "private" or got != v["publishAt"]:
        raise RuntimeError(f"hasil tidak sesuai permintaan (privacyStatus={st.get('privacyStatus')}, "
                           f"publishAt={st.get('publishAt')}, diminta {v['publishAt']})")

def only_days(s):
    try:
        return {int(x) for x in s.split(",")}
    except ValueError:
        raise argparse.ArgumentTypeError("gunakan angka dipisah koma, mis. 8,9")

def main():
    ap = argparse.ArgumentParser(description="Unggah short terjadwal ke YouTube (private + publishAt).")
    ap.add_argument("meta", help="berkas meta JSON")
    ap.add_argument("--dry-run", action="store_true", help="tampilkan payload tanpa menghubungi jaringan")
    ap.add_argument("--only", type=only_days, help="hanya hari tertentu, mis. 8,9")
    ap.add_argument("--force", action="store_true", help="unggah juga video yang sudah punya videoId")
    a = ap.parse_args()
    with open(a.meta, encoding="utf-8") as f:
        meta = json.load(f)
    vids = [v for v in meta["videos"] if a.only is None or v["day"] in a.only]
    if a.only is not None and {v["day"] for v in vids} != a.only:
        sys.exit("Ada hari di --only yang tidak ada di berkas meta")
    if not vids:
        sys.exit("Tidak ada video untuk diproses")
    skipped = [v["day"] for v in vids if v.get("videoId") and not a.force]
    vids = [v for v in vids if a.force or not v.get("videoId")]
    if skipped:
        print(f"Dilewati (sudah punya videoId): {skipped}")
    if not vids:
        print("Tidak ada yang perlu diunggah (gunakan --force untuk mengunggah ulang).")
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    for v in vids:
        t = datetime.datetime.strptime(v["publishAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        if t <= now + datetime.timedelta(minutes=15):
            sys.exit(f"Hari {v['day']}: publishAt {v['publishAt']} sudah lewat atau kurang dari 15 menit lagi")
        v["_path"] = v["file"] if os.path.isabs(v["file"]) else os.path.join(ROOT, v["file"])
        if not os.path.isfile(v["_path"]):
            sys.exit(f"Hari {v['day']}: berkas tidak ada: {v['_path']}")
    if a.dry_run:
        for v in vids:
            print(f"[dry-run] Hari {v['day']} | {os.path.getsize(v['_path'])} byte | publishAt {v['publishAt']} ({v.get('publishAtWIB', '')})")
            print(json.dumps(body_for(meta, v), ensure_ascii=False, indent=1))
            print()
        return
    token = access_token()
    ok, bad = [], []
    for v in vids:
        try:
            upload(token, meta, v)
            ok.append(v["day"])
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.load(e).get("error", {}).get("message", "")
            except Exception:
                pass
            print(f"Hari {v['day']}: gagal, HTTP {e.code} {detail}")
            bad.append(v["day"])
        except Exception as e:
            print(f"Hari {v['day']}: gagal, {type(e).__name__}: {e}")
            bad.append(v["day"])
    print(f"Ringkasan: berhasil {ok or '-'}; gagal {bad or '-'}")
    if bad:
        sys.exit(1)

if __name__ == "__main__":
    main()
