#!/usr/bin/env python3
"""Se connecte à l'ENT CESI, récupère les séances et génère un fichier .ics
(calendrier iCalendar) que Google Agenda peut lire via une URL.

Les identifiants sont lus depuis les variables d'environnement
ENT_EMAIL / ENT_PASSWORD (voir les GitHub Secrets dans le workflow).
"""
import argparse
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from icalendar import Calendar, Event


# ===================== CONFIG =====================
CODE_PERSONNE = os.environ.get("ENT_CODE_PERSONNE", "2563611")
BASE_URL = "https://ent.cesi.fr/api/seance/all"
WAYF_URL = "https://ent.cesi.fr/identification/wayf"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "Chrome/155.0.0.0 Safari/537.36"
)
PARIS = ZoneInfo("Europe/Paris")
CAL_NAME = os.environ.get("ENT_CAL_NAME", "Planning CESI")
# ==================================================


# ---------------------------------------------------------------- identifiants
def load_credentials() -> tuple[str, str]:
    email = os.environ.get("ENT_EMAIL", "").strip()
    password = os.environ.get("ENT_PASSWORD", "")
    if not email or not password:
        sys.exit("Identifiants manquants : définis ENT_EMAIL / ENT_PASSWORD.")
    return email, password


# ---------------------------------------------------------------- connexion SAML
class FormParser(HTMLParser):
    """Extrait les <form> et leurs <input> d'une page HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict] = []
        self._cur: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._cur = {"action": a.get("action") or "", "fields": []}
            self.forms.append(self._cur)
        elif tag == "input" and self._cur is not None and a.get("name"):
            self._cur["fields"].append(
                (a["name"], a.get("value") or "", (a.get("type") or "text").lower())
            )

    def handle_endtag(self, tag):
        if tag == "form":
            self._cur = None


def find_form(page_html: str, predicate) -> dict | None:
    parser = FormParser()
    parser.feed(page_html)
    for form in parser.forms:
        if predicate({name for name, _, _ in form["fields"]}):
            return form
    return None


def submit_form(session: requests.Session, page_url: str, form: dict, overrides: dict):
    data = {}
    for name, value, ftype in form["fields"]:
        if ftype in ("submit", "button", "checkbox", "radio", "image"):
            continue
        data[name] = value
    data.update(overrides)
    r = session.post(urljoin(page_url, form["action"]), data=data, timeout=30)
    r.raise_for_status()
    return r


def login(session: requests.Session, email: str, password: str) -> None:
    """ENT WAYF -> ADFS (sts.viacesi.fr) -> retour SAML vers l'ENT."""
    r = session.get(WAYF_URL, timeout=30)
    r.raise_for_status()
    form = find_form(r.text, lambda names: "login" in names)
    if form is None:
        sys.exit("Page de connexion de l'ENT inattendue (le site a peut-être changé).")
    r = submit_form(session, r.url, form, {"login": email})

    password_sent = False
    for _ in range(8):  # sauts SAML successifs (auto-submit)
        form = find_form(
            r.text,
            lambda names: "Password" in names
            or "SAMLRequest" in names
            or "SAMLResponse" in names,
        )
        if form is None:
            break
        names = {name for name, _, _ in form["fields"]}
        if "Password" in names:
            if password_sent:
                sys.exit(
                    "Connexion refusée : e-mail ou mot de passe incorrect "
                    "(ou double authentification demandée)."
                )
            password_sent = True
            r = submit_form(
                session,
                r.url,
                form,
                {
                    "UserName": email,
                    "Password": password,
                    "AuthMethod": "FormsAuthentication",
                },
            )
        else:
            r = submit_form(session, r.url, form, {})

    has_session = any(c.name == "JSESSIONID" for c in session.cookies)
    if not password_sent or not has_session:
        sys.exit("Connexion à l'ENT impossible : le déroulé de connexion a changé ou a échoué.")


# ---------------------------------------------------------------- planning
class WeekUnavailable(Exception):
    """Une semaine n'a pas pu être récupérée (réponse inattendue de l'ENT)."""


def fetch_week(session: requests.Session, start: date, end: date) -> list[dict]:
    params = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "codePersonne": CODE_PERSONNE,
        "_": int(time.time() * 1000),
    }
    headers = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Referer": "https://ent.cesi.fr/mon-emploi-du-temps",
        "X-Requested-With": "XMLHttpRequest",
    }
    r = session.get(
        BASE_URL, params=params, headers=headers, allow_redirects=False, timeout=20
    )
    if r.status_code in (301, 302, 303, 307, 308, 401, 403) or "json" not in r.headers.get(
        "Content-Type", ""
    ):
        raise WeekUnavailable(f"réponse inattendue (statut {r.status_code})")
    r.raise_for_status()
    return r.json()


