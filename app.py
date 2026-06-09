"""
노랑나랑: 어르신들을 위한 따뜻한 동반자 대시보드
══════════════════════════════════════════════════════════
• 실제 CSV: 경로당(490개) + 노인복지시설(55개) 통합
• 경기데이터드림 API: 시니어 일자리 지원 기관 실시간 연동
• 날씨: OpenWeatherMap API 실시간 연동
• 지도: Folium + MarkerCluster + 카카오맵 길찾기
• 디지털 배움터: 고령층을 위한 영상 교육 공간
• TTS 음성 지원: gTTS 기반 개별 읽어주기 (JavaScript 배제, 파이썬 순수 구동)
"""

import os
import re
import io
import hashlib
import datetime
import requests
import xml.etree.ElementTree as ET
import pandas as pd
import streamlit as st
import folium
from folium.plugins import MarkerCluster
from streamlit_folium import st_folium
from urllib.parse import quote
from gtts import gTTS

# ═══════════════════════════════════════════════
# 0. 페이지 설정
# ═══════════════════════════════════════════════
st.set_page_config(
    page_title="노랑나랑 - 어르신들을 위한 따뜻한 동반자",
    page_icon="🏠",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ═══════════════════════════════════════════════
# 0-1. 세션 상태 초기화 (멀티페이지 내비게이션)
# ═══════════════════════════════════════════════
PAGES = ["🏡 복지 시설 및 쉼터 위치", "💼 시니어 일자리 찾기", "📺 디지털 배움터"]

if "nav_radio" not in st.session_state:
    st.session_state.nav_radio = PAGES[0]

if "map_center" not in st.session_state:
    st.session_state.map_center = [37.0080, 127.2797]

if "map_zoom" not in st.session_state:
    st.session_state.map_zoom = 11

# ═══════════════════════════════════════════════
# 0-2. 디지털 배움터 영상 데이터 (유튜브 URL)
# ═══════════════════════════════════════════════
DIGITAL_COURSES = {
    "☕ 키오스크 주문": [
        {"title": "어르신들을 위한 키오스크(무인단말기) 사용법 기초 교육", "url": "https://youtu.be/F2qdVZPxpLA?si=VFW5XUdyLrJLavv_"}
    ],
    "📱 핸드폰 기초": [
        {"title": "시니어를 위한 스마트폰 기초 및 실전 활용법 안내", "url": "https://youtu.be/V4hNBU2UEgc?si=fBHngrIGipwHEbTz"}
    ],
    "💬 카카오톡 활용": [
        {"title": "자녀·손주와 소통하는 어르신 맞춤형 카카오톡 활용법", "url": "https://youtu.be/hWo_f-JvRL0?si=mXwTtEx-uJNHNWXF"}
    ],
    "🗺️ 카카오맵 활용": [
        {"title": "카카오맵 앱으로 우리 동네 길 찾기 및 대중교통 이용 방법", "url": "https://youtu.be/IpyW4Hqhobo?si=EtxJcGb8e-lC1SEu"}
    ]
}

# ═══════════════════════════════════════════════
# 1. API 키 설정
# ═══════════════════════════════════════════════
OPENWEATHER_API_KEY = "c7849cdb0818a66befe4bc92d28bd818"
GG_API_KEY = "bf6f22292c704188a57c574cc1ef5893"

# ═══════════════════════════════════════════════
# 2. 읍면동별 대표 좌표 매핑 테이블
# ═══════════════════════════════════════════════
REGION_COORDS = {
    "공도읍":  (37.0000, 127.1650),
    "보개면":  (37.0320, 127.1700),
    "금광면":  (36.9600, 127.1420),
    "서운면":  (37.0050, 127.1200),
    "미양면":  (36.9500, 127.2000),
    "대덕면":  (37.0600, 127.2200),
    "양성면":  (36.9700, 127.2700),
    "원곡면":  (36.9400, 127.3000),
    "고삼면":  (36.9200, 127.3400),
    "삼죽면":  (37.0900, 127.3200),
    "죽산면":  (37.0760, 127.4260),
    "일죽면":  (37.0500, 127.4800),
    "안성1동": (37.0080, 127.2797),
    "안성2동": (37.0060, 127.2730),
    "안성3동": (37.0100, 127.2860),
}

def _offset_coord(base_lat: float, base_lng: float, name: str) -> tuple:
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16)
    dlat = ((h % 1000) - 500) * 0.00004
    dlng = (((h >> 10) % 1000) - 500) * 0.00004
    return round(base_lat + dlat, 6), round(base_lng + dlng, 6)

