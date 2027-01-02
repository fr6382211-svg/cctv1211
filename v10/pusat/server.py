"""Alamat web. Dua pintu yang dipisah:
- aplikasi (port 8000, jaringan rumah dan link luar rumah): selalu harus masuk
- layar laptop (port 8010, hanya dari laptop itu sendiri): memasangkan HP dan mengatur laptop dengan mouse
"""
from __future__ import annotations

import asyncio
import base64
import json
import mimetypes
import os
import pathlib
import re
import secrets
import threading
import time

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import VERSION, ai, alerts, app as application, auth, benda, berkas, camera, cari, ciri, cuaca, ketelitian, komando, periksa, pulih, ramai, report, selfset, tunnel, updater, vault, wawasan
from . import drive
from .core import TMP, cfg, log, mask
from .detect import detector
from .pintu import doors
from .record import Shot, media_path, remove_event
from .siren import siren
from .store import db

WEB = pathlib.Path(__file__).parent / "web"
COOKIE = "satpam"
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/vnd.android.package-archive", ".apk")


def console_port() -> int:
    return cfg.web_port + 10


def base_urls() -> list[tuple[str, str]]:
    out = []
    ip = camera.lan_ip()
    if ip:
        out.append(("Di Wi-Fi rumah", f"http://{ip}:{cfg.web_port}"))
    if cfg.tunnel and tunnel.link():
        out.append(("Dari luar rumah", tunnel.link()))
    return out


def via_tunnel(r: Request) -> bool:
    return "cf-ray" in r.headers or "cf-connecting-ip" in r.headers


def client_ip(r: Request) -> str:
    # Alamat dari Cloudflare hanya dipercaya bila permintaannya memang datang dari cloudflared di laptop ini.
    host = r.client.host if r.client else "?"
    return r.headers.get("cf-connecting-ip", host)[:60] if host in ("127.0.0.1", "::1") and via_tunnel(r) else host


def token_of(r: Request) -> tuple[str, str]:
    h = r.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:], "bearer"
    if r.cookies.get(COOKIE):
        return r.cookies[COOKIE], "cookie"
    if r.method == "GET" and re.match(r"/api/(media|live|recordings|audio)", r.url.path):
        return r.query_params.get("access_token") or r.query_params.get("token") or "", "query"  # pemutar video di APK lama
    return "", ""


def viewer(r: Request) -> dict:
    tok, how = token_of(r)
    s = auth.session(tok)
    if not s:
        raise HTTPException(401, "Silakan masuk dulu")
    if how == "cookie" and r.method != "GET" and r.headers.get("x-satpam") != "1":
        raise HTTPException(403, "Permintaan ditolak")  # situs lain tidak bisa menumpang sesi
    return s


def admin(r: Request) -> dict:
    s = viewer(r)
    if s["role"] != "admin":
        raise HTTPException(403, "Hanya admin yang bisa melakukan ini")
    return s


def officer(r: Request) -> dict:
    """Petugas: memeriksa dan menangani kejadian, tanpa mengubah pengaturan."""
    s = viewer(r)
    if s["role"] not in ("admin", "petugas"):
        raise HTTPException(403, "Hanya admin dan petugas yang bisa melakukan ini")
    return s


async def body(r: Request) -> dict:
    try:
        raw = await r.body()
        d = json.loads(raw) if raw else {}
    except ValueError:
        raise HTTPException(400, "Data tidak bisa dibaca") from None
    if not isinstance(d, dict):
        raise HTTPException(400, "Data tidak bisa dibaca")
    return d


def text(d: dict, k: str, limit: int = 200) -> str:
    v = d.get(k, "")
    return v.strip()[:limit] if isinstance(v, str) else ""


def _common(a: FastAPI, limit: int):
    @a.middleware("http")
    async def guard(r: Request, nxt):
        try:
            size = int(r.headers.get("content-length") or 0)
        except ValueError:
            size = limit + 1
        if size > limit or (r.method in ("POST", "PUT", "DELETE") and "content-length" not in r.headers and r.headers.get("transfer-encoding")):
            return JSONResponse({"detail": "Data terlalu besar"}, 413)
        resp = await nxt(r)
        h = resp.headers
        h["X-Content-Type-Options"], h["Referrer-Policy"], h["X-Frame-Options"] = "nosniff", "no-referrer", "DENY"
        h.setdefault("Content-Security-Policy", CSP)
        if r.url.path.startswith("/api") and "cache-control" not in h:
            h["Cache-Control"] = "no-store"
        return resp

    @a.exception_handler(RuntimeError)
    async def soft(_, e):
        return JSONResponse({"detail": mask(e)[:200]}, 409)

    @a.exception_handler(ValueError)
    async def bad(_, e):
        return JSONResponse({"detail": mask(e)[:200]}, 400)

    @a.exception_handler(PermissionError)
    async def denied(_, e):
        if e.errno:      # file sedang ditahan Windows, bukan salah masuk. 401 membuat HP mengira sesinya habis
            log.warning("File sedang dipakai program lain: %s", mask(e)[:200])
            return JSONResponse({"detail": "Laptop sedang sibuk, coba lagi sebentar lagi"}, 503)
        return JSONResponse({"detail": str(e)[:200]}, 401)


