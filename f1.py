import streamlit as st
import fastf1 as ff1
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import numpy as np
import pandas as pd
import time
import os
import requests

# --- 1. PAGE SETUP ---
st.set_page_config(page_title="F1 Race Director", layout="wide", page_icon="🏎️")

st.markdown("""
    <style>
    .loading-text { font-size: 14px; color: #a1a1aa; font-style: italic; margin-bottom: 15px; }
    </style>
    <div class="loading-text">🏎️ Connected to FIA, Jolpica, & OpenF1 Live Databases. Fetching grid data...</div>
""", unsafe_allow_html=True)

def queue_lap_callback():
    target_lap = st.session_state.manual_lap_input
    st.session_state.lap_slider_widget = (target_lap, target_lap)
    st.session_state.queued_success_msg = target_lap

if "lap_slider_widget" not in st.session_state:
    st.session_state.lap_slider_widget = (1, 2)
if "queued_success_msg" not in st.session_state:
    st.session_state.queued_success_msg = None

def format_time(td):
    if pd.isnull(td): return "-"
    seconds = td.total_seconds()
    minutes = int(seconds // 60)
    rem_seconds = seconds % 60
    return f"{minutes}:{rem_seconds:06.3f}"

def get_tire_html(compound):
    if pd.isnull(compound): return ""
    c = str(compound).upper()
    badge = "display:inline-block; padding: 0px 2px; border-radius: 2px; font-weight: bold; font-size: 8.5px; margin-left: 1px; letter-spacing: 0px;"
    
    if 'SOFT' in c: return f"<span style='{badge} background-color:#ff4444; color:#ffffff;'>S</span>"
    if 'MEDIUM' in c: return f"<span style='{badge} background-color:#eebb00; color:#000000;'>M</span>"
    if 'HARD' in c: return f"<span style='{badge} background-color:#f0f0f0; color:#000000;'>H</span>"
    if 'INTERMEDIATE' in c: return f"<span style='{badge} background-color:#33cc33; color:#000000;'>I</span>"
    if 'WET' in c: return f"<span style='{badge} background-color:#3388ff; color:#ffffff;'>W</span>"
    return ""

def lighten_color(hex_color, amount=0.6):
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 6:
        r, g, b = int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:], 16)
        r = int(r + (255 - r) * amount)
        g = int(g + (255 - g) * amount)
        b = int(b + (255 - b) * amount)
        return f"#{min(255, r):02x}{min(255, g):02x}{min(255, b):02x}"
    return "#ffffff"

def get_text_color(hex_color):
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 6:
        r, g, b = int(hex_color[:2], 16), int(hex_color[2:4], 16), int(hex_color[4:], 16)
        luminance = (r * 0.299 + g * 0.587 + b * 0.114)
        return "#000000" if luminance > 140 else "#FFFFFF"
    return "#000000"

# --- 2. DATA LOADING ---
@st.cache_data
def load_f1_data(year, track, session_type):
    if not os.path.exists('cache'): os.makedirs('cache')
    ff1.Cache.enable_cache('cache') 
    session = ff1.get_session(year, track, session_type)
    session.load()
    return session

@st.cache_data
def load_historical_drivers():
    driver_dict = {}
    limit = 100
    offset = 0
    total = 1 
    while offset < total:
        try:
            url = f"https://api.jolpi.ca/ergast/f1/drivers.json?limit={limit}&offset={offset}"
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                total = int(data['MRData']['total'])
                drivers = data['MRData']['DriverTable']['Drivers']
                for d in drivers:
                    driver_dict[f"{d.get('givenName', '')} {d.get('familyName', '')}"] = d['driverId']
                offset += limit
            else: break
        except: break
    return dict(sorted(driver_dict.items()))

@st.cache_data
def load_driver_history(driver_id):
    history = []
    limit = 100
    offset = 0
    total = 1
    while offset < total:
        try:
            url = f"https://api.jolpi.ca/ergast/f1/drivers/{driver_id}/results.json?limit={limit}&offset={offset}"
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                total = int(data['MRData']['total'])
                races = data['MRData']['RaceTable']['Races']
                for r in races:
                    res = r['Results'][0]
                    history.append({
                        "Season": int(r['season']), "Round": int(r['round']), "Grand Prix": r['raceName'],
                        "Constructor": res['Constructor']['name'], "Grid": int(res['grid']),
                        "Finish": res['positionText'], "Status": res['status'], "Points": float(res['points'])
                    })
                offset += limit
            else: break
        except: break
    return pd.DataFrame(history)