# ═══════════════════════════════════════════════
# 3. CSV 데이터 로드
# ═══════════════════════════════════════════════
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def _try_read_csv(filename: str) -> pd.DataFrame:
    path = os.path.join(BASE_DIR, filename)
    for enc in ("euc-kr", "cp949", "utf-8", "utf-8-sig"):
        try:
            return pd.read_csv(path, encoding=enc)
        except (UnicodeDecodeError, FileNotFoundError):
            continue
    return pd.DataFrame()

def _extract_region(address: str) -> str:
    if not isinstance(address, str):
        return "기타"
    for region in REGION_COORDS:
        if region in address:
            return region
    m = re.search(r"\(([^)]*동)\)", address)
    if m:
        dong = m.group(1)
        for region in REGION_COORDS:
            if dong in region or region.replace("1동", "동") == dong:
                return region
    return "안성1동"

@st.cache_data(ttl=3600)
def load_data() -> pd.DataFrame:
    frames = []
    df1 = _try_read_csv("경기도 안성시_경로당_20240618.csv")
    if not df1.empty:
        df1 = df1.rename(columns={"시설명": "시설명", "소재지": "주소", "읍면동": "읍면동"})
        df1["시설구분"] = "경로당"
        df1["이용가능인원"] = 20
        df1 = df1[["시설명", "주소", "읍면동", "시설구분", "이용가능인원"]]
        frames.append(df1)

    df2 = _try_read_csv("경기도 안성시_노인복지시설_20210315.csv")
    if not df2.empty:
        df2 = df2.rename(columns={"시설명": "시설명", "소재지": "주소", "정원": "이용가능인원"})
        df2["읍면동"] = df2["주소"].apply(_extract_region)
        df2 = df2[["시설명", "주소", "읍면동", "시설구분", "이용가능인원"]]
        frames.append(df2)

    if not frames:
        st.error("⚠️ CSV 파일을 찾을 수 없습니다.")
        st.stop()

    combined = pd.concat(frames, ignore_index=True)
    coords = combined["읍면동"].map(REGION_COORDS)
    base_lats = coords.apply(lambda c: c[0] if isinstance(c, tuple) else 37.008)
    base_lngs = coords.apply(lambda c: c[1] if isinstance(c, tuple) else 127.280)

    offsets = [_offset_coord(lat, lng, name) for lat, lng, name in zip(base_lats, base_lngs, combined["시설명"])]
    combined["위도"] = [o[0] for o in offsets]
    combined["경도"] = [o[1] for o in offsets]
    return combined

# ═══════════════════════════════════════════════
# 4. OpenWeatherMap & 경기데이터드림 API
# ═══════════════════════════════════════════════
@st.cache_data(ttl=1800)
def fetch_weather() -> dict:
    if OPENWEATHER_API_KEY and OPENWEATHER_API_KEY != "YOUR_KEY_HERE":
        try:
            params = {"q": "Anseong,KR", "appid": OPENWEATHER_API_KEY, "units": "metric", "lang": "kr"}
            resp = requests.get("https://api.openweathermap.org/data/2.5/weather", params=params, timeout=5)
            resp.raise_for_status()
            data = resp.json()
            return {
                "temp": float(data["main"]["temp"]),
                "feels_like": float(data["main"]["feels_like"]),
                "humidity": int(data["main"]["humidity"]),
                "description": data["weather"][0]["description"],
                "icon_code": data["weather"][0]["icon"],
                "source": "OpenWeatherMap",
            }
        except Exception:
            pass
    sim = {"temp": 18.0, "feels_like": 17.0, "humidity": 55, "description": "구름 조금"}
    sim["icon_code"] = ""
    sim["source"] = "시뮬레이션"
    return sim

