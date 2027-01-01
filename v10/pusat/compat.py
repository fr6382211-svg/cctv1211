"""Alamat lama untuk APK dan aplikasi Flutter yang sudah terpasang di HP, supaya tidak harus dipasang ulang."""
from __future__ import annotations

import time

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from . import VERSION, auth, camera, vault
from .core import cfg
from .record import media_path
from .siren import siren
from .store import db

KINDS = {"orang": "person", "kendaraan": "vehicle", "hewan": "animal", "gerakan": "motion"}
MOVES = {"left": "kiri", "right": "kanan", "up": "atas", "down": "bawah", "zoom_in": "dekat", "zoom_out": "jauh"}


def old_profile(e: dict) -> dict:
    p = e["profile"]
    if e["kind"] != "orang" or not p:
        return {}
    return {"activity": p.get("activity", ""), "clothing": ", ".join(x for x in (f"baju {p['top']}" if p.get("top") else "", f"celana {p['bottom']}" if p.get("bottom") else "") if x), "items": p.get("items", []),
            "threat_score": p.get("score", 0), "danger_verdict": {"normal": "AMAN", "waspada": "WASPADA"}.get(e["level"], "BERBAHAYA"), "danger_reason": ", ".join(e["reasons"]), "identity_name": e["who"]}


def old_events(items: list[dict]) -> dict:
    return {"ok": True, "total": len(items), "has_more": False, "items": [{
        "uid": e["id"], "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["start"])), "label": e["who"] or e["label"], "category": KINDS.get(e["kind"], "motion"),
        "suspicious": e["level"] != "normal", "reasons": e["reasons"], "camera_id": cfg.camera_name, "ai_summary": e["note"], "ai_risk": "mencurigakan" if e["level"] != "normal" else "normal",
        "plate_number": e["plate"], "person_profile": old_profile(e), "threat_score": e["profile"].get("score", 0), "photo_path": f"foto/{e['id']}.jpg" if e["photo"] else "", "clip_path": f"klip/{e['id']}.mp4" if e["clip"] else "",
        "photo_url": f"/api/media/foto/{e['id']}.jpg" if e["photo"] else "", "clip_url": f"/api/media/klip/{e['id']}.mp4" if e["clip"] else ""} for e in items]}