@st.cache_data(ttl=5)
def fetch_openf1_live_leaderboard():
    try:
        d_res = requests.get("https://api.openf1.org/v1/drivers?session_key=latest", timeout=5).json()
        i_res = requests.get("https://api.openf1.org/v1/intervals?session_key=latest", timeout=5).json()
        df_d, df_i = pd.DataFrame(d_res), pd.DataFrame(i_res)
        if not df_i.empty and not df_d.empty:
            latest_intervals = df_i.sort_values('date').groupby('driver_number').last().reset_index()
            live_df = pd.merge(latest_intervals, df_d, on='driver_number', how='left')
            live_df['gap_to_leader'] = pd.to_numeric(live_df['gap_to_leader'], errors='coerce')
            live_df = live_df.sort_values('gap_to_leader')
            live_df = live_df[['broadcast_name', 'team_name', 'interval', 'gap_to_leader']]
            live_df.columns = ['Driver', 'Team', 'Interval', 'Gap to Leader']
            return live_df.fillna("Leader / Out")
        return pd.DataFrame()
    except: return pd.DataFrame()

# --- 3. SIDEBAR: EVENT SETUP ---
st.sidebar.header("1. Modern Event Setup")
year = st.sidebar.selectbox("Year", [2026, 2025, 2024], index=0)
f1_circuits = ["Australia", "China", "Japan", "Bahrain", "Saudi Arabia", "Miami", "Imola", "Monaco", "Canada", "Spain", "Austria", "Great Britain", "Hungary", "Belgium", "Netherlands", "Monza", "Azerbaijan", "Singapore", "Austin", "Mexico", "Brazil", "Las Vegas", "Qatar", "Abu Dhabi"]
track = st.sidebar.selectbox("Circuit", f1_circuits, index=0)
session_type = st.sidebar.selectbox("Session", ["R", "Q", "SQ", "S"])

try:
    session = load_f1_data(year, track, session_type)
except Exception:
    st.error("⚠️ Data not yet available.")
    st.stop()

# --- 4. SIDEBAR: GRID & LEADERBOARD SORTING ---
st.sidebar.header("2. Grid & Options")

try:
    official_order = session.results['Abbreviation'].tolist()
except:
    official_order = list(session.laps['Driver'].unique())

race_id = f"{year}-{track}-{session_type}"

if "current_race_id" not in st.session_state or st.session_state.current_race_id != race_id:
    st.session_state.current_race_id = race_id
    st.session_state.sel_drivers = official_order

if st.sidebar.button("Select All Drivers"):
    st.session_state.sel_drivers = official_order

selected_drivers_raw = st.sidebar.multiselect("Select Drivers:", options=official_order, key="sel_drivers")

if not selected_drivers_raw:
    st.stop()

selected_drivers = sorted(selected_drivers_raw, key=lambda x: official_order.index(x) if x in official_order else 999)

# FIX: Expanded manual dictionary to catch shorthand names
MANUAL_TEAM_COLORS = {
    "cadillac": "#808080", "andretti": "#808080",
    "red bull": "#3671C6", "rbr": "#3671C6",
    "mercedes": "#27F4D2", 
    "ferrari": "#E80020", 
    "mclaren": "#FF8000", 
    "aston": "#229971", 
    "alpine": "#0090FF", 
    "williams": "#64C4FF", 
    "haas": "#FFFFFF", 
    "rb": "#6692FF", "vcarb": "#6692FF", "racing bulls": "#6692FF",
    "sauber": "#00FF00", "kick": "#00FF00",
    "audi": "#F50537"
}

colors_dict_table, colors_dict_graphs, team_roster, team_colors = {}, {}, {}, {}

# FIX: Replaced Red/Pink with highly distinct colors (Purple, Teal, Indigo) to prevent Ferrari confusion
fallback_palette = ["#9C27B0", "#00BCD4", "#673AB7", "#FF9800", "#009688", "#3F51B5", "#795548", "#607D8B"]
rejected_colors = ["#ffffff", "#000000", "#7f7f7f", "#808080", "#909090", "#d3d3d3", "#aaaaaa", "#cccccc"]

