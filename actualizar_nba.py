import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

CATEGORIES = [
    {"key": "PTS", "label": "Puntos"},
    {"key": "REB", "label": "Rebotes"},
    {"key": "AST", "label": "Asistencias"},
    {"key": "FG3M", "label": "Triples"},
]
CAT_LABEL_TO_KEY = {c["label"]: c["key"] for c in CATEGORIES}

# Umbrales mínimos de promedio L10 para generar alerta
MIN_CAT_AVG = {
    "PTS": 8.0,
    "AST": 4.0,
    "REB": 4.0,
    "FG3M": 2.2,
}

# Umbrales mínimos para mostrar rango estimado (cantidades elevadas)
HIGH_VOLUME_THRESHOLDS = {
    "PTS": 15.0,
    "REB": 6.0,
    "AST": 5.0,
    "FG3M": 2.0,
}

# Perfil opcional por rol/franquicia
ROLE_PROFILES = {
    "LeBron James": {"core": ["PTS", "REB", "AST"], "franchise": True},
    "Luka Doncic": {"core": ["PTS", "REB", "AST", "FG3M"], "franchise": True},
    "Trae Young": {"core": ["AST", "PTS"], "franchise": True},
    "Victor Wembanyama": {"core": ["PTS", "REB"], "franchise": True},
    "Zion Williamson": {"core": ["PTS", "REB"], "franchise": True},
}

HEADERS = {"User-Agent": "Mozilla/5.0 (NBA-Tracker/1.0)", "Accept": "application/json"}
TEAMS_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams?limit=40"
SCHEDULE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/schedule"
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={eid}"
GAMELOG_URL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/gamelog"
SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={date_str}"
PICKS_HISTORY_FILE = "picks_history.json"

# Zona horaria de referencia (Venezuela: UTC-4)
LOCAL_TZ = timezone(timedelta(hours=-4))


def fetch_json(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def norm_team(abbr):
    mapping = {
        "GS": "GSW", "NY": "NYK", "SA": "SAS",
        "NO": "NOP", "WSH": "WAS", "UTAH": "UTA", "PHO": "PHX",
        "BRK": "BKN",
    }
    a = str(abbr or "").upper().strip()
    return mapping.get(a, a)


def get_role_meta(player_name, key):
    prof = ROLE_PROFILES.get(player_name)
    if not prof:
        return {"role_fit": "normal", "is_franchise": False, "score_delta": 0}
    in_core = key in prof.get("core", [])
    is_franchise = bool(prof.get("franchise"))
    delta = (8 if in_core else -12) + (5 if is_franchise else 0)
    return {
        "role_fit": "natural" if in_core else "secundario",
        "is_franchise": is_franchise,
        "score_delta": delta,
    }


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


def get_today_matchups(now_utc):
    local_today = now_utc.astimezone(LOCAL_TZ).strftime("%Y%m%d")
    data = fetch_json(SCOREBOARD_URL.format(date_str=local_today))
    matchups = {}
    if not data or not isinstance(data.get("events"), list):
        return matchups

    for ev in data["events"]:
        comps = ev.get("competitions", [])
        if not comps:
            continue
        comp = comps[0]
        status_type = comp.get("status", {}).get("type", {})
        state = str(status_type.get("state", "")).lower()
        completed = status_type.get("completed") is True or status_type.get("name") == "STATUS_FINAL"

        # Ignorar partidos ya terminados para que no salgan como "Juega hoy"
        if completed or state == "post":
            continue

        competitors = comp.get("competitors", [])
        if len(competitors) != 2:
            continue

        game_iso = str(ev.get("date") or comp.get("date") or "").strip()
        c1, c2 = competitors[0], competitors[1]
        t1 = norm_team(c1.get("team", {}).get("abbreviation"))
        t2 = norm_team(c2.get("team", {}).get("abbreviation"))
        r1 = (c1.get("records") or [{}])[0].get("summary", "")
        r2 = (c2.get("records") or [{}])[0].get("summary", "")
        h1 = c1.get("homeAway") == "home"
        h2 = c2.get("homeAway") == "home"

        if t1 and t2:
            matchups[t1] = {
                "opp": t2,
                "is_home": h1,
                "team_record": r1,
                "opp_record": r2,
                "game_iso": game_iso,
                "game_state": state,
            }
            matchups[t2] = {
                "opp": t1,
                "is_home": h2,
                "team_record": r2,
                "opp_record": r1,
                "game_iso": game_iso,
                "game_state": state,
            }
    return matchups


def parse_num(val):
    if val is None:
        return 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else 0.0


def parse_iso_dt(raw_str):
    if not raw_str:
        return None
    s = str(raw_str).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def extract_games(gamelog_data, limit=82):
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
    seen_keys = set()

    for r in rows:
        stats = r.get("stats", [])
        if not stats:
            continue
        eid = str(r.get("eventId") or r.get("id") or "").strip()
        ev = events_meta.get(eid, {}) if isinstance(events_meta, dict) else {}
        raw_dt = str(ev.get("gameDate") or r.get("gameDate") or "").strip()
        date_str = raw_dt[:10]
        opp = ev.get("opponent") or {}
        opp_abbr = norm_team(opp.get("abbreviation") or ev.get("atVs") or "NBA")
        matchup = str(ev.get("matchup") or opp_abbr)

        dedup_key = eid if eid else f"{date_str}|{opp_abbr}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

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
            "game_dt_iso": raw_dt,
            "matchup": matchup,
            "opp": opp_abbr,
            "PTS": pts,
            "REB": reb,
            "AST": ast,
            "FG3M": fg3m,
        })

    parsed.sort(key=lambda g: g.get("game_dt_iso") or g.get("date") or "", reverse=True)
    return parsed[:limit]