def page(name: str) -> Response:
    p = (WEB / name).resolve()
    if not p.is_relative_to(WEB.resolve()) or not p.is_file():
        raise HTTPException(404, "Tidak ada")
    return FileResponse(p, media_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream", headers={"Cache-Control": "no-cache"})


def send_file(p: pathlib.Path | None, download: str = "") -> Response:
    if not p:
        raise HTTPException(404, "File sudah tidak ada")
    return FileResponse(p, filename=download or None, headers={"Cache-Control": "private, max-age=3600"})


def send_stored(key: str, r: Request, download: str = "") -> Response:
    """Video dari laptop bila masih ada, kalau tidak dialirkan langsung dari Google Drive tanpa disimpan dulu."""
    p = vault.local(key)
    if p:
        return send_file(p, download)
    v = vault.row(key)
    if not v:
        raise HTTPException(404, "File sudah tidak ada")
    rng = r.headers.get("range", "")
    rng = rng if re.fullmatch(r"bytes=\d*-\d*", rng) and rng != "bytes=-" else ""
    try:
        src = drive.open_file(v["drive_id"], rng)
    except Exception as e:
        x = drive.explain(e)
        raise HTTPException(404 if x.why == "hilang" else 503, str(x).capitalize()) from None

    def chunks():
        with src:
            while block := src.read(256 << 10):
                yield block
    h = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
    for k in ("Content-Length", "Content-Range"):
        if src.headers.get(k):
            h[k] = src.headers[k]
    if download:
        h["Content-Disposition"] = f'attachment; filename="{re.sub(r"[^A-Za-z0-9._-]", "_", download)}"'
    return StreamingResponse(chunks(), status_code=206 if src.status == 206 else 200, media_type="video/mp4", headers=h)


def listen_only(sdp: str) -> str:
    """Siaran langsung hanya untuk menonton: hak mengirim suara ke speaker kamera dibuang dari permintaan."""
    parts = re.split(r"(?m)^(?=m=)", sdp)
    for i, p in enumerate(parts):
        p = re.sub(r"(?m)^a=(sendrecv|sendonly|recvonly|inactive)\r?\n", "", p)
        parts[i] = p + "a=recvonly\r\n" if p.startswith("m=") else p
    return "".join(parts)


def build() -> FastAPI:
    a = FastAPI(title="Satpam", docs_url=None, redoc_url=None, openapi_url=None)
    _common(a, 12_000_000)
    from . import aktivitas, hp
    from .compat import mount, old_events
    mount(a)
    hp.mount(a)
    a.add_middleware(aktivitas.Recorder)      # dipasang terakhir supaya paling luar
    V, A, O = Depends(viewer), Depends(admin), Depends(officer)

    def secure(r: Request) -> bool:
        return via_tunnel(r) or r.url.scheme == "https"

    def logged_in(r: Request, tok: str, who: dict) -> Response:
        resp = JSONResponse({"name": who["name"], "role": who["role"]})
        resp.set_cookie(COOKIE, tok, max_age=auth.DAYS * 86400, httponly=True, samesite="strict", secure=secure(r))
        return resp

    # --- masuk
    @a.post("/api/login")
    async def login(r: Request):
        d = await body(r)
        tok, who = await run_in_threadpool(auth.login, text(d, "name"), text(d, "password", 500), client_ip(r), r.headers.get("user-agent", ""), text(d, "code", 10))
        return logged_in(r, tok, who)

    @a.post("/api/pair")
    async def pair(r: Request):
        d = await body(r)
        tok, who = await run_in_threadpool(auth.use_code, text(d, "code"), client_ip(r), r.headers.get("user-agent", ""))
        return logged_in(r, tok, who)

    @a.post("/api/telegram")
    async def telegram(r: Request):
        d = await body(r)
        tok, who = await run_in_threadpool(auth.telegram, text(d, "data", 4000), client_ip(r), "Telegram " + r.headers.get("user-agent", ""))
        return logged_in(r, tok, who)

    @a.post("/api/logout")
    def logout(s=V):
        db.x("DELETE FROM sessions WHERE hash=?", s["hash"])
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE)
        return resp

    @a.get("/api/me")
    def me(s=V):
        return {"name": s["name"], "role": s["role"], "version": VERSION}

    # --- keadaan & kendali
    @a.get("/api/state")
    def state(s=V):
        d = application.status()
        if s["role"] != "admin":
            d = {k: d[k] for k in ("version", "mode", "camera", "recorder", "detector", "siren", "disk", "uptime", "masks", "open")} | {"problems": []}
        d["presets"] = db.q("SELECT id,name,home FROM presets ORDER BY home DESC,name")
        return d

    @a.post("/api/mode")
    async def mode(r: Request, s=A):
        d = await body(r)
        cfg.update({"mode": text(d, "mode")})
        db.audit(s["name"], "ganti mode", cfg.mode, client_ip(r))
        return {"mode": cfg.mode}

    @a.post("/api/siren")
    async def siren_ep(r: Request, s=O):
        d = await body(r)
        if d.get("on"):
            siren.start(f"Dinyalakan dari aplikasi oleh {s['name']}", s["name"])
        else:
            siren.stop(s["name"])
        return siren.status()

    @a.post("/api/light")
    async def light(r: Request, s=A):
        ok, msg = await run_in_threadpool(camera.light, bool((await body(r)).get("on")))
        return {"ok": ok, "message": msg}

    @a.post("/api/move")
    async def move(r: Request, s=A):
        d = await body(r)
        if d.get("to") == "stop":
            await run_in_threadpool(camera.ptz.stop)
        else:
            await run_in_threadpool(camera.ptz.move, text(d, "to"))
        return {"ok": True}

    @a.post("/api/presets")
    async def preset_add(r: Request, s=A):
        d = await body(r)
        return await run_in_threadpool(camera.ptz.save, text(d, "name"), bool(d.get("home")))

    @a.post("/api/presets/{pid}/go")
    def preset_go(pid: int, s=A):
        return camera.ptz.goto(pid)

    @a.delete("/api/presets/{pid}")
    def preset_del(pid: int, s=A):
        camera.ptz.remove(pid)
        return {"ok": True}

    @a.post("/api/talk")
    async def talk(r: Request, s=A):
        raw = await r.body()
        if len(raw) < 500:
            raise HTTPException(400, "Suara terlalu pendek")
        wav = await run_in_threadpool(camera.to_wav, raw)
        ok, msg = await run_in_threadpool(camera.hub.play, camera.publish_sound(wav))
        db.audit(s["name"], "bicara lewat kamera", msg, client_ip(r))
        return {"ok": ok, "message": msg}

    # --- gambar langsung
    def no_privacy():
        if cfg.mode == "privasi":
            raise HTTPException(409, "Mode privasi aktif, kamera ditutup")

    @a.get("/api/live.jpg")
    def live_jpg(s=V):
        no_privacy()
        raw = camera.reader.jpeg() if camera.reader.online() else b""
        if not raw:
            raise HTTPException(503, "Kamera belum tersambung")
        return Response(raw, media_type="image/jpeg")

    @a.get("/api/live.mjpeg")
    async def live_mjpeg(r: Request, s=V):
        no_privacy()

        async def frames():
            seq, began = -1, time.time()
            while not application.stop.is_set() and time.time() - began < 1800 and not await r.is_disconnected():
                new = await run_in_threadpool(camera.reader.wait, seq, 3)
                if cfg.mode == "privasi" or not auth.session(s_token):
                    return
                if new == seq:
                    continue
                seq = new
                raw = await run_in_threadpool(camera.reader.jpeg, 960)
                yield b"--x\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(raw) + raw + b"\r\n"
        s_token = token_of(r)[0]
        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=x")

    @a.get("/api/live.mp4")
    async def live_mp4(r: Request, audio: int = 1, s=V):
        no_privacy()
        tok = token_of(r)[0]
        try:
            src = await run_in_threadpool(camera.hub.mp4, bool(audio))
        except Exception:
            raise HTTPException(503, "Siaran langsung belum siap") from None

        async def parts():
            began = checked = time.time()
            try:
                while not application.stop.is_set() and time.time() - began < 3600:
                    raw = await run_in_threadpool(src.read1, 65536)
                    if not raw:
                        return
                    yield raw
                    if time.time() - checked > 3:
                        checked = time.time()
                        if cfg.mode == "privasi" or not auth.session(tok) or await r.is_disconnected():
                            return
            except OSError:
                return
            finally:
                src.close()
        return StreamingResponse(parts(), media_type="video/mp4", headers={"X-Accel-Buffering": "no"})

    @a.get("/api/live/boxes")
    async def live_boxes(r: Request, s=V):
        """Kotak deteksi dikirim begitu jadi, tidak menunggu halaman bertanya."""
        tok = token_of(r)[0]

        async def lines():
            seen, began, beat = -1, time.time(), time.time()
            while not application.stop.is_set() and time.time() - began < 3600:
                if detector.box_seq != seen:
                    seen, beat = detector.box_seq, time.time()
                    yield "data: " + json.dumps(detector.boxes if cfg.mode != "privasi" else []) + "\n\n"
                elif time.time() - beat > 10:
                    beat = time.time()
                    if not auth.session(tok) or await r.is_disconnected():
                        return
                    yield ": ada\n\n"
                await asyncio.sleep(0.05)
        return StreamingResponse(lines(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @a.post("/api/live/webrtc")
    async def webrtc(r: Request, s=V):
        no_privacy()
        sdp = text(await body(r), "sdp", 60_000)
        if not sdp.startswith("v=0"):
            raise HTTPException(400, "Permintaan siaran tidak valid")
        try:
            return {"sdp": await run_in_threadpool(camera.hub.webrtc, listen_only(sdp + "\r\n"))}
        except Exception:
            raise HTTPException(503, "Siaran langsung belum siap") from None

    @a.post("/api/analyze")
    def analyze(s=A):
        d = detector.analyze()
        return {**d, "photo": "data:image/jpeg;base64," + base64.b64encode(d["photo"]).decode()}

    @a.post("/api/sweep")
    def sweep(s=A):
        db.audit(s["name"], "putaran 180°")
        why = application.sweep()
        if why:
            raise HTTPException(409, why)
        return {"message": "Putaran selesai, videonya dikirim ke notifikasi"}

    @a.post("/api/flash")
    def flash(s=A):
        p = report.flash_video(time.strftime("%Y-%m-%d"))
        if not p:
            raise HTTPException(409, "Gambar hari ini belum cukup. Butuh sekitar 30 menit sejak kamera menyala.")
        return send_file(p, p.name)

    # --- kejadian
    @a.get("/api/events")
    def events(r: Request, before: float = 0, kind: str = "", level: str = "", limit: int = 40, start: float = 0, end: float = 0, starred: int = 0, s=V):
        items = db.events(limit, before, kind, level, start, end, bool(starred))
        return old_events(items) if token_of(r)[1] == "bearer" else {"items": items}

    @a.patch("/api/events/{eid}")
    async def event_edit(eid: str, r: Request, s=A):
        d = await body(r)
        db.set_event(eid, **({"starred": int(bool(d["starred"]))} if "starred" in d else {}), **({"note": text(d, "note", 300)} if "note" in d else {}))
        return db.event(eid) or {}

    @a.post("/api/events/{eid}/rate")
    async def event_rate(eid: str, r: Request, s=O):
        ok = bool((await body(r)).get("ok"))
        e = db.event(eid)
        if not e:
            raise HTTPException(404, "Kejadian itu sudah tidak ada")
        i = db.one("SELECT status FROM incidents WHERE id=?", eid)
        if i and i["status"] in komando.OPEN:
            await run_in_threadpool(komando.act, eid, "benar" if ok else "palsu", s["name"])
            return ketelitian.score(7)
        return await run_in_threadpool(ketelitian.rate, eid, ok, s["name"])

    @a.get("/api/search")
    def search(q: str = "", before: float = 0, s=V):
        items, meant = cari.find(q[:160], 30, before, smart=True)
        return {"items": items, "meant": meant}

    @a.get("/api/today")
    def today(s=V):
        """Ringkasan hari ini untuk beranda: jumlah, jam ramai, dan jam yang terekam."""
        t0 = report._day(time.time())
        d = report.stats(t0, time.time())
        hot = [0] * 24
        for e in d["important"]:
            hot[time.localtime(e["start"]).tm_hour] += 1
        return {"start": t0, "counts": {k: v for k, v in d["counts"].items() if k != "sistem"}, "important": len(d["important"]), "hours": d["hours"], "hot": hot, "recorded": d["recorded"], "lost": d["lost"], "weather": cuaca.state["now"]}

    @a.get("/api/stats")
    def stats(days: int = 7, s=V):
        """Wawasan: pola kejadian beberapa hari, dibanding periode sebelumnya."""
        return wawasan.view(min(90, max(1, days)))

    @a.post("/api/clip")
    async def clip_now(s=A):
        """Rekam video pendek dari siaran saat ini juga."""
        no_privacy()
        p = TMP / f"video-{time.time_ns()}.mp4"
        try:
            got = await run_in_threadpool(lambda: Shot(p, 10).done())
            if not got:
                raise HTTPException(503, "Video gagal direkam. Coba lagi sebentar.")
            return Response(got.read_bytes(), media_type="video/mp4")
        finally:
            p.unlink(missing_ok=True)

    @a.get("/api/heat")
    def heat(days: int = 7, start: int = 0, end: int = 24, kind: str = "", s=V):
        days, now = min(ramai.KEEP, max(1, days)), time.time()
        g = ramai.cells(now - (days - 1) * 86400, now, start, end, kind)
        return {**ramai.busy(report._day(now) - (days - 1) * 86400, now, kind), "total": sum(g), "place": ramai.place(g)}

    @a.get("/api/heat.jpg")
    def heat_jpg(days: int = 7, start: int = 0, end: int = 24, kind: str = "", s=V):
        return Response(ramai.jpeg(min(ramai.KEEP, max(1, days)), start, end, kind), media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @a.post("/api/find")
    async def find(r: Request, s=A):
        d = await run_in_threadpool(detector.find_object, text(await body(r), "word", 60))
        return {"text": benda.found_text(d).removeprefix("🔎 "), "items": d["items"], "photo": "data:image/jpeg;base64," + base64.b64encode(d["photo"]).decode()}

    @a.get("/api/measure")
    def measured(s=A):
        c = ciri.calibration()
        return {"when": c.get("when"), "cam": c.get("cam")}

    @a.post("/api/measure")
    async def measure(r: Request, s=A):
        try:
            cm = float(text(await body(r), "cm", 8).replace(",", "."))
        except ValueError:
            raise HTTPException(400, "Tinggi harus berupa angka") from None
        return {"message": await run_in_threadpool(detector.measure, cm), "done": not detector._marks}

    @a.get("/api/doors")
    def door_list(s=A):
        return {"items": doors.view(), "minutes": cfg.door_minutes}

    @a.post("/api/doors/{n}")
    async def door_save(n: int, r: Request, s=A):
        d = await body(r)
        if not camera.reader.online():
            raise HTTPException(409, "Kamera sedang tidak tersambung")
        return {"message": await run_in_threadpool(doors.save, n, text(d, "state"), camera.reader.frame, detector._gray, camera.ptz.at)}

    @a.get("/api/accuracy")
    def accuracy(s=V):
        return {**ketelitian.score(7), "before": ketelitian.score(7, time.time() - 7 * 86400), "extras": detector.extras()}

    @a.delete("/api/events/{eid}")
    def event_del(eid: str, s=A):
        e = db.event(eid)
        if e and db.one("SELECT 1 FROM incidents WHERE id=? AND evidence!='{}'", eid):
            raise HTTPException(409, "Kejadian ini dikunci sebagai bukti. Lepas kuncinya dulu di Komando.")
        if e:
            remove_event(e)
            db.audit(s["name"], "hapus kejadian", eid)
        return {"ok": bool(e)}

    @a.get("/api/media/{eid}/{what}")
    def media(eid: str, what: str, r: Request, dl: int = 0, s=V):
        e = db.event(eid)
        if dl and e:
            db.audit(s["name"], "unduh " + {"photo": "foto", "clip": "klip"}.get(what, what), eid)
        if e and what == "clip" and e["clip"]:
            return send_stored(e["clip"], r, pathlib.PurePosixPath(e["clip"]).name if dl else "")
        p = media_path(e[what]) if e and what == "photo" else None
        return send_file(p, p.name if p and dl else "")

    # --- rekaman
    @a.get("/api/recordings")
    def recordings(day: str = "", s=V):
        days = vault.recording_days()
        day = day or (days[0] if days else time.strftime("%Y-%m-%d"))
        try:
            t0 = time.mktime(time.strptime(day, "%Y-%m-%d"))
        except (ValueError, OverflowError):
            raise HTTPException(400, "Tanggal salah") from None
        return {"days": days, "day": day, "start": t0, "items": vault.recordings(t0 - 1800, t0 + 86400),
                "events": [{**{k: e[k] for k in ("id", "start", "kind", "level", "label", "who", "text")}, "photo": bool(e["photo"])} for e in db.events(500, start=t0, end=t0 + 86400)]}

    @a.get("/api/recordings/{name}")
    def recording(name: str, r: Request, dl: int = 0, s=V):
        if dl:
            db.audit(s["name"], "unduh rekaman", name[:40])
        return send_stored("rekaman/" + name, r, name if dl else "")

    # --- pusat komando
    @a.get("/api/command")
    def command(days: int = 7, s=O):
        d = komando.overview(min(366, max(1, days)))
        return d if s["role"] == "admin" else {**d, "people": [], "city": ""}

    @a.post("/api/incidents/{eid}")
    async def incident(eid: str, r: Request, s=O):
        d = await body(r)
        what = text(d, "do")
        if what == "lepas" and s["role"] != "admin":
            raise HTTPException(403, "Hanya admin yang bisa melepas kunci bukti")
        return await run_in_threadpool(komando.act, eid, what, s["name"], text(d, "value", 400))

    @a.get("/api/incidents/{eid}")
    def incident_get(eid: str, s=O):
        return komando.view(komando.ensure(eid))

    @a.get("/api/incidents/{eid}/evidence")
    def evidence(eid: str, s=O):
        ok, msg = komando.check_evidence(eid)
        return {"ok": ok, "message": msg}

    @a.get("/api/incidents/{eid}/file")
    def case_file(eid: str, kind: str = "pdf", s=O):
        p = berkas.pack(eid) if kind == "zip" else berkas.pdf(eid)
        db.audit(s["name"], "unduh berkas kejadian", p.name)
        return send_file(p, p.name)

    @a.get("/api/check")
    def check_last(s=A):
        return {"last": periksa.last(), "repair": pulih.report()}

    @a.post("/api/check")
    def check_now(s=A):
        return periksa.run()

    @a.post("/api/emergency")
    async def emergency(r: Request, s=O):
        return await run_in_threadpool(komando.emergency, s["name"], text(await body(r), "note", 200))

    @a.post("/api/duty")
    async def duty(r: Request, s=O):
        d = await body(r)
        if d.get("on"):
            komando.start_duty(text(d, "who", 40) or s["name"])
            return {"message": "Giliran jaga dimulai"}
        note = await run_in_threadpool(komando.end_duty, text(d, "note", 300))
        alerts.send(note)
        return {"message": "Serah terima dikirim ke notifikasi", "text": note}

    @a.post("/api/report/{period}")
    def report_period(period: str, s=A):
        now = time.time()
        days = {"mingguan": 7, "bulanan": 30}.get(period)
        if not days:
            raise HTTPException(404, "Jenis laporan tidak ada")
        p, _ = report.build(report._day(now - (days - 1) * 86400), now, period)
        return send_file(p, p.name)

    # --- orang & plat
    @a.get("/api/people")
    def people(s=A):
        return {"faces": db.q("SELECT id,name,created FROM faces ORDER BY name"), "plates": db.q("SELECT * FROM plates ORDER BY last DESC LIMIT 200"), "error": detector.faces.error}

    @a.post("/api/faces")
    async def face_add(r: Request, name: str = "", s=A):
        raw = await r.body() or await run_in_threadpool(camera.hub.photo)
        ok, msg = await run_in_threadpool(detector.faces.add, name, raw)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @a.get("/api/faces/{fid}.jpg")
    def face_img(fid: int, s=A):
        f = db.one("SELECT photo FROM faces WHERE id=?", fid)
        return send_file(media_path(f["photo"]) if f else None)

    @a.delete("/api/faces/{fid}")
    def face_del(fid: int, s=A):
        f = db.one("SELECT photo FROM faces WHERE id=?", fid)
        if f:
            db.x("DELETE FROM faces WHERE id=?", fid)
            if f["photo"]:
                vault.drop(f["photo"])
        return {"ok": bool(f)}

    @a.post("/api/plates/{plate}")
    async def plate_set(plate: str, r: Request, s=A):
        owner = text(await body(r), "owner", 60)
        db.x("UPDATE plates SET owner=?, known=? WHERE plate=?", owner, int(bool(owner)), plate)
        return {"ok": True}

    # --- pengaturan
    @a.get("/api/settings")
    def settings(s=A):
        return {"fields": cfg.public(), "zones": cfg.zones}

    @a.post("/api/settings")
    async def settings_save(r: Request, s=A):
        changed = await run_in_threadpool(cfg.update, await body(r))
        db.audit(s["name"], "ubah pengaturan", ", ".join(changed), client_ip(r))
        from .core import BY_KEY
        return {"changed": changed, "restart": any(k in BY_KEY and BY_KEY[k].restart for k in changed)}

    @a.post("/api/camera/scan")
    def cam_scan(s=A):
        i = camera.split_rtsp(cfg.rtsp_url)
        return {"hosts": camera.scan_lan(554, i["host"] if i else "")}

    @a.post("/api/camera/connect")
    async def cam_connect(r: Request, s=A):
        """Cukup IP dan kode verifikasi di stiker kamera; alamat lengkapnya disusun di sini."""
        d = await body(r)
        host, pw, user = text(d, "host", 100), text(d, "password", 100), text(d, "user", 60) or "admin"
        if not re.fullmatch(r"[\w.-]+", host) or not pw:
            raise HTTPException(400, "Isi alamat dan kode verifikasi kamera")

        def attempt():
            why = ""
            for path in camera.PATHS:
                url = camera.make_rtsp(host, pw, user, path=path)
                ok, why = camera.probe(url)
                if ok:
                    cfg.update({"rtsp_url": url})
                    return True, "Kamera tersambung"
                if "salah" in why or "menjawab (" in why:
                    break
            return False, why
        ok, msg = await run_in_threadpool(attempt)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @a.post("/api/camera/hunt")
    def cam_hunt(s=A):
        ok, msg = camera.keeper.hunt()
        return {"ok": ok, "message": msg}

    @a.post("/api/test/notify")
    def test_notify(s=A):
        if not alerts.channels():
            raise HTTPException(409, "Belum ada tujuan notifikasi yang diisi")
        alerts.send("✅ Tes notifikasi CCTV berhasil.", level="waspada")
        return {"message": "Dikirim ke " + ", ".join(alerts.channels())}

    @a.post("/api/report")
    def report_now(s=A):
        start = report._day(time.time())
        p, _ = report.build(start, time.time())
        return send_file(p, p.name)

    @a.post("/api/ask")
    async def ask(r: Request, s=A):
        return {"answer": await run_in_threadpool(ai.question, text(await body(r), "q", 600))}

    @a.post("/api/update")
    def update(s=A):
        return {"message": updater.apply(force=True)}

    @a.post("/api/autostart")
    def autostart(s=A):
        db.audit(s["name"], "minta menyala sebelum login")
        return {"message": selfset.run_setup()}

    @a.post("/api/restart")
    async def restart(r: Request, s=A):
        if (await body(r)).get("what") == "laptop":
            return {"message": application.reboot(s["name"])}
        db.audit(s["name"], "mulai ulang aplikasi", "", client_ip(r))
        threading.Timer(1, application.shutdown, (10,)).start()
        return {"message": "Dimulai ulang, tunggu sekitar 30 detik"}

    # --- pengguna & perangkat
    @a.get("/api/users")
    def users(s=A):
        return {"users": [{**u, "two": auth.two_factor(u["name"])} for u in db.q("SELECT name,role FROM users ORDER BY name")],
                "devices": [{**d, "id": d["hash"][:16], "hash": None, "me": d["hash"] == s["hash"]} for d in db.q("SELECT hash,name,role,device,seen FROM sessions WHERE expires>? ORDER BY seen DESC", time.time())],
                "audit": db.q("SELECT at,who,action,detail FROM audit ORDER BY id DESC LIMIT 60")}

    @a.post("/api/users")
    async def user_add(r: Request, s=A):
        d = await body(r)
        await run_in_threadpool(auth.set_user, text(d, "name"), text(d, "password", 200), text(d, "role"))
        db.audit(s["name"], "simpan akun", text(d, "name"), client_ip(r))
        return {"ok": True}

    @a.delete("/api/users/{name}")
    def user_del(name: str, s=A):
        auth.drop_user(name)
        db.audit(s["name"], "hapus akun", name)
        return {"ok": True}

    @a.post("/api/users/{name}/2fa")
    async def two_factor(name: str, r: Request, s=A):
        d = await body(r)
        if d.get("off"):
            auth.two_factor_off(name)
            db.audit(s["name"], "verifikasi dua langkah dimatikan", name, client_ip(r))
        elif d.get("code"):
            auth.two_factor_confirm(name, text(d, "code", 10))
            db.audit(s["name"], "verifikasi dua langkah menyala", name, client_ip(r))
        else:
            secret, url = auth.two_factor_begin(name)
            return {"secret": secret, "qr": qr_svg(url)}
        return {"ok": True}

    @a.delete("/api/devices/{did}")
    def device_del(did: str, s=A):
        return {"ok": bool(re.fullmatch(r"[0-9a-f]{16}", did) and db.x("DELETE FROM sessions WHERE substr(hash,1,16)=?", did))}

    @a.post("/api/invite")
    async def invite(r: Request, s=A):
        role = text(await body(r), "role")
        role = role if role in ("admin", "petugas") else "penonton"
        code = auth.new_code(role)
        return {"links": [{"label": n, "url": f"{u}/#kode={code}", "qr": qr_svg(f"{u}/#kode={code}")} for n, u in base_urls()], "minutes": 10}

    @a.get("/{path:path}")
    def files(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Tidak ada")
        if path == "aplikasi.apk":
            p = hp.apk_file()
            if not p:
                raise HTTPException(503, "File aplikasi sedang diambil dari GitHub. Coba lagi beberapa menit lagi.")
            return FileResponse(p, media_type="application/vnd.android.package-archive", filename="CCTV-Satpam.apk", headers={"Cache-Control": "no-cache"})
        return page(path if path and "." in path and not path.startswith("laptop") else "index.html")
    return a


def qr_svg(data: str) -> str:
    import cv2
    enc = getattr(cv2, "QRCodeEncoder_create", None) or cv2.QRCodeEncoder.create
    m = enc().encode(data)
    h, w = m.shape[:2]
    cells = "".join(f"M{x},{y}h1v1h-1z" for y in range(h) for x in range(w) if m[y][x] < 128)
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 {w + 4} {h + 4}" shape-rendering="crispEdges"><rect x="-2" y="-2" width="{w + 4}" height="{h + 4}" fill="#fff"/><path d="{cells}" fill="#000"/></svg>'


# --------------------------------------------------------------------------- layar laptop
def build_console() -> FastAPI:
    c = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    _common(c, 100_000)
    key = secrets.token_urlsafe(24)  # ditanam di halaman; halaman situs lain tidak bisa membacanya

    @c.middleware("http")
    async def local_only(r: Request, nxt):
        host = r.headers.get("host", "")
        if (r.client and r.client.host not in ("127.0.0.1", "::1")) or host not in (f"127.0.0.1:{console_port()}", f"localhost:{console_port()}") or via_tunnel(r):
            return JSONResponse({"detail": "Hanya dari laptop ini"}, 403)
        if r.url.path.startswith("/api") and not secrets.compare_digest(r.headers.get("x-kunci", ""), key):
            return JSONResponse({"detail": "Muat ulang halaman ini"}, 403)
        return await nxt(r)

    busy = {"since": 0.0}

    @c.get("/healthz")
    async def health():      # async: tetap dijawab walau semua pekerja sedang sibuk
        if db._lock.acquire(blocking=False):      # catatan yang sedang sibuk sebentar (misalnya disalin) bukan berarti server macet
            try:
                db.one("SELECT 1")
                busy["since"] = 0.0
            finally:
                db._lock.release()
        else:
            busy["since"] = busy["since"] or time.time()
            if time.time() - busy["since"] > 120:
                raise HTTPException(503, "Catatan terkunci")
        return {"ok": True, "version": VERSION, "uptime": int(time.time() - application.BOOT)}

    @c.get("/suara/{name}")
    def snd(name: str):
        raw = camera.sound(name.removesuffix(".wav"))
        if raw is None:
            raise HTTPException(404)
        return Response(raw, media_type="audio/wav")

    @c.get("/")
    def home():
        return Response((WEB / "laptop.html").read_text(encoding="utf-8").replace("__KUNCI__", key), media_type="text/html", headers={"Cache-Control": "no-store"})

    @c.get("/api/state")
    def state():
        s = application.status()
        return {k: s[k] for k in ("version", "camera", "recorder", "detector", "problems", "disk", "uptime", "mode", "siren", "autostart")} | {
            "paired": db.one("SELECT count(*) n FROM sessions WHERE role='admin' AND expires>?", time.time())["n"]}

    @c.post("/api/qr")
    def qr():
        code = auth.new_code("admin", 5)
        return {"links": [{"label": n, "url": u, "qr": qr_svg(f"{u}/#kode={code}")} for n, u in base_urls()]}

    @c.post("/api/do/{what}")
    def do(what: str):
        if what == "restart":
            threading.Timer(1, application.shutdown, (10,)).start()
            return {"message": "Aplikasi dimulai ulang"}
        if what == "reboot":
            return {"message": application.reboot("laptop")}
        if what == "siren-off":
            siren.stop("laptop")
            return {"message": "Sirine dimatikan"}
        if what == "autostart":
            return {"message": selfset.run_setup()}
        raise HTTPException(404)

    @c.get("/{name}")
    def files(name: str):
        return page(name if name in ("laptop.js", "style.css", "icon.svg", "huruf.ttf", "judul.ttf") else "-")
    from . import aktivitas
    c.add_middleware(aktivitas.Recorder, place="layar laptop")
    return c


def widen():
    """Tiap siaran langsung dan video memegang satu jalur. Bawaannya hanya 40, jadi beberapa HP saja bisa membuat halaman lain menunggu."""
    import anyio
    anyio.to_thread.current_default_thread_limiter().total_tokens = 120


def serve(stop: threading.Event):
    async def go():
        widen()
        mk = lambda a, host, port: uvicorn.Server(uvicorn.Config(a, host=host, port=port, log_level="warning", access_log=False, timeout_keep_alive=20, timeout_graceful_shutdown=3,
                                                               limit_concurrency=200, proxy_headers=False, server_header=False))
        pair = [mk(build(), "0.0.0.0", cfg.web_port), mk(build_console(), "127.0.0.1", console_port())]
        for s in pair:
            s.install_signal_handlers = lambda: None
        import signal
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        tasks = [asyncio.create_task(s.serve()) for s in pair]
        while not stop.is_set() and not any(t.done() for t in tasks):
            await asyncio.sleep(0.3)
        for s in pair:
            s.should_exit = True
        res = await asyncio.gather(*tasks, return_exceptions=True)
        for x in res:
            if isinstance(x, BaseException):
                log.error("Server web berhenti: %r", x)
    asyncio.run(go())
