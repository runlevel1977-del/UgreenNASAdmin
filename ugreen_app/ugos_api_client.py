# -*- coding: utf-8 -*-
"""Synchroner UGOS-REST-Client (wie Ugreen-Web-UI / Home-Assistant-Integration)."""

from __future__ import annotations

import base64
import http.client
from functools import partial
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def _read_limited_response(response, limit: int) -> bytes:
    """Read at most limit bytes from a UGOS response."""
    data = response.read(limit + 1)
    if len(data) > limit:
        raise UgosApiError("UGOS-Antwort überschreitet die zulässige Größe.")
    return data


class UgosApiError(Exception):
    pass


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UgosApiError("UGOS API redirects are disabled; configure the API endpoint directly.")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, pinned_fingerprint=None, **kwargs):
        self._pinned_fingerprint = pinned_fingerprint
        super().__init__(*args, **kwargs)

    def connect(self):
        super().connect()
        if self._pinned_fingerprint is None:
            return
        from ugreen_app.ugos_tls_certs import TlsCertChangedError, fingerprint_der

        try:
            der = self.sock.getpeercert(binary_form=True)
            if not der:
                raise UgosApiError("TLS peer did not provide a certificate.")
            actual = fingerprint_der(der)
            if actual != self._pinned_fingerprint:
                raise TlsCertChangedError(self.host, self.port, self._pinned_fingerprint, actual)
        except Exception:
            self.close()
            raise


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        factory = partial(
            _PinnedHTTPSConnection,
            pinned_fingerprint=getattr(self._context, "_ugreen_pinned_fingerprint", None),
        )
        return self.do_open(factory, req, context=self._context)


def _ssl_context(
    *,
    host: str,
    port: int,
    verify_ca: bool,
) -> ssl.SSLContext | None:
    """
    Build SSL context for UGOS HTTPS.

    ``verify_ca=True``: system CA trust store (public/trusted NAS cert).
    ``verify_ca=False``: TOFU pin of the leaf certificate (self-signed UGOS;
    no custom CA on the PC required — peer identity is still checked).
    """
    if verify_ca:
        return ssl.create_default_context()
    from ugreen_app.ugos_tls_certs import ssl_context_tofu

    return ssl_context_tofu(host, port)


def _format_ssl_error(
    exc: BaseException,
    *,
    host: str = "",
    port: int = 0,
    verify_ca: bool = False,
) -> str:
    """Human-readable SSL/TLS failure for the UI."""
    from ugreen_app.ugos_tls_certs import TlsCertChangedError, explain_ssl_failure

    if isinstance(exc, TlsCertChangedError):
        return str(exc)
    if host and port and not verify_ca:
        changed = explain_ssl_failure(host, port, exc)
        if changed is not None:
            return str(changed)
    name = type(exc).__name__
    reason = getattr(exc, "reason", None) or getattr(exc, "args", None)
    detail = str(reason if reason is not None else exc)
    if verify_ca and (
        isinstance(exc, ssl.SSLError)
        or "CERTIFICATE" in detail.upper()
        or "certificate" in detail.lower()
        or name in ("SSLCertVerificationError", "CertificateError")
    ):
        return (
            "TLS-Zertifikat ungültig oder nicht vertrauenswürdig (CA-Prüfung). "
            "Entweder ein von diesem PC vertrauenswürdiges Zertifikat auf dem NAS "
            "installieren, oder „SSL prüfen (CA)“ aus — dann gilt TOFU-Pinning "
            "des selbstsignierten Zertifikats. "
            f"({detail[:200]})"
        )
    if (
        isinstance(exc, ssl.SSLError)
        or "CERTIFICATE" in detail.upper()
        or "certificate" in detail.lower()
        or name in ("SSLCertVerificationError", "CertificateError")
    ):
        return (
            "TLS-Zertifikat stimmt nicht mit dem gespeicherten Pin überein "
            "(oder Handshake fehlgeschlagen). Nach NAS-Neuinstallation: "
            "Settings → TLS-Zertifikat vergessen. "
            f"({detail[:200]})"
        )
    return f"TLS/Verbindungsfehler: {detail[:300]}"

