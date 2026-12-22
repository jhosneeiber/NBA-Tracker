import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

TOP_PLAYERS = [
    # Atlántico
    {"name": "Jayson Tatum", "team": "BOS"}, {"name": "Jaylen Brown", "team": "BOS"},
    {"name": "Jalen Brunson", "team": "NYK"}, {"name": "Karl-Anthony Towns", "team": "NYK"},
    {"name": "Tyrese Maxey", "team": "PHI"}, {"name": "Joel Embiid", "team": "PHI"},
    {"name": "Scottie Barnes", "team": "TOR"}, {"name": "RJ Barrett", "team": "TOR"},
    {"name": "Cam Thomas", "team": "BKN"}, {"name": "Nic Claxton", "team": "BKN"},
    # Central
    {"name": "Giannis Antetokounmpo", "team": "MIL"}, {"name": "Damian Lillard", "team": "MIL"},
    {"name": "Donovan Mitchell", "team": "CLE"}, {"name": "Darius Garland", "team": "CLE"},
    {"name": "Tyrese Haliburton", "team": "IND"}, {"name": "Pascal Siakam", "team": "IND"},
    {"name": "Coby White", "team": "CHI"}, {"name": "Josh Giddey", "team": "CHI"},
    {"name": "Cade Cunningham", "team": "DET"}, {"name": "Jalen Duren", "team": "DET"},
    # Sureste
    {"name": "Paolo Banchero", "team": "ORL"}, {"name": "Franz Wagner", "team": "ORL"},
    {"name": "Bam Adebayo", "team": "MIA"}, {"name": "Tyler Herro", "team": "MIA"},
    {"name": "Trae Young", "team": "ATL"}, {"name": "Jalen Johnson", "team": "ATL"},
    {"name": "LaMelo Ball", "team": "CHA"}, {"name": "Brandon Miller", "team": "CHA"},
    {"name": "Jordan Poole", "team": "WAS"}, {"name": "Alex Sarr", "team": "WAS"},
    # Noroeste
    {"name": "Shai Gilgeous-Alexander", "team": "OKC"}, {"name": "Jalen Williams", "team": "OKC"},
    {"name": "Nikola Jokic", "team": "DEN"}, {"name": "Jamal Murray", "team": "DEN"},
    {"name": "Anthony Edwards", "team": "MIN"}, {"name": "Julius Randle", "team": "MIN"},
    {"name": "Anfernee Simons", "team": "POR"}, {"name": "Shaedon Sharpe", "team": "POR"},
    {"name": "Lauri Markkanen", "team": "UTAH"}, {"name": "Keyonte George", "team": "UTAH"},
    # Pacífico
    {"name": "Stephen Curry", "team": "GSW"}, {"name": "Brandin Podziemski", "team": "GSW"},
    {"name": "Luka Doncic", "team": "LAL"}, {"name": "LeBron James", "team": "LAL"},
    {"name": "Kevin Durant", "team": "PHX"}, {"name": "Devin Booker", "team": "PHX"},
    {"name": "De'Aaron Fox", "team": "SAC"}, {"name": "Domantas Sabonis", "team": "SAC"},
    {"name": "James Harden", "team": "LAC"}, {"name": "Ivica Zubac", "team": "LAC"},
    # Suroeste
    {"name": "Victor Wembanyama", "team": "SAS"}, {"name": "Stephon Castle", "team": "SAS"},
    {"name": "Kyrie Irving", "team": "DAL"}, {"name": "Klay Thompson", "team": "DAL"},
    {"name": "Alperen Sengun", "team": "HOU"}, {"name": "Jalen Green", "team": "HOU"},
    {"name": "Ja Morant", "team": "MEM"}, {"name": "Jaren Jackson Jr.", "team": "MEM"},
    {"name": "Zion Williamson", "team": "NOP"}, {"name": "Trey Murphy III", "team": "NOP"},
]

CATEGORIES = [
    {"key": "PTS", "label": "Puntos"},
    {"key": "REB", "label": "Rebotes"},
    {"key": "AST", "label": "Asistencias"},
    {"key": "FG3M", "label": "Triples"},
]