@st.cache_data(ttl=1800)
def load_job_data(api_key: str) -> pd.DataFrame:
    url = "https://openapi.gg.go.kr/OldpsnJobSportInst"
    params = {"KEY": api_key, "pIndex": 1, "pSize": 1000}
    try:
        if not api_key or api_key == "YOUR_GG_API_KEY":
            raise ValueError("API 키 없음")
        resp = requests.get(url, params=params, timeout=5)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        data = []
        for row in root.findall('.//row'):
            sigun = row.findtext('SIGUN_NM', '')
            if '안성' in sigun:
                name = row.findtext('FACLT_NM', '')
                addr = row.findtext('REFINE_ROADNM_ADDR', '') or row.findtext('REFINE_LOTNO_ADDR', '')
                tel = row.findtext('DETAIL_TELNO', '') or row.findtext('TELNO', '정보 없음')
                lat = row.findtext('REFINE_WGS84_LAT', '')
                lon = row.findtext('REFINE_WGS84_LOGT', '')
                if lat and lon:
                    data.append({
                        "기관명": name, "주소": addr, "전화번호": tel,
                        "위도": float(lat), "경도": float(lon)
                    })
        df = pd.DataFrame(data)
        if df.empty: raise ValueError("데이터 없음")
        return df
    except Exception:
        return pd.DataFrame([
            {"기관명": "안성시시니어클럽", "주소": "경기도 안성시 중앙로411번길 36", "전화번호": "031-671-0050", "위도": 37.010522, "경도": 127.279812},
            {"기관명": "대한노인회 안성시지회", "주소": "경기도 안성시 장기2길 11", "전화번호": "031-674-2740", "위도": 37.012502, "경도": 127.275821}
        ])

# ═══════════════════════════════════════════════
# 5. 테마 및 상태 함수
# ═══════════════════════════════════════════════
def get_theme(temp: float) -> dict:
    if temp >= 30: return {"icon": "🔥", "bg": "#FFF5F0", "card_bg": "linear-gradient(135deg, #FF416C, #FF4B2B)", "accent": "#D32F2F", "text": "#FFFFFF", "badge_bg": "#FF6B6B", "marker_color": "red", "label": "폭염 대응 모드"}
    elif temp <= 0: return {"icon": "❄️", "bg": "#F0F4FF", "card_bg": "linear-gradient(135deg, #396AFC, #2948FF)", "accent": "#1565C0", "text": "#FFFFFF", "badge_bg": "#64B5F6", "marker_color": "blue", "label": "한파 대응 모드"}
    else: return {"icon": "💛", "bg": "#FFFDE7", "card_bg": "linear-gradient(135deg, #FFCA28, #FFD54F)", "accent": "#F57F17", "text": "#333333", "badge_bg": "#FFB300", "marker_color": "orange", "label": "일반 모드"}

def check_operating() -> tuple:
    now = datetime.datetime.now()
    if now.weekday() < 5 and 9 <= now.hour < 18:
        return True, "🟢 현재 운영 중"
    return False, "🔴 운영 종료"

# ═══════════════════════════════════════════════
# 6. TTS 도우미 함수 (gTTS)
# ═══════════════════════════════════════════════
@st.cache_data(show_spinner=False)
def speak_text(text: str) -> bytes:
    """gTTS를 사용하여 텍스트를 음성 바이너리로 변환합니다."""
    tts = gTTS(text=text, lang='ko', slow=False)
    fp = io.BytesIO()
    tts.write_to_fp(fp)
    return fp.getvalue()

# ═══════════════════════════════════════════════
# 7. 지도 생성 함수 (매 호출 시 경량 생성)
# ═══════════════════════════════════════════════
def create_shelter_map(df, center_lat, center_lng, zoom, marker_color, accent, is_all_regions):
    m = folium.Map(location=[center_lat, center_lng], zoom_start=zoom, tiles="CartoDB positron")
    
    if is_all_regions:
        region_counts = df["읍면동"].value_counts()
        for region, count in region_counts.items():
            if region in REGION_COORDS:
                r_lat, r_lng = REGION_COORDS[region]
                folium.Marker(
                    location=[r_lat, r_lng],
                    popup=folium.Popup(f"<b style='font-size:18px;color:{accent}'>{region}</b><br>쉼터 {count}개소", max_width=220),
                    tooltip=f"{region} ({count}개소)",
                    icon=folium.Icon(color=marker_color, icon="info-sign")
                ).add_to(m)
    else:
        cluster = MarkerCluster().add_to(m)
        for _, row in df.iterrows():
            name = str(row["시설명"])
            addr = str(row["주소"])
            lat, lng = row["위도"], row["경도"]
            cat = row["시설구분"]
            fa_icon = "home" if cat == "경로당" else "hospital-o"
            folium.Marker(
                location=[lat, lng],
                popup=folium.Popup(f"<b style='font-size:16px;color:{accent}'>{name}</b><br>{addr}", max_width=220),
                tooltip=name,
                icon=folium.Icon(color=marker_color, icon=fa_icon, prefix="fa")
            ).add_to(cluster)
    return m