def _load_public_key(raw: str):
    try:
        from cryptography.hazmat.primitives import serialization
    except ImportError as e:
        raise UgosApiError(
            "Paket 'cryptography' fehlt (pip install cryptography) — für UGOS-API-Login nötig."
        ) from e
    hdr = (raw or "").strip()
    if not hdr:
        raise UgosApiError("Kein x-rsa-token in der NAS-Antwort.")
    try:
        pub_bytes = base64.b64decode(hdr)
    except Exception:
        pub_bytes = hdr.encode("utf-8")
    try:
        return serialization.load_der_public_key(pub_bytes)
    except Exception:
        return serialization.load_pem_public_key(pub_bytes)


def _api_headers(*, json_body: bool = False) -> dict[str, str]:
    headers = {
        "Accept": "application/json",
        "ug-agent": "PC/WEB",
        "User-Agent": "UgreenNASAdmin/1.0",
    }
    if json_body:
        headers["Content-Type"] = "application/json"
    return headers


class UgosApiClient:
    """Minimaler read-only Client für Dashboard-Snapshot."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        use_https: bool = True,
        verify_ssl: bool = False,
        token: str = "",
    ) -> None:
        if not use_https:
            raise UgosApiError(
                "UGOS-API erfordert HTTPS. In den Settings HTTPS einschalten und den API-Port prüfen."
            )
        self.host = (host or "").strip()
        self.port = int(port)
        self.username = (username or "").strip()
        self.password = password or ""
        self.scheme = "https"
        self.base_url = f"{self.scheme}://{self.host}:{self.port}"
        self.verify_ssl = bool(verify_ssl)
        self.token = (token or "").strip()

    def _ctx(self) -> ssl.SSLContext | None:
        if self.scheme != "https":
            return None
        return _ssl_context(
            host=self.host,
            port=self.port,
            verify_ca=self.verify_ssl,
        )

    def _ssl_err(self, exc: BaseException) -> str:
        return _format_ssl_error(
            exc,
            host=self.host,
            port=self.port,
            verify_ca=self.verify_ssl,
        )

    def _open(self, req, *, timeout):
        opener = urllib.request.build_opener(
            _PinnedHTTPSHandler(context=self._ctx()), _RejectRedirects()
        )
        return opener.open(req, timeout=timeout)

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict[str, Any]:
        from ugreen_app.ugos_tls_certs import TlsCertChangedError, TlsCertRejectedError, TlsCertStoreError

        if not self.token and not self.login():
            raise UgosApiError("UGOS-API-Login fehlgeschlagen.")
        url = f"{self.base_url}{path}"
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}token={urllib.parse.quote(self.token)}"
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        headers = _api_headers(json_body=payload is not None)
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self._open(req, timeout=20) as resp:
                body = _read_limited_response(resp, 16 * 1024 * 1024).decode("utf-8", errors="replace")
                out = json.loads(body) if body.strip() else {}
        except (TlsCertChangedError, TlsCertRejectedError, TlsCertStoreError) as e:
            raise UgosApiError(str(e)) from e
        except urllib.error.HTTPError as e:
            raw = e.read(1200).decode("utf-8", errors="replace") if e.fp else str(e)
            raise UgosApiError(f"HTTP {e.code}: {raw[:400]}") from e
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, BaseException):
                raise UgosApiError(self._ssl_err(reason)) from e
            raise UgosApiError(f"Verbindung fehlgeschlagen: {reason}") from e
        except ssl.SSLError as e:
            raise UgosApiError(self._ssl_err(e)) from e
        except json.JSONDecodeError as e:
            raise UgosApiError("Ungültige JSON-Antwort von der NAS.") from e

        if out.get("code") == 1024:
            self.token = ""
            if not self.login():
                raise UgosApiError("UGOS-Session abgelaufen, erneuter Login fehlgeschlagen.")
            return self._request(method, path.split("?")[0], payload)

        return out if isinstance(out, dict) else {}

    def login(self) -> bool:
        from ugreen_app.ugos_tls_certs import TlsCertChangedError, TlsCertRejectedError, TlsCertStoreError

        if not self.host or not self.username or not self.password:
            raise UgosApiError("Host, Benutzer und Passwort werden für die UGOS-API benötigt.")
        try:
            from cryptography.hazmat.primitives.asymmetric import padding
        except ImportError as e:
            raise UgosApiError("Paket 'cryptography' fehlt (pip install cryptography).") from e

        check_url = f"{self.base_url}/ugreen/v1/verify/check?token="
        req = urllib.request.Request(
            check_url,
            data=json.dumps({"username": self.username}).encode("utf-8"),
            method="POST",
            headers=_api_headers(json_body=True),
        )
        try:
            with self._open(req, timeout=15) as resp:
                hdr = resp.headers.get("x-rsa-token") or resp.headers.get("X-Rsa-Token") or ""
                pub = _load_public_key(hdr)
                enc = base64.b64encode(
                    pub.encrypt(self.password.encode("utf-8"), padding.PKCS1v15())
                ).decode("ascii")
        except UgosApiError:
            raise
        except (TlsCertChangedError, TlsCertRejectedError, TlsCertStoreError) as e:
            raise UgosApiError(str(e)) from e
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, BaseException):
                raise UgosApiError(self._ssl_err(reason)) from e
            raise UgosApiError(f"RSA-/Check-Schritt fehlgeschlagen: {reason}") from e
        except ssl.SSLError as e:
            raise UgosApiError(self._ssl_err(e)) from e
        except Exception as e:
            raise UgosApiError(f"RSA-/Check-Schritt fehlgeschlagen: {e}") from e

        login_url = f"{self.base_url}/ugreen/v1/verify/login"
        payload = {
            "is_simple": True,
            "keepalive": True,
            "otp": False,
            "username": self.username,
            "password": enc,
        }
        req2 = urllib.request.Request(
            login_url,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=_api_headers(json_body=True),
        )
        try:
            with self._open(req2, timeout=15) as resp:
                data = json.loads(_read_limited_response(resp, 1024 * 1024).decode("utf-8", errors="replace"))
        except (TlsCertChangedError, TlsCertRejectedError, TlsCertStoreError) as e:
            raise UgosApiError(str(e)) from e
        except urllib.error.URLError as e:
            reason = e.reason
            if isinstance(reason, BaseException):
                raise UgosApiError(self._ssl_err(reason)) from e
            raise UgosApiError(f"Login fehlgeschlagen: {reason}") from e
        except ssl.SSLError as e:
            raise UgosApiError(self._ssl_err(e)) from e
        except Exception as e:
            raise UgosApiError(f"Login fehlgeschlagen: {e}") from e
        if data.get("code") != 200:
            msg = data.get("msg") or data.get("debug") or data.get("code")
            raise UgosApiError(f"UGOS-Login abgelehnt: {msg}")
        tok = (data.get("data") or {}).get("token") if isinstance(data.get("data"), dict) else None
        if not tok:
            raise UgosApiError("Login OK, aber kein Token in der Antwort.")
        self.token = str(tok)
        return True

    def get(self, path: str) -> dict[str, Any]:
        return self._request("GET", path)

    def fetch_snapshot(self) -> dict[str, Any]:
        snap: dict[str, Any] = {"base_url": self.base_url}
        snap["sysinfo"] = self.get("/ugreen/v1/sysinfo/machine/common")
        snap["stat"] = self.get("/ugreen/v1/taskmgr/stat/get_all")
        snap["pools"] = self.get("/ugreen/v1/storage/pool/list")
        snap["disks"] = self.get("/ugreen/v2/storage/disk/list")
        try:
            snap["ifaces"] = self.get("/ugreen/v1/network/iface/list")
        except UgosApiError:
            snap["ifaces"] = {}
        return snap

    def fetch_surveillance_cameras(self) -> dict[str, Any]:
        """Kameraliste aus UGOS Überwachung (Surveillance Center)."""
        from ugreen_app.webcam_sources import parse_ugos_cameras_response

        last_err: UgosApiError | None = None
        best_resp: dict[str, Any] = {}
        best_count = -1
        for path in ("/ugreen/v1/cameramgr/device/cameras", "/ugreen/v1/cameramgr/devices"):
            try:
                resp = self.get(path)
            except UgosApiError as e:
                last_err = e
                continue
            count = len(parse_ugos_cameras_response(resp))
            if count > best_count:
                best_resp = resp
                best_count = count
        if best_count >= 0:
            return best_resp
        if last_err is not None:
            raise last_err
        return {}

    def fetch_surveillance_live_url(self, device_id: str | int, *, multi_screen: int = 0) -> dict[str, Any]:
        did = urllib.parse.quote(str(device_id).strip())
        ms = int(multi_screen)
        return self.get(f"/ugreen/v1/cameramgr/live/url/{did}/{ms}")


def _first_present_scalar(*values: object) -> object | None:
    """Return the first nonempty value, including zero."""
    return next((value for value in values if value is not None and
                 not (isinstance(value, str) and not value.strip())), None)


def format_snapshot_text(snap: dict[str, Any]) -> str:
    """Lesbare Kurzfassung für UI/Log."""
    lines: list[str] = []
    lines.append(f"UGOS API: {snap.get('base_url', '')}")
    lines.append("")

    si = snap.get("sysinfo") if isinstance(snap.get("sysinfo"), dict) else {}
    hw = ((si.get("data") or {}) if isinstance(si.get("data"), dict) else {}).get("hardware") or {}
    if isinstance(hw, dict):
        model = hw.get("model") or hw.get("product") or hw.get("device_name")
        if model:
            lines.append(f"Modell: {model}")
        mem = hw.get("mem") or []
        if isinstance(mem, list) and mem:
            lines.append(f"RAM-Module: {len(mem)}")

    st = snap.get("stat") if isinstance(snap.get("stat"), dict) else {}
    if st.get("code") == 200:
        sdata = (st.get("data") or {}) if isinstance(st.get("data"), dict) else {}
        ov = sdata.get("overview") or {}
        if isinstance(ov, dict):
            cpu = ov.get("cpu") or {}
            if isinstance(cpu, dict):
                usage = _first_present_scalar(cpu.get("usage"), cpu.get("percent"), cpu.get("used"))
                if usage is not None:
                    lines.append(f"CPU: {usage}%")
            mem_o = ov.get("memory") or ov.get("mem") or {}
            if isinstance(mem_o, dict):
                mu = _first_present_scalar(mem_o.get("usage"), mem_o.get("percent"))
                if mu is not None:
                    lines.append(f"RAM: {mu}%")
            temp = ov.get("cpu_temp") or ov.get("temperature")
            if temp is not None:
                lines.append(f"CPU-Temp: {temp}")

    pools = snap.get("pools") if isinstance(snap.get("pools"), dict) else {}
    if pools.get("code") == 200:
        pr = (pools.get("data") or {}).get("result") if isinstance(pools.get("data"), dict) else []
        if isinstance(pr, list):
            lines.append("")
            lines.append(f"Storage-Pools: {len(pr)}")
            for p in pr[:6]:
                if not isinstance(p, dict):
                    continue
                name = p.get("name") or p.get("pool_name") or "?"
                status = p.get("status") or p.get("health") or ""
                vols = p.get("volumes") or []
                lines.append(f"  • {name}  status={status}  volumes={len(vols) if isinstance(vols, list) else 0}")

    disks = snap.get("disks") if isinstance(snap.get("disks"), dict) else {}
    if disks.get("code") == 200:
        dr = (disks.get("data") or {}).get("result") if isinstance(disks.get("data"), dict) else []
        if isinstance(dr, list):
            lines.append("")
            lines.append(f"Disks: {len(dr)}")
            for d in dr[:12]:
                if not isinstance(d, dict):
                    continue
                dn = d.get("name") or d.get("disk_name") or "?"
                temp = d.get("temperature") or d.get("temp")
                health = d.get("health") or d.get("status") or ""
                extra = f"  {temp}°C" if temp is not None else ""
                lines.append(f"  • {dn}{extra}  {health}")

    if len(lines) <= 2:
        lines.append("")
        lines.append("(Keine auswertbaren Felder — Rohdaten siehe JSON unten)")
    lines.append("")
    lines.append("--- JSON (Auszug) ---")
    try:
        brief = {k: snap.get(k) for k in ("sysinfo", "stat", "pools", "disks") if k in snap}
        lines.append(json.dumps(brief, indent=2, ensure_ascii=False)[:12000])
    except Exception:
        pass
    return "\n".join(lines)