for drv in official_order:
    drv_info = session.get_driver(drv)
    team_name = str(drv_info.get('TeamName', f'Unknown Team {drv}'))
    
    base_color = None
    # 1. Check strict manual overrides
    for key, val in MANUAL_TEAM_COLORS.items():
        if key in team_name.lower():
            base_color = val
            break
            
    if not base_color:
        raw_color = drv_info.get('TeamColor', '')
        c = f"#{raw_color}" if raw_color and str(raw_color).lower() not in ['nan', 'none', ''] else None
        
        # 2. Check FastF1 raw color, ensuring it isn't grey or already stolen
        if c and c.lower() not in [tc.lower() for tc in team_colors.values()] and c.lower() not in rejected_colors:
            base_color = c
        else:
            # FIX 3: Deterministic Hashing. It creates a stable mathematical color so it NEVER shifts on refresh!
            hash_val = sum(ord(char) for char in team_name)
            base_color = fallback_palette[hash_val % len(fallback_palette)]

    if team_name not in team_colors: team_colors[team_name] = base_color
    if team_name not in team_roster: team_roster[team_name] = []
    team_roster[team_name].append(drv)
    
    colors_dict_table[drv] = base_color
    colors_dict_graphs[drv] = base_color if len(team_roster[team_name]) == 1 else lighten_color(base_color, amount=0.6)

# --- 5. TABS ---
tab_replay, tab_telemetry, tab_dominance, tab_timing, tab_history, tab_live = st.tabs([
    "🏎️ Live Replay", "📈 Telemetry Data", "🗺️ Track Dominance", "⏱️ Race Timing Tower", "📜 Historical Archives", "📡 LIVE FEED"
])

# ==========================================
# TAB 1: LIVE RACE REPLAY 
# ==========================================
with tab_replay:
    col_ctrl, col_map, col_tower = st.columns([1, 3, 1])
    with col_ctrl:
        st.markdown("### Playback Controls")
        max_laps = int(session.laps['LapNumber'].max()) if not session.laps.empty else 1
        laps_to_watch = st.slider("Lap Range:", 1, max_laps, key="lap_slider_widget")
        playback_speed = st.slider("Playback Speed", 1, 30, 8)
        show_names = st.toggle("Show Labels", value=True)
        
        col_btn1, col_btn2 = st.columns(2)
        start_btn = col_btn1.button("🚦 START", use_container_width=True)
        stop_btn = col_btn2.button("🛑 STOP", use_container_width=True)

    map_frame = col_map.empty()
    tower_frame = col_tower.empty()

    if start_btn:
        telemetry_dict = {}
        with st.spinner("Syncing Full Grid Telemetry..."):
            for drv in selected_drivers:
                drv_laps = session.laps.pick_drivers(drv)
                if not drv_laps.empty:
                    mask = (drv_laps['LapNumber'] >= laps_to_watch[0]) & (drv_laps['LapNumber'] <= laps_to_watch[1])
                    slice_data = drv_laps[mask]
                    if not slice_data.empty:
                        try: telemetry_dict[drv] = slice_data.get_telemetry()
                        except: pass

        if telemetry_dict:
            ref = next(iter(telemetry_dict.values()))
            x_min, x_max, y_min, y_max = ref['X'].min(), ref['X'].max(), ref['Y'].min(), ref['Y'].max()
            pad = max(x_max - x_min, y_max - y_min) * 0.05

            for i in range(0, len(ref), playback_speed):
                fig, ax = plt.subplots(figsize=(10, 10))
                fig.patch.set_facecolor('#0E1117')
                ax.set_facecolor('#0E1117')
                ax.plot(ref['X'], ref['Y'], color='#2b2b2b', linewidth=6, zorder=1)
                
                master_clock = format_time(ref['Time'].iloc[i] - ref['Time'].iloc[0])
                tower_html = f"""
                <div style="background-color: #111; border: 2px solid #333; padding: 10px; text-align: center; border-radius: 8px; margin-bottom: 15px;">
                    <p style="color: #888; margin: 0; font-size: 12px; text-transform: uppercase;">⏱️ Elapsed Time</p>
                    <h2 style="color: white; margin: 0; font-family: monospace;">{master_clock}</h2>
                </div>
                <div style="height: 60vh; overflow-y: auto;">
                """
                
                for drv in selected_drivers:
                    if drv in telemetry_dict and i < len(telemetry_dict[drv]):
                        data = telemetry_dict[drv].iloc[i]
                        c = colors_dict_graphs[drv]  
                        ax.scatter(data['X'], data['Y'], color=c, s=200, edgecolors='white', zorder=5)
                        if show_names: ax.text(data['X']+250, data['Y']+250, drv, color='white', fontsize=8, fontweight='bold')
                        
                        tower_html += f"""
                        <div style="border-left: 5px solid {c}; background: #1a1c23; padding: 8px; margin-bottom: 4px;">
                            <span style="color: white; font-weight: bold; font-size: 12px;">{drv}</span>
                            <span style="color: #4ade80; float: right; font-family: monospace; font-size: 12px;">{int(data['Speed'])} KM/H</span>
                        </div>
                        """
                tower_html += "</div>"
                
                ax.set_xlim(x_min - pad, x_max + pad)
                ax.set_ylim(y_min - pad, y_max + pad)
                ax.set_aspect('equal')
                ax.axis('off')
                
                map_frame.pyplot(fig, use_container_width=True)
                tower_frame.markdown(tower_html, unsafe_allow_html=True)
                plt.close(fig)
                time.sleep(0.005)