def create_job_map(df, center_lat, center_lng):
    m = folium.Map(location=[center_lat, center_lng], zoom_start=13, tiles="CartoDB positron")
    cluster = MarkerCluster().add_to(m)
    for _, row in df.iterrows():
        name = str(row["기관명"])
        addr = str(row["주소"])
        lat, lng = row["위도"], row["경도"]
        folium.Marker(
            location=[lat, lng],
            popup=folium.Popup(f"<b style='font-size:16px;color:#6A1B9A'>{name}</b><br>{addr}", max_width=220),
            tooltip=name,
            icon=folium.Icon(color="purple", icon="briefcase", prefix="fa")
        ).add_to(cluster)
    return m

# ═══════════════════════════════════════════════
# 8. 전역 상태 로드 & CSS
# ═══════════════════════════════════════════════
all_data = load_data()
weather = fetch_weather()
current_temp = weather["temp"]
theme = get_theme(current_temp)
is_open, op_status = check_operating()

all_regions = ["전체"] + sorted(all_data["읍면동"].unique().tolist())
all_categories = ["전체"] + sorted(all_data["시설구분"].unique().tolist())

st.markdown(
    f"""
    <style>
    /* ── 오디오 컨트롤 숨기기 ── */
    audio {{ display: none !important; }}

    /* ── 실버 UX 대형 기본 버튼 ── */
    div[data-testid="stButton"] button[kind="primary"] {{
        min-height: 80px;
        height: auto;
        padding: 15px 10px;
        font-size: 1.5rem !important;
        font-weight: 900 !important;
        border-radius: 16px !important;
        border: 2px solid {theme["accent"]} !important;
        background-color: {theme["badge_bg"]} !important;
        color: white !important;
        box-shadow: 0 4px 10px rgba(0,0,0,0.15) !important;
        white-space: normal;
        word-break: keep-all;
    }}
    div[data-testid="stButton"] button[kind="primary"]:hover {{
        background-color: {theme["accent"]} !important;
        border-color: {theme["accent"]} !important;
    }}

    .stApp {{ background-color: {theme["bg"]}; }}
    .big-title {{ font-size: 2.4rem; font-weight: 800; color: {theme["accent"]}; margin-bottom: 0.15rem; }}
    .big-subtitle {{ font-size: 1.1rem; color: #666; margin-bottom: 1.2rem; }}
    .weather-card {{ background: {theme["card_bg"]}; border-radius: 18px; padding: 1.5rem 1.6rem; color: {theme["text"]}; margin-bottom: 0.8rem; box-shadow: 0 4px 24px rgba(0,0,0,0.12); }}
    .weather-card .temp {{ font-size: 3rem; font-weight: 900; line-height: 1.15; }}
    .weather-card .mode-badge {{ display: inline-block; background: {theme["badge_bg"]}; color: #fff; padding: 4px 14px; border-radius: 30px; font-weight: 700; margin-top: 6px; }}
    .op-badge {{ font-size: 1.15rem; font-weight: 700; padding: 10px 16px; border-radius: 12px; text-align: center; margin-bottom: 0.8rem; }}
    .op-open {{ background: #E8F5E9; color: #2E7D32; border: 2px solid #A5D6A7; }}
    .op-closed {{ background: #FFF3E0; color: #E65100; border: 2px solid #FFB74D; }}
    .stat-row {{ display: flex; gap: 8px; margin-bottom: 0.6rem; }}
    .stat-card {{ flex: 1; background: #fff; border-radius: 12px; padding: 10px; text-align: center; border: 1px solid #eee; }}
    .stat-card .num {{ font-size: 1.6rem; font-weight: 800; color: {theme["accent"]}; }}
    .digital-header {{ font-size: 2.4rem; font-weight: 800; color: {theme["accent"]}; text-align: center; }}
    .digital-guide {{ font-size: 1.35rem; text-align: center; background: linear-gradient(135deg, #FFFDE7, #FFF9C4); border: 2px solid #FFD54F; border-radius: 18px; padding: 1.4rem; margin-bottom: 1.8rem; line-height: 1.9; }}
    
    /* ── 라디오 버튼 및 셀렉트박스 빅 폰트 (어르신용) 정밀 타겟팅 ── */
    .stRadio label p, .stSelectbox label p {{
        font-size: 24px !important;
        font-weight: 900 !important;
        color: #333 !important;
    }}
    .stRadio div[role="radiogroup"] label p {{
        font-size: 22px !important;
        font-weight: 800 !important;
    }}
    .stSelectbox div[data-baseweb="select"] span {{
        font-size: 22px !important;
        font-weight: 800 !important;
    }}
    </style>
    """, unsafe_allow_html=True
)

