import json
import time
from datetime import datetime
from nba_api.stats.endpoints import playergamelog
from nba_api.stats.static import players

TOP_PLAYERS = [
    # Atlántico
    {"name": "Jayson Tatum", "team": "BOS"}, {"name": "Jaylen Brown", "team": "BOS"},
    {"name": "Jalen Brunson", "team": "NYK"}, {"name": "Karl-Anthony Towns", "team": "NYK"}, {"name": "OG Anunoby", "team": "NYK"},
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
    {"name": "Stephen Curry", "team": "GSW"}, {"name": "Brandin Podziemski", "team": "GSW"}, {"name": "Yaxel Lendeborg", "team": "GSW"},
    {"name": "Luka Doncic", "team": "LAL"}, {"name": "LeBron James", "team": "LAL"},
    {"name": "Kevin Durant", "team": "PHX"}, {"name": "Devin Booker", "team": "PHX"},
    {"name": "De'Aaron Fox", "team": "SAC"}, {"name": "Domantas Sabonis", "team": "SAC"},
    {"name": "James Harden", "team": "LAC"}, {"name": "Ivica Zubac", "team": "LAC"},
    # Suroeste
    {"name": "Victor Wembanyama", "team": "SAS"}, {"name": "Stephon Castle", "team": "SAS"}, {"name": "Dylan Harper", "team": "SAS"},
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

def get_player_id(full_name):
    found = players.find_players_by_full_name(full_name)
    for p in found:
        if p.get("is_active"):
            return p["id"]
    return found[0]["id"] if found else None

def main():
    alerts = []
    season = "2026-27"

    for item in TOP_PLAYERS:
        pid = get_player_id(item["name"])
        if not pid:
            continue

        try:
            df = playergamelog.PlayerGameLog(player_id=pid, season=season).get_data_frames()[0]
            time.sleep(0.75)
        except Exception as e:
            print(f"Error {item['name']}: {e}")
            continue

        if df.empty or len(df) < 3:
            continue

        last_5 = df.head(5)

        for cat in CATEGORIES:
            col = cat["key"]
            avg = round(float(df[col].mean()), 1)
            if avg <= 0.5:
                continue

            streak = 0
            for _, row in df.iterrows():
                if float(row[col]) < avg:
                    streak += 1
                else:
                    break

            if streak >= 1:
                games = []
                for _, row in last_5.iterrows():
                    val = int(row[col])
                    games.append({
                        "date": str(row["GAME_DATE"]),
                        "matchup": str(row["MATCHUP"]),
                        "value": val,
                        "hit": val >= avg
                    })

                missed = games[:streak]
                missed_str = ", ".join([f"{g['matchup']} ({g['date']}: {g['value']})" for g in missed])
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
                    "reason": f"Lleva {streak} partido(s) bajo su promedio de {avg} en {cat['label'].lower()}; candidato por regresión a la media si mantiene volumen y minutos."
                })

    payload = {
        "updated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
        "total_alerts": len(alerts),
        "alerts": sorted(alerts, key=lambda x: (-x["streak"], -x["probability"], x["player"]))
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Generadas {len(alerts)} alertas en data.json")

if __name__ == "__main__":
    main()
