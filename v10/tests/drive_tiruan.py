"""Google Drive tiruan untuk pengujian: cukup lengkap untuk mengirim, mencari, memutar, dan menghapus file."""
import hashlib
import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Drive:
    def __init__(self, port=0):
        self.files, self.n, self.limit, self.other, self.mode, self.log = {}, 0, 10 ** 12, 0, "", []
        self.sessions = {}
        me = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def out(self, code, body=b"", **h):
                body = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
                self.send_response(code)
                for k, v in h.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def go(self):
                raw, u = self.body(), urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                me.log.append((self.command, u.path, q))
                if me.mode == "putus":
                    self.close_connection = True
                    return self.connection.close()
                if u.path == "/token":
                    return self.out(400, {"error": "invalid_grant"}) if me.mode == "izin" else self.out(200, {"access_token": "t", "expires_in": 3600})
                if self.headers.get("Authorization") != "Bearer t" and "/sesi/" not in u.path:
                    return self.out(401, {})
                if u.path == "/drive/v3/about":
                    return self.out(200, {"storageQuota": {"limit": str(me.limit), "usage": str(me.used())}})
                if u.path == "/upload/drive/v3/files":
                    if me.used() + int(self.headers["X-Upload-Content-Length"]) > me.limit:
                        return self.out(403, {"error": {"errors": [{"reason": "storageQuotaExceeded"}]}})
                    me.n += 1
                    me.sessions[str(me.n)] = [json.loads(raw), b""]
                    return self.out(200, {}, Location=f"http://127.0.0.1:{me.port}/sesi/{me.n}")
                if u.path.startswith("/sesi/"):
                    meta, have = me.sessions[u.path[6:]]
                    a, b, total = map(int, re.match(r"bytes (\d+)-(\d+)/(\d+)", self.headers["Content-Range"]).groups())
                    assert a == len(have)
                    if me.mode == "sebagian" and len(raw) > 1000 and not have:   # Drive hanya menerima separuh potongan
                        raw = raw[:len(raw) // 2]
                    have += raw
                    me.sessions[u.path[6:]][1] = have
                    if len(have) < total:
                        return self.out(308, Range=f"bytes=0-{len(have) - 1}")
                    f = me.add(meta["name"], meta["parents"][0], have[:-1] + b"?" if me.mode == "rusak" else have)
                    return self.out(200, me.view(f))
                m = re.fullmatch(r"/drive/v3/files/([^/]+)", u.path)
                if m:
                    f = me.files.get(m[1])
                    if not f:
                        return self.out(404, {})
                    if self.command == "DELETE":
                        del me.files[m[1]]
                        return self.out(204)
                    if q.get("alt") == "media":
                        r = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
                        if r:
                            a = int(r[1]) if r[1] else len(f["raw"]) - int(r[2])
                            b = min(len(f["raw"]) - 1, int(r[2])) if r[2] and r[1] else len(f["raw"]) - 1
                            return self.out(206, f["raw"][a:b + 1], Content_Range=f"bytes {a}-{b}/{len(f['raw'])}")
                        return self.out(200, f["raw"])
                    return self.out(200, me.view(f))
                if u.path == "/drive/v3/files" and self.command == "POST":
                    d = json.loads(raw)
                    return self.out(200, {"id": me.add(d["name"], (d.get("parents") or ["akar"])[0], None)["id"]})
                if u.path == "/drive/v3/files":
                    s, hit = q["q"], list(me.files.values())
                    for rx, ok in ((r"name='([^']*)'", lambda f, v: f["name"] == v), (r"'([^']+)' in parents", lambda f, v: f["parent"] == v)):
                        m = re.search(rx, s)
                        hit = [f for f in hit if ok(f, m[1])] if m else hit
                    if "mimeType=" in s:
                        hit = [f for f in hit if f["raw"] is None]
                    at, size = int(q.get("pageToken") or 0), min(int(q.get("pageSize") or 100), me.page)
                    d = {"files": [me.view(f) for f in hit[at:at + size]]}
                    return self.out(200, {**d, **({"nextPageToken": str(at + size)} if at + size < len(hit) else {})})
                self.out(400, {})
            do_GET = do_POST = do_PUT = do_DELETE = go
        self.page = 1000
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def used(self):
        return self.other + sum(len(f["raw"] or b"") for f in self.files.values())

    def add(self, name, parent, raw):
        self.n += 1
        f = self.files[f"id{self.n}"] = {"id": f"id{self.n}", "name": name, "parent": parent, "raw": raw}
        return f

    @staticmethod
    def view(f):
        d = {"id": f["id"], "name": f["name"], "mimeType": "application/vnd.google-apps.folder" if f["raw"] is None else "video/mp4"}
        return d if f["raw"] is None else {**d, "size": str(len(f["raw"])), "md5Checksum": hashlib.md5(f["raw"]).hexdigest()}

    def path(self, f):
        out = [f["name"]]
        while f["parent"] in self.files:
            f = self.files[f["parent"]]
            out.append(f["name"])
        return "/".join(reversed(out))

    def paths(self):
        return sorted(self.path(f) for f in self.files.values() if f["raw"] is not None)


if __name__ == "__main__":
    import sys
    Drive(int(sys.argv[1]))
    threading.Event().wait()