# ==========================================
# TAB 2: TELEMETRY DATA 
# ==========================================
with tab_telemetry:
    st.markdown("### 📈 Head-to-Head Telemetry Comparison")
    col_t1, col_t2 = st.columns(2)
    drv1 = col_t1.selectbox("Driver 1", official_order, index=0)
    drv2 = col_t2.selectbox("Driver 2", official_order, index=min(1, len(official_order)-1))
        
    if st.button("📊 Generate Telemetry Graph"):
        try:
            lap1 = session.laps.pick_drivers(drv1).pick_fastest() if not session.laps.pick_drivers(drv1).empty else None
            lap2 = session.laps.pick_drivers(drv2).pick_fastest() if not session.laps.pick_drivers(drv2).empty else None
            
            if lap1 is not None and lap2 is not None:
                tel1, tel2 = lap1.get_telemetry().add_distance(), lap2.get_telemetry().add_distance()
                fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(12, 9), sharex=True)
                fig.patch.set_facecolor('#0E1117')
                for ax in [ax1, ax2, ax3]:
                    ax.set_facecolor('#0E1117')
                    for spine in ax.spines.values(): spine.set_color('#555')
                    ax.tick_params(colors='white')
                
                c1, c2 = colors_dict_graphs[drv1], colors_dict_graphs[drv2]
                
                ax1.plot(tel1['Distance'], tel1['Speed'], color=c1, label=drv1)
                ax1.plot(tel2['Distance'], tel2['Speed'], color=c2, label=drv2)
                ax1.set_ylabel('Speed (km/h)', color='white')
                ax1.legend()
                ax2.plot(tel1['Distance'], tel1['Throttle'], color=c1)
                ax2.plot(tel2['Distance'], tel2['Throttle'], color=c2)
                ax2.set_ylabel('Throttle %', color='white')
                ax3.plot(tel1['Distance'], tel1['Brake'], color=c1)
                ax3.plot(tel2['Distance'], tel2['Brake'], color=c2)
                ax3.set_ylabel('Brake %', color='white')
                st.pyplot(fig)
            else:
                st.error("One or both drivers did not set a valid flying lap to generate telemetry.")
        except Exception as e: 
            st.error("Telemetry error. Ensure valid laps exist.")

