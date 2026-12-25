import json
import re
import time
import urllib.request
from datetime import datetime, timezone

CATEGORIES = [
    {"key": "PTS", "label": "Puntos"},
    {"key": "REB", "label": "Rebotes"},
    {"key": "AST", "label": "Asistencias"},
    {"key": "FG3M", "label": "Triples"},
]

HEADERS = {"User-Agent": "Mozilla/5.0 (NBA-Tracker/1.0)", "Accept": "application/json"}
TEAMS_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams?limit=40"
SCHEDULE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/schedule"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={eid}"
GAMELOG_URL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog"
SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"


def fetch_json(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def norm_team(abbr):
    mapping = {
        "GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP",
        "WSH": "WAS", "UTAH": "UTA", "PHO": "PHX", "BRK": "BKN",
    }
    a = str(abbr or "").upper().strip()
    return mapping.get(a, a)


def get_all_teams():
    data = fetch_json(TEAMS_URL)
    teams = []
    if not data:
        return teams
    for sp in data.get("sports", []):
        for lg in sp.get("leagues", []):
            for entry in lg.get("teams", []):
                t = entry.get("team", {})
                tid = t.get("id")
                abbr = norm_team(t.get("abbreviation"))
                if tid and abbr:
                    teams.append({"id": str(tid), "abbr": abbr})
    return teams


def get_last_completed_event_id(team_id):
    data = fetch_json(SCHEDULE_URL.format(tid=team_id))
    if not data:
        return None
    events = data.get("events", [])
    completed = []
    for ev in events:
        status = (ev.get("competitions") or [{}])[0].get("status", {}).get("type", {})
        if status.get("completed") is True or status.get("name") == "STATUS_FINAL":
            completed.append(ev)
    if not completed:
        return None
    completed.sort(key=lambda x: str(x.get("date", "")))
    return str(completed[-1].get("id"))


def get_starters_from_event(event_id, team_abbr):
    data = fetch_json(SUMMARY_URL.format(eid=event_id))
    starters = []
    if not data:
        return starters
    players_groups = data.get("boxscore", {}).get("players", [])
    for group in players_groups:
        g_abbr = norm_team(group.get("team", {}).get("abbreviation"))
        if g_abbr != team_abbr:
            continue
        stats_blocks = group.get("statistics", [])
        if not stats_blocks:
            continue
        for a in stats_blocks[0].get("athletes", []):
            if a.get("starter") is True:
                ath = a.get("athlete", {})
                aid = ath.get("id")
                name = ath.get("displayName") or ath.get("shortName")
                if aid and name:
                    starters.append({"id": str(aid), "name": name, "team": team_abbr})
    return starters[:5]


def get_today_matchups():
    data = fetch_json(SCOREBOARD_URL)
    matchups = {}
    if not data or not isinstance(data.get("events"), list):
        return matchups

    for ev in data["events"]:
        comps = ev.get("competitions", [])
        if not comps:
            continue
        competitors = comps[0].get("competitors", [])
        if len(competitors) != 2:
            continue

        c1, c2 = competitors[0], competitors[1]
        t1 = norm_team(c1.get("team", {}).get("abbreviation"))
        t2 = norm_team(c2.get("team", {}).get("abbreviation"))
        r1 = (c1.get("records") or [{}])[0].get("summary", "")
        r2 = (c2.get("records") or [{}])[0].get("summary", "")
        h1 = c1.get("homeAway") == "home"
        h2 = c2.get("homeAway") == "home"

        if t1 and t2:
            matchups[t1] = {"opp": t2, "is_home": h1, "team_record": r1, "opp_record": r2}
            matchups[t2] = {"opp": t1, "is_home": h2, "team_record": r2, "opp_record": r1}

    return matchups


def parse_num(val):
    if val is None:
        return 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else 0.0


def extract_games(gamelog_data, limit=10):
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
        opp_abbr = norm_team(opp.get("abbreviation") or ev.get("atVs") or "NBA")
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
            "opp": opp_abbr,
            "PTS": pts,
            "REB": reb,
            "AST": ast,
            "FG3M": fg3m,
        })

    return parsed[:limit]