def mount(a: FastAPI):
    from .server import admin, body, client_ip, listen_only, send_file, text, viewer
    V, A = Depends(viewer), Depends(admin)
    # Hanya halaman di dalam APK lama; cookie tidak diikutkan, jadi sesi aplikasi web tidak bisa ditumpangi.
    a.add_middleware(CORSMiddleware, allow_origins=["https://app.cctvsatpam.local"], allow_methods=["*"], allow_headers=["Authorization", "Content-Type"])
    role = lambda s: "admin" if s["role"] == "admin" else "viewer"

    def session(tok, who):
        return {"ok": True, "access_token": tok, "refresh_token": tok, "email": who["name"], "role": role(who)}

    @a.get("/api/app-version")
    def version():
        return {"ok": True, "version": VERSION, "min_apk": "10.0"}

    @a.post("/api/auth/login")
    async def login(r: Request):
        d = await body(r)
        return session(*await run_in_threadpool(auth.login, text(d, "email") or text(d, "username"), text(d, "password", 500), client_ip(r), r.headers.get("user-agent", "APK lama")))

    @a.post("/api/auth/refresh")
    async def refresh(r: Request):
        tok = text(await body(r), "refresh_token")
        s = auth.session(tok)
        if not s:
            raise HTTPException(401, "Sesi berakhir, silakan masuk lagi")
        return session(tok, s)

    @a.get("/api/auth/state")
    def state():
        return {"ok": True, "needs_admin": False, "version": VERSION}

    @a.get("/api/auth/me")
    def me(s=V):
        return {"ok": True, "email": s["name"], "role": role(s)}

    @a.get("/api/status")
    def status(s=V):
        from .app import status as full
        d = full()
        on = d["camera"]["online"]
        n = {r["kind"]: r["n"] for r in db.q("SELECT kind,count(*) n FROM events GROUP BY kind")}
        sir = {**d["siren"], "remaining_sec": d["siren"]["left"] or (60 if d["siren"]["active"] else 0)}
        return {"ok": True, "version": VERSION, "camera_online": on, "detector_online": on, "stream": on, "camera_id": cfg.camera_name, "perekam": d["recorder"]["running"],
                "recorder_running": d["recorder"]["running"], "detektor": d["detector"]["ready"], "fps": d["detector"]["fps"], "detector_error": d["detector"]["error"],
                "user_email": s["name"], "user_role": role(s), "uptime_human": f"{d['uptime'] // 3600}j {d['uptime'] % 3600 // 60}m", "disk_free_gb": d["disk"]["free"],
                "disk_total_gb": d["disk"]["total"], "instant_alarm": cfg.mode == "siaga", "privacy_mode": cfg.mode == "privasi", "siren": sir, "siren_active": sir["active"],
                "ptz_presets": [{"id": p["id"], "name": p["name"], "is_home": bool(p["home"])} for p in db.q("SELECT * FROM presets")], "web_port": cfg.web_port, "is_vercel": False,
                "hub": {"hub_up": camera.hub.up(), "webrtc_ready": on}, "isi": {"kejadian": sum(n.values()), "rekaman": db.one("SELECT count(*) n FROM recordings")["n"]},
                "tunnel": {"enabled": cfg.tunnel, "url": d["tunnel"]["url"] if role(s) == "admin" else ""}, "tunnel_active": bool(d["tunnel"]["url"]),
                "updater": {}, "sweep180": {}, "patrol": {}, "watchdog": {"status": "online" if on else "hunting"}, "ai": {}, "audio": {}, "camera_health": [], "notify": {}}

    @a.post("/api/webrtc/offer")
    async def offer(r: Request, s=V):
        d = await body(r)
        sdp = text(d, "sdp", 60_000) or text(d, "sdp_offer", 60_000)
        if cfg.mode == "privasi":
            raise HTTPException(409, "Mode privasi aktif")
        try:
            ans = await run_in_threadpool(camera.hub.webrtc, listen_only(sdp + "\r\n"))
        except Exception:
            raise HTTPException(503, "Siaran langsung belum siap") from None
        return {"ok": True, "type": "answer", "sdp": ans}

    @a.post("/api/ptz/move")
    async def move(r: Request, s=A):
        d = MOVES.get(text(await body(r), "direction"), "")
        await run_in_threadpool(camera.ptz.move, d)
        return {"ok": True, "message": "Kamera digeser"}

    @a.post("/api/ptz/stop")
    def stop(s=A):
        camera.ptz.stop()
        return {"ok": True}

    @a.post("/api/ptz/home")
    def home(s=A):
        camera.ptz.goto()
        return {"ok": True}

    @a.post("/api/siren/trigger")
    def trigger(s=A):
        siren.start(f"Dinyalakan dari APK oleh {s['name']}", s["name"])
        return {"ok": True, "siren": siren.status()}

    @a.post("/api/siren/stop")
    def quiet(s=A):
        siren.stop(s["name"])
        return {"ok": True, "siren": siren.status()}

    @a.get("/api/ptz/presets")
    def presets(s=V):
        return {"ok": True, "presets": [{"id": p["id"], "name": p["name"], "is_home": bool(p["home"])} for p in db.q("SELECT * FROM presets")]}

    @a.post("/api/ptz/presets/goto")
    async def goto(r: Request, s=A):
        d = await body(r)
        p = db.one("SELECT id FROM presets WHERE name=? OR id=?", text(d, "name"), d.get("id") or 0)
        await run_in_threadpool(camera.ptz.goto, p["id"] if p else -1)
        return {"ok": True}

    @a.post("/api/camera/light")
    async def lamp(r: Request, s=A):
        ok, msg = await run_in_threadpool(camera.light, bool((await body(r)).get("on")))
        return {"ok": ok, "message": msg}

    @a.post("/api/audio/talk-clip")
    async def talk(r: Request, s=A):
        wav = await run_in_threadpool(camera.to_wav, await r.body())
        ok, msg = await run_in_threadpool(camera.hub.play, camera.publish_sound(wav))
        return {"ok": ok, "message": msg}

    async def switch(r: Request, mode: str, *names):
        d = await body(r)
        want = next((bool(d[n]) for n in names if n in d), cfg.mode != mode)
        cfg.update({"mode": mode if want else "normal"})
        return {"ok": True, "enabled": want, "privacy_mode": cfg.mode == "privasi", "instant_alarm": cfg.mode == "siaga"}

    @a.post("/api/privacy")
    @a.post("/api/privacy/toggle")
    async def privacy(r: Request, s=A):
        return await switch(r, "privasi", "enabled", "privacy_mode")

    @a.post("/api/alarm")
    @a.post("/api/alarm/toggle")
    async def alarm(r: Request, s=A):
        return await switch(r, "siaga", "enabled", "instant_alarm")

    @a.get("/api/media/event/{name}")
    @a.get("/api/media/foto/{name}")
    @a.get("/api/media/klip/{name}")
    def media(name: str, s=V):
        e = db.event(name.rsplit(".", 1)[0])
        return send_file(media_path(e["clip" if name.endswith(".mp4") else "photo"]) if e else None)

    @a.get("/api/recordings/local")
    def local(s=V):
        rows = vault.recordings(time.time() - 86400, time.time() + 60)[::-1][:200]
        return {"ok": True, "files": [{"name": r["name"], "size_mb": round(r["bytes"] / 1e6, 1), "created_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["start"])), "url": f"/api/recordings/{r['name']}"} for r in rows]}
