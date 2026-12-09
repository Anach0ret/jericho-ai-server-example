"""Сайты по HTTPS — стандартными `http.client` и `ssl`: код ответа, время и срок сертификата."""

from __future__ import annotations

import http.client
import ssl
import time
from collections.abc import Callable

from jericho_server.skills.server.entities import SiteState


class HttpsSites:
    """Запрос `HEAD /` к каждому сайту. Сертификат проверяется по-настоящему: просроченный — это ошибка, а не ответ."""

    DAY = 86_400

    def __init__(self, timeout: float = 10.0, clock: Callable[[], float] = time.time) -> None:
        self._timeout = timeout
        self._clock = clock
        self._context = ssl.create_default_context()

    def check(self, site: str) -> SiteState:
        started = time.monotonic()
        connection = http.client.HTTPSConnection(site, timeout=self._timeout, context=self._context)
        try:
            connection.request("HEAD", "/", headers={"User-Agent": "jericho-server"})
            status = connection.getresponse().status
            certificate = connection.sock.getpeercert() if isinstance(connection.sock, ssl.SSLSocket) else None
        except (OSError, http.client.HTTPException) as error:      # ssl.SSLError — тоже OSError
            return SiteState(site, error=f"{type(error).__name__}: {error}"[:200])
        finally:
            connection.close()
        return SiteState(site, status, round((time.monotonic() - started) * 1000), self._days_left(certificate))

    def _days_left(self, certificate: object) -> int | None:
        expires = certificate.get("notAfter") if isinstance(certificate, dict) else None
        if not isinstance(expires, str):
            return None
        return int((ssl.cert_time_to_seconds(expires) - self._clock()) // self.DAY)