def build_scouting_text(player, team, cat_label, avg, streak, last_5, today_info, h2h_games, key):
    suggested = max(1, int(avg - 0.5)) if cat_label != "Triples" else max(1, int(avg))
    vals_recent = [str(int(g[key]) if float(g[key]).is_integer() else g[key]) for g in last_5[:3]]
    recent_str = ", ".join(vals_recent)

    prob = 54 + streak * 8
    parts = [
        f"{player} ({team}) promedia {avg} {cat_label.lower()} y llega con {streak} juego(s) seguidos bajo su promedio (últimos 3: {recent_str})."
    ]

    opp = None
    if today_info:
        opp = today_info["opp"]
        loc = "en casa" if today_info["is_home"] else "de visita"
        rec_t = f" ({today_info['team_record']})" if today_info.get("team_record") else ""
        rec_o = f" ({today_info['opp_record']})" if today_info.get("opp_record") else ""
        parts.append(f"Hoy juega {loc}{rec_t} contra {opp}{rec_o}.")
        if today_info["is_home"]:
            prob += 3
    else:
        parts.append("Sin partido cargado hoy en el scoreboard.")

    h2h_avg = None
    if opp and h2h_games:
        h2h_vals = [g[key] for g in h2h_games]
        h2h_avg = round(sum(h2h_vals) / len(h2h_vals), 1)
        hits = sum(1 for v in h2h_vals if v >= suggested)
        parts.append(
            f"En sus últimos {len(h2h_games)} cruce(s) vs {opp} promedió {h2h_avg} {cat_label.lower()} (superó {suggested}+ en {hits}/{len(h2h_games)})."
        )
        if h2h_avg >= suggested:
            prob += 6
        else:
            prob -= 4

    prob = min(84, max(50, int(prob)))
    parts.append(f"Lectura conservadora: al menos {suggested} {cat_label.lower()} ({prob}% estimado por tendencia + H2H).")

    return " ".join(parts), {
        "next_opponent": opp,
        "is_home": today_info["is_home"] if today_info else None,
        "team_record": today_info.get("team_record") if today_info else None,
        "opp_record": today_info.get("opp_record") if today_info else None,
        "h2h_count": len(h2h_games),
        "h2h_avg": h2h_avg,
        "suggested_line": suggested,
        "model_prob": prob,
    }


def main():
    alerts = []
    today_matchups = get_today_matchups()
    teams = get_all_teams()
    print(f"Equipos encontrados: {len(teams)}")

    seen_ids = set()
    event_cache = {}
    players = []

    for t in teams:
        eid = get_last_completed_event_id(t["id"])
        if not eid:
            continue
        if eid not in event_cache:
            event_cache[eid] = True
            time.sleep(0.1)
        starters = get_starters_from_event(eid, t["abbr"])
        for s in starters:
            if s["id"] not in seen_ids:
                seen_ids.add(s["id"])
                players.append(s)
        print(f"Titulares {t['abbr']}: {len(starters)}")

    print(f"Total titulares a revisar: {len(players)}")

    for item in players:
        gl = fetch_json(GAMELOG_URL.format(aid=item["id"]))
        time.sleep(0.1)
        games_all = extract_games(gl, limit=82)
        if len(games_all) < 3:
            continue

        last_5 = games_all[:5]
        team_key = norm_team(item["team"])
        today_info = today_matchups.get(team_key)
        opp_today = today_info["opp"] if today_info else None
        h2h_games = [g for g in games_all if opp_today and g.get("opp") == opp_today]

        def calc_window(games_slice, key, streak_bonus=8, today_info=None, h2h_games=None):
            if not games_slice:
                return None
            vals = [g[key] for g in games_slice]
            avg = round(sum(vals) / len(vals), 1)
            if avg <= 0.5:
                return None
            streak = 0
            for v in vals:
                if v < avg:
                    streak += 1
                else:
                    break
            suggested = max(1, int(avg - 0.5)) if key != "FG3M" else max(1, int(avg))
            prob = 54 + streak * streak_bonus
            if today_info and today_info.get("is_home"):
                prob += 3
            if h2h_games:
                h2h_vals = [g[key] for g in h2h_games]
                if h2h_vals:
                    h2h_avg = sum(h2h_vals) / len(h2h_vals)
                    prob += 6 if h2h_avg >= suggested else -4
            prob = min(84, max(50, int(prob)))
            return {
                "avg": avg,
                "streak": streak,
                "probability": prob,
                "suggested_line": suggested,
                "games_count": len(games_slice),
            }

        for cat in CATEGORIES:
            key = cat["key"]
            vals = [g[key] for g in last_5]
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
                    for g in last_5
                ]

                desc, ai_ctx = build_scouting_text(
                    item["name"], item["team"], cat["label"], avg, streak, last_5, today_info, h2h_games, key
                )
                windows = {
                    "l5": calc_window(games_all[:5], key, 8, today_info, h2h_games),
                    "l10": calc_window(games_all[:10], key, 8, today_info, h2h_games),
                    "l15": calc_window(games_all[:15], key, 8, today_info, h2h_games),
                    "l20": calc_window(games_all[:20], key, 8, today_info, h2h_games),
                    "season": calc_window(games_all, key, 8, today_info, h2h_games),
                }

                alerts.append({
                    "player": item["name"],
                    "team": item["team"],
                    "category": cat["label"],
                    "avg": avg,
                    "streak": streak,
                    "probability": ai_ctx["model_prob"],
                    "last_games": games,
                    "description": desc,
                    "reason": f"Lleva {streak} partido(s) bajo su promedio de {avg}",
                    "ai_context": ai_ctx,
                    "windows": windows,
                })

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