def compute_rest_and_return(games_all, now_utc):
    dts = [dt for dt in (parse_iso_dt(g.get("game_dt_iso") or g.get("date")) for g in games_all) if dt is not None]
    if not dts:
        return {
            "rest_hours": None,
            "last_game_iso": None,
            "returning_from_absence": False,
            "gap_days": 0,
        }

    est_end_dt = dts[0] + timedelta(hours=2.5)
    diff_seconds = (now_utc - est_end_dt).total_seconds()
    rest_hours = max(0, int(diff_seconds // 3600))

    recent_gap_days = (dts[0].date() - dts[1].date()).days if len(dts) >= 2 else 0
    rest_days_approx = rest_hours // 24
    returning_from_absence = (rest_hours >= 144) or (recent_gap_days >= 7)

    return {
        "rest_hours": rest_hours,
        "last_game_iso": est_end_dt.isoformat(),
        "returning_from_absence": returning_from_absence,
        "gap_days": max(rest_days_approx, recent_gap_days),
    }


def compute_line_recommendation(key, avg, games_slice):
    suggested = max(1, int(avg - 0.5)) if key != "FG3M" else max(1, int(avg))
    threshold = HIGH_VOLUME_THRESHOLDS.get(key, 999.0)
    is_high_volume = avg >= threshold

    if not is_high_volume:
        return {
            "suggested_line": suggested,
            "line_mode": "min",
            "range_low": None,
            "range_high": None,
        }

    vals = [g[key] for g in games_slice] if games_slice else [avg]
    mean_v = sum(vals) / len(vals)
    variance = sum((v - mean_v) ** 2 for v in vals) / len(vals)
    spread = max(1.0, min(4.0, (variance ** 0.5) * 0.65))

    if key == "PTS":
        low = max(1, int(round(avg - spread - 1.5)))
        high = max(low + 2, int(round(avg - 0.5)))
    elif key == "REB":
        low = max(1, int(round(avg - spread - 0.8)))
        high = max(low + 1, int(round(avg - 0.5)))
    elif key == "AST":
        low = max(1, int(round(avg - spread - 0.7)))
        high = max(low + 1, int(round(avg - 0.5)))
    else:
        low = max(1, int(round(avg - 1.0)))
        high = max(low + 1, int(round(avg)))

    return {
        "suggested_line": low,
        "line_mode": "range",
        "range_low": low,
        "range_high": high,
    }


def build_scouting_text(player, team, cat_label, avg, streak, last_10, today_info, h2h_games, key, rest_info, role_meta):
    rec = compute_line_recommendation(key, avg, last_10)
    suggested = rec["suggested_line"]
    prob = 54 + streak * 6 + role_meta.get("score_delta", 0)

    parts = [
        f"{player} ({team}) promedia {avg} {cat_label.lower()} en sus últimos {len(last_10)} juegos y llega con {streak} bajo su promedio."
    ]

    if rest_info["returning_from_absence"]:
        parts.append("Alerta: posible regreso tras ausencia/lesión.")
        prob -= 6
    if rest_info["rest_hours"] is not None:
        parts.append(f"{rest_info['rest_hours']} h de descanso.")

    opp = None
    next_game_iso = None
    game_state = None
    matchup_label = None
    if today_info:
        opp = today_info["opp"]
        next_game_iso = today_info.get("game_iso")
        game_state = today_info.get("game_state")
        is_home = bool(today_info["is_home"])
        loc = "en casa" if is_home else "de visita"
        matchup_label = f"vs {opp} (Casa)" if is_home else f"@ {opp} (Visita)"
        rec_t = f" ({today_info['team_record']})" if today_info.get("team_record") else ""
        rec_o = f" ({today_info['opp_record']})" if today_info.get("opp_record") else ""
        parts.append(f"Hoy juega {loc}{rec_t} contra {opp}{rec_o}.")
        if is_home:
            prob += 3
    else:
        parts.append("Sin partido pendiente hoy en el scoreboard.")

    h2h_avg = None
    if opp and h2h_games:
        h2h_vals = [g[key] for g in h2h_games]
        h2h_avg = round(sum(h2h_vals) / len(h2h_vals), 1)
        parts.append(f"En sus últimos {len(h2h_games)} cruce(s) vs {opp} promedió {h2h_avg} {cat_label.lower()}.")
        if h2h_avg >= suggested:
            prob += 6
        else:
            prob -= 4

    prob = min(84, max(50, int(prob)))

    if rec["line_mode"] == "range":
        parts.append(
            f"Lectura analista: entre {rec['range_low']} y {rec['range_high']} {cat_label.lower()} esperados ({prob}% estimado)."
        )
    else:
        parts.append(f"Lectura analista: al menos {suggested} {cat_label.lower()}.")

    return " ".join(parts), {
        "next_opponent": opp,
        "next_game_iso": next_game_iso,
        "game_state": game_state,
        "is_home": today_info["is_home"] if today_info else None,
        "matchup_label": matchup_label,
        "team_record": today_info.get("team_record") if today_info else None,
        "opp_record": today_info.get("opp_record") if today_info else None,
        "h2h_count": len(h2h_games),
        "h2h_avg": h2h_avg,
        "suggested_line": suggested,
        "line_mode": rec["line_mode"],
        "range_low": rec["range_low"],
        "range_high": rec["range_high"],
        "model_prob": prob,
        "role_fit": role_meta.get("role_fit", "normal"),
        "is_franchise": role_meta.get("is_franchise", False),
    }


def calc_window(games_slice, key, streak_bonus=6, today_info=None, h2h_games=None, cap_streak=None, score_delta=0):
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
    if cap_streak is not None:
        streak = min(streak, cap_streak)
    rec = compute_line_recommendation(key, avg, games_slice)
    suggested = rec["suggested_line"]
    prob = 54 + streak * streak_bonus + score_delta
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
        "line_mode": rec["line_mode"],
        "range_low": rec["range_low"],
        "range_high": rec["range_high"],
        "games_count": len(games_slice),
    }


def load_picks_history():
    try:
        with open(PICKS_HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("pending", {})
                data.setdefault("settled", [])
                return data
    except Exception:
        pass
    return {"pending": {}, "settled": []}


def save_picks_history(history):
    with open(PICKS_HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def pick_key(player, category, game_date):
    return f"{player}|{category}|{game_date}"


def update_picks_history(history, alerts, players_games, local_today_str, now_utc):
    pending = history.get("pending", {})
    settled = history.get("settled", [])
    settled_keys = {s.get("key") for s in settled if s.get("key")}

    # 1. Registrar picks de hoy que juegan hoy
    for a in alerts:
        if not a.get("plays_today"):
            continue
        ctx = a.get("ai_context") or {}
        line = ctx.get("suggested_line")
        if line is None:
            continue
        key = pick_key(a["player"], a["category"], local_today_str)
        if key not in settled_keys and key not in pending:
            pending[key] = {
                "key": key,
                "player": a["player"],
                "team": a["team"],
                "category": a["category"],
                "date": local_today_str,
                "opp": ctx.get("next_opponent"),
                "matchup_label": ctx.get("matchup_label"),
                "line": line,
                "line_mode": ctx.get("line_mode", "min"),
                "range_low": ctx.get("range_low"),
                "range_high": ctx.get("range_high"),
                "prob": a.get("probability"),
                "avg": a.get("avg"),
                "created_at_utc": now_utc.isoformat(),
            }

    # 2. Liquidar picks pendientes cuando aparezca partido jugado
    still_pending = {}
    for key, p in pending.items():
        if key in settled_keys:
            continue
        games = players_games.get(p["player"], [])
        cat_key = CAT_LABEL_TO_KEY.get(p["category"])
        matched_game = None

        for g in games:
            g_date = str(g.get("date") or "")
            g_opp = str(g.get("opp") or "")
            if g_date == p["date"] or (g_opp == p["opp"] and g_date >= p["date"]):
                g_dt = parse_iso_dt(g.get("game_dt_iso") or g_date)
                created_dt = parse_iso_dt(p.get("created_at_utc"))
                if created_dt and g_dt and (g_dt + timedelta(hours=3)) < created_dt:
                    continue
                matched_game = g
                break

        if matched_game and cat_key:
            actual = matched_game.get(cat_key, 0.0)
            line = float(p["line"])
            hit = actual >= line
            record = {
                **p,
                "actual": actual,
                "hit": hit,
                "game_date": matched_game.get("date"),
                "settled_at_utc": now_utc.isoformat(),
            }
            settled.append(record)
            settled_keys.add(key)
        else:
            p_dt = parse_iso_dt(p.get("date"))
            if p_dt and (now_utc - p_dt).days > 5:
                continue
            still_pending[key] = p

    settled = settled[-1000:]
    history["pending"] = still_pending
    history["settled"] = settled

    total_settled = len(settled)
    total_hits = sum(1 for s in settled if s.get("hit"))
    overall_rate = round((total_hits / total_settled) * 100, 1) if total_settled else 0.0

    daily_records = [s for s in settled if s.get("date") == local_today_str]
    daily_settled = len(daily_records)
    daily_hits = sum(1 for s in daily_records if s.get("hit"))
    daily_rate = round((daily_hits / daily_settled) * 100, 1) if daily_settled else 0.0

    by_category = {}
    for c in CATEGORIES:
        lbl = c["label"]
        recs = [s for s in settled if s.get("category") == lbl]
        cnt = len(recs)
        hits = sum(1 for s in recs if s.get("hit"))
        by_category[lbl] = {
            "settled": cnt,
            "hits": hits,
            "hit_rate": round((hits / cnt) * 100, 1) if cnt else 0.0,
        }

    by_date = {}
    for s in settled:
        d = s.get("date") or local_today_str
        bucket = by_date.setdefault(
            d,
            {"date": d, "settled": 0, "hits": 0, "hit_rate": 0.0, "by_category": {}, "items": []},
        )
        bucket["settled"] += 1
        if s.get("hit"):
            bucket["hits"] += 1
        cat_name = s.get("category", "General")
        cb = bucket["by_category"].setdefault(cat_name, {"settled": 0, "hits": 0, "hit_rate": 0.0})
        cb["settled"] += 1
        if s.get("hit"):
            cb["hits"] += 1
        bucket["items"].append(s)

    for d, bucket in by_date.items():
        bucket["hit_rate"] = round((bucket["hits"] / bucket["settled"]) * 100, 1) if bucket["settled"] else 0.0
        bucket["items"] = list(reversed(bucket["items"]))
        for cat_name, cb in bucket["by_category"].items():
            cb["hit_rate"] = round((cb["hits"] / cb["settled"]) * 100, 1) if cb["settled"] else 0.0

    return {
        "date": local_today_str,
        "pending_count": len(still_pending),
        "daily_settled": daily_settled,
        "daily_hits": daily_hits,
        "daily_hit_rate": daily_rate,
        "total_settled": total_settled,
        "total_hits": total_hits,
        "overall_hit_rate": overall_rate,
        "by_category": by_category,
        "by_date": by_date,
        "recent_settled": list(reversed(settled[-300:])),
    }


def main():
    now_utc = datetime.now(timezone.utc)
    local_today_str = now_utc.astimezone(LOCAL_TZ).strftime("%Y-%m-%d")
    alerts = []
    players_games = {}
    today_matchups = get_today_matchups(now_utc)
    print(f"Equipos con partido pendiente/en juego hoy ({local_today_str}): {len(today_matchups)}")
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
        if len(games_all) < 5:
            continue

        players_games[item["name"]] = games_all
        last_10 = games_all[:10]
        team_key = norm_team(item["team"])
        today_info = today_matchups.get(team_key)
        plays_today = bool(today_info)
        opp_today = today_info["opp"] if today_info else None
        h2h_games = [g for g in games_all if opp_today and g.get("opp") == opp_today]
        rest_info = compute_rest_and_return(games_all, now_utc)

        for cat in CATEGORIES:
            key = cat["key"]
            vals = [g[key] for g in last_10]
            avg = round(sum(vals) / len(vals), 1)
            if avg < MIN_CAT_AVG.get(key, 0.5):
                continue

            streak = 0
            for v in vals:
                if v < avg:
                    streak += 1
                else:
                    break

            role_meta = get_role_meta(item["name"], key)
            if role_meta["role_fit"] == "secundario" and streak < 2:
                continue

            if streak >= 1:
                games = [
                    {
                        "date": g["date"],
                        "matchup": g["matchup"],
                        "value": int(g[key]) if float(g[key]).is_integer() else g[key],
                        "hit": g[key] >= avg,
                    }
                    for g in last_10
                ]
                desc, ai_ctx = build_scouting_text(
                    item["name"], item["team"], cat["label"], avg, streak,
                    last_10, today_info, h2h_games, key, rest_info, role_meta
                )
                delta = role_meta.get("score_delta", 0)
                windows = {
                    "l5": calc_window(games_all[:5], key, 6, today_info, h2h_games, cap_streak=5, score_delta=delta),
                    "l10": calc_window(games_all[:10], key, 6, today_info, h2h_games, cap_streak=10, score_delta=delta),
                    "l15": calc_window(games_all[:15], key, 6, today_info, h2h_games, cap_streak=15, score_delta=delta),
                    "l20": calc_window(games_all[:20], key, 6, today_info, h2h_games, cap_streak=20, score_delta=delta),
                    "season": calc_window(games_all, key, 6, today_info, h2h_games, cap_streak=10, score_delta=delta),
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
                    "reason": f"Lleva {streak} partido(s) bajo su promedio L10 de {avg}",
                    "plays_today": plays_today,
                    "matchup_label": ai_ctx["matchup_label"],
                    "rest_hours": rest_info["rest_hours"],
                    "last_game_iso": rest_info["last_game_iso"],
                    "returning_from_absence": rest_info["returning_from_absence"],
                    "role_fit": role_meta["role_fit"],
                    "is_franchise": role_meta["is_franchise"],
                    "ai_context": ai_ctx,
                    "windows": windows,
                })

    history = load_picks_history()
    performance = update_picks_history(history, alerts, players_games, local_today_str, now_utc)
    save_picks_history(history)

    payload = {
        "updated_at": now_utc.strftime("%Y-%m-%d %H:%M UTC"),
        "window_base": "L10",
        "total_alerts": len(alerts),
        "performance": performance,
        "alerts": sorted(
            alerts,
            key=lambda x: (
                -int(bool(x["plays_today"])),
                0 if x.get("role_fit") == "natural" else 1,
                -x["streak"],
                -x["probability"],
            ),
        ),
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Generadas {len(alerts)} alertas en data.json (base L10)")
    print(
        f"Acierto hoy: {performance['daily_hits']}/{performance['daily_settled']} "
        f"({performance['daily_hit_rate']}%) | Global: {performance['overall_hit_rate']}%"
    )


if __name__ == "__main__":
    main()