with st.sidebar:
    st.markdown("## 💛 노랑나랑")
    selected_page = st.radio("📌 메뉴를 선택하세요", PAGES, key="nav_radio")
    st.divider()

    if selected_page == PAGES[0]:
        st.markdown("### 🏘️ 복지 시설 및 쉼터 위치")
        st.info("👉 우측 화면에서 동네와 시설을 선택하세요!")
    elif selected_page == PAGES[1]:
        st.markdown("### 💼 시니어 일자리 안내")
        st.info("실시간 경기데이터드림 API 연동")
    else:
        st.markdown("### 📺 디지털 배움터 안내")
        st.info("👆 위 탭에서 배우고 싶은 주제를 선택하세요!")

# ═══════════════════════════════════════════════
# 10. 메인 레이아웃 — 페이지별 분기
# ═══════════════════════════════════════════════

if selected_page == PAGES[0]:
    st.markdown(
        f"""<div style='background: {theme["card_bg"]}; padding: 25px; border-radius: 20px; text-align: center; margin-bottom: 25px; box-shadow: 0 4px 15px rgba(0,0,0,0.1);'>
            <h2 style='color: {theme["text"]}; margin: 0; font-size: 2.2rem; word-break: keep-all;'>{theme["icon"]} 어르신들을 위한 따뜻한 동반자,<br><strong>노랑나랑</strong>에 오신 것을 환영합니다!</h2>
        </div>""", unsafe_allow_html=True
    )

    col1, col2 = st.columns([1, 2], gap="large")

    with col1:
        st.markdown(
            f"""<div class="weather-card">
                <div class="temp">{theme["icon"]} {current_temp:.1f}°C</div>
                <div class="mode-badge">{theme["label"]}</div>
            </div>""", unsafe_allow_html=True
        )
        st.markdown(f'<div class="op-badge {"op-open" if is_open else "op-closed"}">{op_status}</div>', unsafe_allow_html=True)
        
        # ── 어르신 전용 원터치 음성 안내 ──
        st.markdown(
            f"""
            <div style="background: {theme["bg"]}; border: 5px solid {theme["badge_bg"]}; border-radius: 24px; padding: 20px; margin-top: 10px; box-shadow: 0 8px 20px rgba(0,0,0,0.15);">
                <h2 style="margin: 0; color: {theme["accent"]}; font-weight: 900; font-size: 2.0rem; text-align: center; word-break: keep-all;">🎙️ 원터치 음성 안내</h2>
            </div>
            """, unsafe_allow_html=True
        )
        
        st.markdown(f'<h3 style="color:{theme["accent"]}; font-weight:900; font-size: 1.5rem; margin-top:20px;">👉 1단계: 동네 선택</h3>', unsafe_allow_html=True)
        selected_region = st.radio("동네 선택", all_regions, index=0, horizontal=True, label_visibility="collapsed")
        
        st.markdown(f'<h3 style="color:{theme["accent"]}; font-weight:900; font-size: 1.5rem; margin-top:15px;">👉 2단계: 시설 유형 선택</h3>', unsafe_allow_html=True)
        selected_category = st.radio("시설 유형 선택", all_categories, index=0, horizontal=True, label_visibility="collapsed")
        
        filtered = all_data.copy()
        if selected_region != "전체": filtered = filtered[filtered["읍면동"] == selected_region]
        if selected_category != "전체": filtered = filtered[filtered["시설구분"] == selected_category]
        
        st.write("")
        if st.button("▶️ 선택한 동네 시설 정보 한 번에 듣기 (누르세요)", key="tts_all_shelter", use_container_width=True, type="primary"):
            if filtered.empty:
                st.warning("해당 조건의 시설이 없습니다.")
            else:
                intro = f"노랑나랑에서 안내해드립니다. {selected_region} {selected_category if selected_category != '전체' else '전체 시설'} 안내입니다. 총 {len(filtered)}곳이 있습니다. "
                parts = [intro]
                for idx, row in enumerate(filtered.itertuples()):
                    parts.append(f" {idx+1}번, {row.시설명}은 {row.주소}에 위치해 있습니다.")
                    if idx >= 29:
                        parts.append(" 그 외 시설은 생략합니다.")
                        break
                st.audio(speak_text("".join(parts)), format="audio/mp3", autoplay=True)

    with col2:
        # 지도 중심점 이동 세션 보존 로직 (결측치 방어)
        if selected_region == "전체":
            # 전체일 경우 안성시청 근방 중심 좌표
            st.session_state.map_center = [37.0080, 127.2797]
            st.session_state.map_zoom = 11
            is_all = True
        else:
            # 특정 동네일 경우 해당 동네의 시설 평균 좌표로 부드럽게 이동
            if not filtered.empty:
                st.session_state.map_center = [round(float(filtered["위도"].mean()), 4), round(float(filtered["경도"].mean()), 4)]
            # 데이터가 비어있으면 이전 중심점(map_center) 유지
            st.session_state.map_zoom = 13
            is_all = False
            
        c_lat, c_lng = st.session_state.map_center[0], st.session_state.map_center[1]
        z = st.session_state.map_zoom
            
        # 지도 생성 및 표시
        m = create_shelter_map(filtered, c_lat, c_lng, z, theme["marker_color"], theme["accent"], is_all)
        st_folium(m, width=700, height=500, returned_objects=[])