def fetch_week_safe(
    session: requests.Session, start: date, end: date, email: str, password: str
) -> list[dict]:
    """Récupère une semaine ; en cas d'échec, tente une reconnexion puis réessaie."""
    try:
        return fetch_week(session, start, end)
    except WeekUnavailable:
        try:
            login(session, email, password)  # la session a peut-être expiré
        except SystemExit:
            raise WeekUnavailable("reconnexion impossible")
        return fetch_week(session, start, end)  # peut relever WeekUnavailable à nouveau


def dedupe(events: list[dict]) -> list[dict]:
    """Évite les doublons si l'ENT renvoie la même séance sous plusieurs codes."""
    seen, out = set(), []
    for ev in events:
        key = (ev["start"], ev["end"], ev.get("title"), ev.get("matiere"))
        if key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out


# ---------------------------------------------------------------- iCalendar
def parse_dt(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PARIS)
    return dt


def event_to_vevent(ev: dict) -> Event:
    vev = Event()
    title = ev.get("title") or "Cours"
    salles = ", ".join(s["nomSalle"] for s in (ev.get("salles") or []))
    profs = ", ".join(
        f"{i.get('prenom', '')} {i.get('nom', '')}".strip()
        for i in (ev.get("intervenants") or [])
    )
    matiere = ev.get("matiere") or ""

    vev.add("uid", f"{ev['code']}-{ev['start']}@cesi-planning")
    vev.add("summary", title)

    if ev.get("allDay"):
        vev.add("dtstart", parse_dt(ev["start"]).date())
        vev.add("dtend", parse_dt(ev["end"]).date())
    else:
        vev.add("dtstart", parse_dt(ev["start"]))
        vev.add("dtend", parse_dt(ev["end"]))

    if salles:
        vev.add("location", salles)

    desc = []
    if matiere:
        desc.append(f"Matière : {matiere}")
    if profs:
        desc.append(f"Intervenant : {profs}")
    if salles:
        desc.append(f"Salle : {salles}")
    if desc:
        vev.add("description", "\n".join(desc))

    now = datetime.now(timezone.utc)
    vev.add("dtstamp", now)
    vev.add("last-modified", now)
    return vev


def build_calendar(events: list[dict]) -> Calendar:
    cal = Calendar()
    cal.add("prodid", "-//CESI Planning ICS//FR//")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", CAL_NAME)
    cal.add("x-wr-timezone", "Europe/Paris")
    for ev in events:
        cal.add_component(event_to_vevent(ev))
    # Ajoute le VTIMEZONE Europe/Paris si la version d'icalendar le permet.
    try:
        cal.add_missing_timezones()
    except Exception:
        pass
    return cal


# ---------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--weeks-ahead",
        type=int,
        default=int(os.environ.get("ENT_WEEKS_AHEAD", "8")),
        help="nombre de semaines à venir à récupérer",
    )
    parser.add_argument(
        "--weeks-back",
        type=int,
        default=int(os.environ.get("ENT_WEEKS_BACK", "1")),
        help="nombre de semaines passées à conserver",
    )
    parser.add_argument(
        "--out",
        default=os.environ.get("ENT_ICS_OUT", "public/planning.ics"),
        help="chemin du fichier .ics à écrire",
    )
    args = parser.parse_args()

    email, password = load_credentials()
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9"})
    login(session, email, password)
    print("Connecté à l'ENT")

    today = date.today()
    monday = today - timedelta(days=today.weekday())

    all_events: list[dict] = []
    failures = 0
    for w in range(-args.weeks_back, args.weeks_ahead):
        start = monday + timedelta(weeks=w)
        end = start + timedelta(days=6)
        try:
            week_events = fetch_week_safe(session, start, end, email, password)
        except WeekUnavailable as e:
            failures += 1
            print(f"Semaine du {start} ignorée : {e}")
            continue
        all_events.extend(week_events)
        print(f"Semaine du {start} : {len(week_events)} séance(s)")

    events = dedupe(all_events)
    if not events:
        sys.exit(
            "Aucune séance récupérée (la session ENT semble invalide dès le départ) ; "
            "le fichier .ics n'est pas réécrit."
        )
    if failures:
        print(f"Attention : {failures} semaine(s) ignorée(s).")

    cal = build_calendar(events)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(cal.to_ical())
    print(f"Terminé : {len(events)} séance(s) écrite(s) dans {out_path}")


if __name__ == "__main__":
    main()