# ==========================================
# TAB 3: TRACK DOMINANCE 
# ==========================================
with tab_dominance:
    st.markdown("### 🗺️ Track Dominance Map")
    with st.spinner("Calculating track dominance..."):
        try:
            tel_list = []
            for drv in selected_drivers:
                drv_laps = session.laps.pick_drivers(drv)
                if not drv_laps.empty:
                    try:
                        best_lap = drv_laps.pick_fastest()
                        if best_lap is not None and not pd.isnull(best_lap.get('LapTime')):
                            tel = best_lap.get_telemetry().add_distance()
                            if not tel.empty and 'Distance' in tel.columns:
                                tel['Driver'] = drv
                                tel_list.append(tel)
                    except Exception:
                        continue
            
            if len(tel_list) > 1:
                all_tel = pd.concat(tel_list)
                total_dist = all_tel['Distance'].max()
                
                if total_dist > 0:
                    minisector_length = total_dist / 25
                    all_tel['Minisector'] = (all_tel['Distance'] // minisector_length).astype(int) + 1
                    avg_speed = all_tel.groupby(['Minisector', 'Driver'])['Speed'].mean().reset_index()
                    fastest_drv = avg_speed.loc[avg_speed.groupby('Minisector')['Speed'].idxmax()]
                    fastest_drv = fastest_drv[['Minisector', 'Driver']].rename(columns={'Driver': 'Fastest_driver'})
                    
                    ref_tel = tel_list[0].copy()
                    ref_tel['Minisector'] = (ref_tel['Distance'] // minisector_length).astype(int) + 1
                    ref_tel = ref_tel.merge(fastest_drv, on='Minisector')
                    
                    points = np.array([ref_tel['X'].values, ref_tel['Y'].values]).T.reshape(-1, 1, 2)
                    segments = np.concatenate([points[:-1], points[1:]], axis=1)
                    colors = [colors_dict_graphs[d] for d in ref_tel['Fastest_driver'][:-1]]
                    
                    fig, ax = plt.subplots(figsize=(12, 8))
                    fig.patch.set_facecolor('#0E1117')
                    ax.set_facecolor('#0E1117')
                    ax.add_collection(LineCollection(segments, colors=colors, linewidths=8))
                    ax.autoscale()
                    ax.axis('off')
                    
                    dominating_drivers = fastest_drv['Fastest_driver'].unique()
                    handles = [plt.Line2D([0], [0], color=colors_dict_graphs[drv], lw=6, label=drv) for drv in dominating_drivers]
                    ax.legend(handles=handles, loc='upper right', facecolor='#1e1e1e', edgecolor='white', labelcolor='white')
                    
                    st.pyplot(fig)
                else:
                    st.warning("Telemetry distance data is missing or corrupted.")
            else:
                st.warning("Please select at least two drivers who completed valid laps to compare track dominance.")
        except Exception as e:
            st.error(f"Could not calculate mini-sectors. Error: {e}")

# ==========================================
# TAB 4: RACE TIMING TOWER 
# ==========================================
with tab_timing:
    st.markdown("### 📊 Race Timing Tower")

    badge_style = "display:inline-block; padding: 1px 4px; border-radius: 2px; font-weight: bold; font-size: 10px; margin-right: 3px;"
    st.markdown(f"""
    <div style="margin-bottom: 10px; font-size: 12px;">
        <b>Track Status:</b> 
        <span style="background-color:#5c1a1a; padding:2px 6px; border-radius:3px; margin-right:5px;">🔴 Red Flag</span>
        <span style="background-color:#5c3c00; padding:2px 6px; border-radius:3px; margin-right:5px;">🟠 SC/VSC</span>
        <span style="background-color:#4a4a00; padding:2px 6px; border-radius:3px; margin-right:15px;">🟡 Yellow Flag</span>
        <b>Tires:</b>
        <span style='{badge_style} background-color:#ff4444; color:#ffffff;'>S</span> Soft 
        <span style='{badge_style} background-color:#eebb00; color:#000000;'>M</span> Medium 
        <span style='{badge_style} background-color:#f0f0f0; color:#000000;'>H</span> Hard 
        <span style='{badge_style} background-color:#33cc33; color:#000000;'>I</span> Inter 
        <span style='{badge_style} background-color:#3388ff; color:#ffffff;'>W</span> Wet
    </div>
    """, unsafe_allow_html=True)
    
    lap_history = []
    for drv in selected_drivers:
        drv_laps = session.laps.pick_drivers(drv)
        if drv_laps.empty: continue
            
        for _, row in drv_laps.iterrows():
            try: lap_num = int(row['LapNumber'])
            except: continue
                
            try: status = str(row['TrackStatus'])
            except: status = "1"
            
            time_str = format_time(row['LapTime'])
            tire_html = get_tire_html(row.get('Compound', ''))
            final_display = f"{time_str}&nbsp;{tire_html}" if time_str != "-" else "-"
                
            lap_history.append({"Lap": lap_num, "Driver": drv, "Time": final_display, "Status": status})
            
    if lap_history:
        df = pd.DataFrame(lap_history)
        pivot = df.pivot(index="Lap", columns="Driver", values="Time")
        status_pivot = df.pivot(index="Lap", columns="Driver", values="Status")
        
        for drv in selected_drivers:
            if drv not in pivot.columns: pivot[drv] = "-"
            if drv not in status_pivot.columns: status_pivot[drv] = "1"
            
        pivot = pivot.fillna("-")[selected_drivers]
        status_pivot = status_pivot.fillna("1")[selected_drivers]
        
        pivot.insert(0, "Lap", pivot.index)
        pivot = pivot.reset_index(drop=True)
        
        def color_status(data):
            styles = pd.DataFrame('', index=data.index, columns=data.columns)
            for drv in data.columns:
                if drv == "Lap":
                    styles[drv] = 'background-color: #1a1c23; font-weight: bold; border-right: 2px solid #555;'
                    continue
                
                for idx in data.index:
                    lap_num = data.loc[idx, "Lap"]
                    try: stat = status_pivot.loc[lap_num, drv]
                    except KeyError: stat = "1"
                        
                    if '5' in stat: styles.loc[idx, drv] = 'background-color: #5c1a1a;' 
                    elif '4' in stat or '6' in stat: styles.loc[idx, drv] = 'background-color: #5c3c00;' 
                    elif '2' in stat: styles.loc[idx, drv] = 'background-color: #4a4a00;' 
            return styles

        html_table = pivot.style.apply(color_status, axis=None).hide(axis="index").to_html(escape=False)
        
        for drv in selected_drivers:
            c = colors_dict_table[drv]
            text_col = get_text_color(c)
            html_table = html_table.replace(
                f'>{drv}</th>', 
                f' style="background-color: {c} !important; color: {text_col} !important; border: 1px solid #333;">{drv}</th>'
            )
            
        html_table = html_table.replace(
            '>Lap</th>',
            ' style="background-color: #111 !important; color: #fff !important; border: 1px solid #333;">Lap</th>'
        )

        st.components.v1.html(f"""
            <html><head><style>
                body {{ background: #0E1117; color: #e0e0e0; font-family: 'Segoe UI', sans-serif; margin: 0; overflow-x: hidden; }}
                table {{ width: 100%; border-collapse: collapse; font-family: 'Consolas', 'Courier New', monospace; font-size: 9.5px; table-layout: fixed; }}
                th, td {{ padding: 2px 0px; border: 1px solid #444; text-align: center; vertical-align: middle; white-space: nowrap; overflow: hidden; letter-spacing: -0.5px; }}
                th {{ position: sticky; top: 0; z-index: 10; font-weight: bold; font-size: 10px; letter-spacing: 0px; }}
            </style></head><body>{html_table}</body></html>
        """, height=800, scrolling=True)
    else:
        st.warning("No valid lap history found.")

# ==========================================
# TAB 5: HISTORICAL ARCHIVES 
# ==========================================
with tab_history:
    st.markdown("### 🏆 Hall of Fame: Career Results Search")
    st.markdown("Select any driver from Formula 1 history to fetch their entire racing record.")
    
    historical_drivers = load_historical_drivers()
    
    if historical_drivers:
        default_idx = list(historical_drivers.keys()).index("Ayrton Senna") if "Ayrton Senna" in historical_drivers else 0
        search_name = st.selectbox("Search for a Driver:", list(historical_drivers.keys()), index=default_idx)
        
        if st.button(f"📥 Load {search_name}'s Career Data"):
            driver_id = historical_drivers[search_name]
            with st.spinner(f"Accessing Jolpica Archives for {search_name}..."):
                history_df = load_driver_history(driver_id)
                
                if not history_df.empty:
                    st.success(f"Loaded {len(history_df)} races for {search_name}!")
                    def style_history(val):
                        if val == '1': return 'background-color: #d4af37; color: black; font-weight: bold;'
                        return ''
                    st.dataframe(history_df.style.applymap(style_history, subset=['Finish']), use_container_width=True)
                else:
                    st.error("No historical data found for this driver.")
    else:
        st.error("Could not connect to the Historical API. Please check your internet connection.")

# ==========================================
# TAB 6: LIVE FEED (OPENF1 API)
# ==========================================
with tab_live:
    st.markdown("### 📡 Live Session Dashboard")
    st.markdown("This tab completely bypasses the FastF1 delayed data dump. It connects directly to the **OpenF1 Live REST API** to intercept the FIA's real-time timing gaps while the session is currently active.")
    
    live_on = st.toggle("🟢 Enable Live Auto-Refresh (Updates every 10 seconds)")
    
    if live_on:
        live_placeholder = st.empty()
        with live_placeholder.container():
            with st.spinner("Intercepting live FIA telemetry..."):
                live_data = fetch_openf1_live_leaderboard()
                if not live_data.empty:
                    st.dataframe(live_data, use_container_width=True, hide_index=True)
                    st.caption("Data provided by OpenF1 API. Refreshes every 10 seconds.")
                else:
                    st.warning("No active live session found, or the FIA broadcast is currently offline.")
        time.sleep(10)
        st.rerun()