elif selected_page == PAGES[1]:
    job_df = load_job_data(GG_API_KEY)
    st.markdown('<div class="big-title">💼 노랑나랑: 시니어 일자리 찾기</div>', unsafe_allow_html=True)
    st.markdown('<div class="big-subtitle">안성시 내 노인일자리지원기관 위치 및 상세 정보 안내</div>', unsafe_allow_html=True)

    col1, col2 = st.columns([1, 2], gap="large")
    with col1:
        st.markdown(f'<div class="stat-card"><div class="num">{len(job_df)}</div><div class="desc">일자리 기관 수</div></div>', unsafe_allow_html=True)
        st.write("")
        
        # ── 어르신 전용 원터치 음성  ──
        st.markdown(
            f"""
            <div style="background: {theme["bg"]}; border: 5px solid {theme["badge_bg"]}; border-radius: 24px; padding: 20px; margin-top: 10px; box-shadow: 0 8px 20px rgba(0,0,0,0.15);">
                <h2 style="margin: 0; color: {theme["accent"]}; font-weight: 900; font-size: 2.0rem; text-align: center; word-break: keep-all;">🎙️ 원터치 음성 안내</h2>
            </div>
            """, unsafe_allow_html=True
        )
        
        st.write("")
        if st.button("▶️ 안성시 전체 일자리 정보 한 번에 듣기 (누르세요)", key="tts_all_job", use_container_width=True, type="primary"):
            if job_df.empty:
                st.warning("일자리 정보가 없습니다.")
            else:
                intro = f"노랑나랑에서 안내해드립니다. 안성시 시니어 일자리 기관은 총 {len(job_df)}곳이 있습니다. "
                parts = [intro]
                for idx, row in enumerate(job_df.itertuples()):
                    ts = str(row.전화번호).replace("-", ", ") if row.전화번호 else "정보 없음"
                    parts.append(f" {idx+1}번, {row.기관명}은 {row.주소}에 위치해 있으며, 문의 전화번호는 {ts} 입니다.")
                    if idx >= 29:
                        parts.append(" 그 외 기관은 생략합니다.")
                        break
                st.audio(speak_text("".join(parts)), format="audio/mp3", autoplay=True)

    with col2:
        if not job_df.empty:
            c_lat, c_lng = float(job_df["위도"].mean()), float(job_df["경도"].mean())
        else:
            c_lat, c_lng = 37.0080, 127.2797
        
        m = create_job_map(job_df, c_lat, c_lng)
        st_folium(m, width=700, height=500, returned_objects=[])

elif selected_page == PAGES[2]:
    st.markdown('<div class="digital-header">📺 노랑나랑 디지털 배움터</div>', unsafe_allow_html=True)
    tabs = st.tabs(list(DIGITAL_COURSES.keys()))
    for tab, (category, videos) in zip(tabs, DIGITAL_COURSES.items()):
        with tab:
            for idx, video in enumerate(videos, 1):
                st.markdown(f'<h4>📹 {idx}강. {video["title"]}</h4>', unsafe_allow_html=True)
                st.video(video["url"])
    st.divider()
    def _go_home():
        st.session_state.nav_radio = PAGES[0]

    _, btn_col, _ = st.columns([1, 2, 1])
    with btn_col:
        st.button("🏠 처음 화면(지도)으로 돌아가기", use_container_width=True, type="primary", on_click=_go_home)

st.divider()
st.markdown('<div style="text-align:center;color:#999;font-size:0.85rem;">본 대시보드는 안성시 공공데이터 기반 프로토타입입니다.</div>', unsafe_allow_html=True)