HEADERS = {"User-Agent": "Mozilla/5.0 (NBA-Tracker/1.0)", "Accept": "application/json"}
SEARCH_URL = "https://site.web.api.espn.com/apis/common/v3/search?query={q}&limit=5&type=player"
GAMELOG_URL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog"


def fetch_json(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def get_athlete_id(name):
    q = urllib.parse.quote(name)
    data = fetch_json(SEARCH_URL.format(q=q))
    if not data:
        return None
    for item in data.get("items", []):
        if item.get("sport") == "basketball" and item.get("league") == "nba":
            aid = item.get("id")
            if aid:
                return str(aid)
    items = data.get("items", [])
    return str(items[0]["id"]) if items and items[0].get("id") else None


def parse_num(val):
    if val is None:
        return 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else 0.0


def extract_games(gamelog_data, limit=5):
    if not isinstance(gamelog_data, dict):
        return []
    labels = [str(x).upper() for x in (gamelog_data.get("labels") or gamelog_data.get("names") or [])]
    events_meta = gamelog_data.get("events") or {}
    rows = []

    def walk(node):
        if isinstance(node, dict):
            if "stats" in node and isinstance(node["stats"], list):
                rows.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(gamelog_data.get("seasonTypes") or gamelog_data.get("entries") or gamelog_data)

    parsed = []
    for r in rows:
        stats = r.get("stats", [])
        if not stats:
            continue
        eid = str(r.get("eventId") or r.get("id") or "")
        ev = events_meta.get(eid, {}) if isinstance(events_meta, dict) else {}
        date_str = str(ev.get("gameDate") or r.get("gameDate") or "")[:10]
        opp = ev.get("opponent") or {}
        opp_abbr = opp.get("abbreviation") or ev.get("atVs") or "NBA"
        matchup = str(ev.get("matchup") or opp_abbr)

        row_map = {}
        for i, lbl in enumerate(labels):
            if i < len(stats):
                row_map[lbl] = stats[i]

        pts = parse_num(row_map.get("PTS"))
        reb = parse_num(row_map.get("REB"))
        ast = parse_num(row_map.get("AST"))
        fg3m = parse_num(row_map.get("3PM") or str(row_map.get("3PT", "0")).split("-")[0])

        parsed.append({
            "date": date_str,
            "matchup": matchup,
            "PTS": pts,
            "REB": reb,
            "AST": ast,
            "FG3M": fg3m,
        })

    return parsed[:limit]


def main():
    alerts = []

    for item in TOP_PLAYERS:
        aid = get_athlete_id(item["name"])
        if not aid:
            continue
        gl = fetch_json(GAMELOG_URL.format(aid=aid))
        time.sleep(0.25)
        games_raw = extract_games(gl, limit=5)
        if len(games_raw) < 3:
            continue

        for cat in CATEGORIES:
            key = cat["key"]
            vals = [g[key] for g in games_raw]
            avg = round(sum(vals) / len(vals), 1)
            if avg <= 0.5:
                continue

            streak = 0
            for v in vals:
                if v < avg:
                    streak += 1
                else:
                    break

            if streak >= 1:
                games = [
                    {
                        "date": g["date"],
                        "matchup": g["matchup"],
                        "value": int(g[key]) if float(g[key]).is_integer() else g[key],
                        "hit": g[key] >= avg,
                    }
                    for g in games_raw
                ]
                missed = games[:streak]
                missed_str = ", ".join(f"{g['matchup']} ({g['date']}): {g['value']}" for g in missed)
                prob = min(84, max(52, 54 + streak * 9))

                alerts.append({
                    "player": item["name"],
                    "team": item["team"],
                    "category": cat["label"],
                    "avg": avg,
                    "streak": streak,
                    "probability": prob,
                    "last_games": games,
                    "description": f"Últimos juegos: {missed_str}.",
                    "reason": f"Lleva {streak} partido(s) bajo su promedio de {avg}",
                })

        print(f"OK {item['name']} (id={aid})")

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "total_alerts": len(alerts),
        "alerts": sorted(alerts, key=lambda x: (-x["streak"], -x["probability"])),
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Generadas {len(alerts)} alertas en data.json")


if __name__ == "__main__":
    main()
