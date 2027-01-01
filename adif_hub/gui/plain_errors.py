"""Turn technical error texts into something with a next step.

The original text stays in the log.
"""

from __future__ import annotations

import re

_RULES = (
    (r"Name or service not known|Errno -[235]\b|getaddrinfo|name resolution",
     "Server nicht gefunden – Internetverbindung und Adresse prüfen"),
    (r"Network is unreachable|No route to host",
     "Keine Netzwerkverbindung"),
    (r"timed? ?out",
     "Zeitüberschreitung – der Server antwortet nicht"),
    (r"CERTIFICATE_VERIFY_FAILED",
     "Zertifikat des Servers ungültig – Adresse und Uhrzeit prüfen"),
    (r"Can't connect to MySQL",
     "Keine Verbindung zu CQRLOG – läuft es? Host und Port prüfen"),
    (r"Connection refused",
     "Verbindung abgelehnt – läuft das Programm? Adresse und Port prüfen"),
    (r"HTTP Error 40[13]|Access denied",
     "Zugang abgelehnt – Benutzername, Passwort oder API-Key prüfen"),
    (r"HTTP Error 5\d\d",
     "Störung beim Dienst – später erneut versuchen"),
)


def plain_error(detail: str) -> str:
    for pattern, text in _RULES:
        if re.search(pattern, detail, re.IGNORECASE):
            return text
    return detail
