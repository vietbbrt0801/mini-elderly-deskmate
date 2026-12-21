"""Weather from Open-Meteo (free, no key). Only a place name or coordinates leave the robot (ported from mini-care-robot)."""
import datetime as dt
import json
import urllib.parse
import urllib.request

from phrases import fold

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ALIASES = {"sai gon": "Ho Chi Minh City", "tp hcm": "Ho Chi Minh City", "tphcm": "Ho Chi Minh City",
           "ho chi minh": "Ho Chi Minh City", "thanh pho ho chi minh": "Ho Chi Minh City",
           "hcm": "Ho Chi Minh City", "ha noi": "Hà Nội", "hue": "Huế", "da nang": "Đà Nẵng"}
# The geocoder knows towns, not provinces: province -> capital
PROVINCES = {
    "ha giang": "Hà Giang", "cao bang": "Cao Bằng", "lao cai": "Lào Cai", "bac kan": "Bắc Kạn",
    "lang son": "Lạng Sơn", "tuyen quang": "Tuyên Quang", "yen bai": "Yên Bái", "thai nguyen": "Thái Nguyên",
    "phu tho": "Việt Trì", "bac giang": "Bắc Giang", "quang ninh": "Hạ Long", "lai chau": "Lai Châu",
    "dien bien": "Điện Biên Phủ", "son la": "Sơn La", "hoa binh": "Hòa Bình", "vinh phuc": "Vĩnh Yên",
    "bac ninh": "Bắc Ninh", "hai duong": "Hải Dương", "hung yen": "Hưng Yên", "thai binh": "Thái Bình",
    "ha nam": "Phủ Lý", "nam dinh": "Nam Định", "ninh binh": "Ninh Bình", "thanh hoa": "Thanh Hóa",
    "nghe an": "Vinh", "ha tinh": "Hà Tĩnh", "quang binh": "Đồng Hới", "quang tri": "Đông Hà",
    "thua thien hue": "Huế", "quang nam": "Tam Kỳ", "quang ngai": "Quảng Ngãi", "binh dinh": "Quy Nhơn",
    "phu yen": "Tuy Hòa", "khanh hoa": "Nha Trang", "ninh thuan": "Phan Rang-Tháp Chàm",
    "binh thuan": "Phan Thiết", "kon tum": "Kon Tum", "gia lai": "Pleiku", "dak lak": "Buôn Ma Thuột",
    "dac lac": "Buôn Ma Thuột", "daklak": "Buôn Ma Thuột", "dak nong": "Gia Nghĩa", "lam dong": "Đà Lạt",
    "binh phuoc": "Đồng Xoài", "tay ninh": "Tây Ninh", "binh duong": "Thủ Dầu Một", "dong nai": "Biên Hòa",
    "ba ria vung tau": "Vũng Tàu", "ba ria": "Bà Rịa", "long an": "Tân An", "tien giang": "Mỹ Tho",
    "ben tre": "Bến Tre", "tra vinh": "Trà Vinh", "vinh long": "Vĩnh Long", "dong thap": "Cao Lãnh",
    "an giang": "Long Xuyên", "kien giang": "Rạch Giá", "can tho": "Cần Thơ", "hau giang": "Vị Thanh",
    "soc trang": "Sóc Trăng", "bac lieu": "Bạc Liêu", "ca mau": "Cà Mau", "hai phong": "Hải Phòng",
}
_RANK = {"PPLC": 0, "PPLA": 1, "PPLA2": 2}  # capital, provincial capital, district capital
WMO = {0: "trời quang, nắng", 1: "ít mây", 2: "có mây", 3: "nhiều mây, âm u", 45: "có sương mù", 48: "sương mù",
       51: "mưa phùn nhẹ", 53: "mưa phùn", 55: "mưa phùn dày", 56: "mưa phùn lạnh", 57: "mưa phùn lạnh",
       61: "mưa nhỏ", 63: "mưa vừa", 65: "mưa to", 66: "mưa lạnh", 67: "mưa lạnh to",
       71: "tuyết nhẹ", 73: "tuyết", 75: "tuyết dày", 77: "mưa tuyết", 80: "mưa rào nhẹ", 81: "mưa rào",
       82: "mưa rào rất to", 85: "mưa tuyết", 86: "mưa tuyết to", 95: "dông", 96: "dông kèm mưa đá",
       99: "dông mạnh kèm mưa đá"}
DAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
_geo_cache = {}


def _get(url, params, fetch=None):
    url = url + "?" + urllib.parse.urlencode(params)
    return json.loads((fetch or (lambda u: urllib.request.urlopen(u, timeout=8).read()))(url))


def geocode(place: str, fetch=None):
    key = fold(place)
    for prefix in ("thanh pho ", "tinh ", "tp "):
        key = key.removeprefix(prefix)
    if key in _geo_cache:
        return _geo_cache[key]
    name = ALIASES.get(key) or PROVINCES.get(key) or place.strip()
    for extra in ({"countryCode": "VN"}, {}):        # a Vietnamese place first, then anywhere ("con ở Sydney")
        results = _get(GEO_URL, {"name": name, "count": 10, "language": "vi", **extra}, fetch).get("results") or []
        if results:
            g = min(results, key=lambda x: (_RANK.get(x.get("feature_code"), 3), -(x.get("population") or 0)))
            _geo_cache[key] = g
            return g
    return None


def known_place(place: str) -> bool:
    key = fold(place)
    for prefix in ("thanh pho ", "tinh ", "tp "):
        key = key.removeprefix(prefix)
    return key in ALIASES or key in PROVINCES


def _advice(tmax, tmin, rain, uv):
    tips = []
    if tmax is not None and tmax >= 35:
        tips.append("nắng nóng: uống đủ nước, tránh ra ngoài buổi trưa")
    if tmin is not None and tmin <= 15:
        tips.append("trời lạnh: giữ ấm cổ, ngực, chân; cẩn thận huyết áp")
    if rain is not None and rain >= 60:
        tips.append("khả năng mưa cao: mang ô, cẩn thận trơn ngã")
    if uv is not None and uv >= 8:
        tips.append("tia UV rất cao: đội mũ, che nắng")
    return tips


def get_weather(place: str, when: str = "today", default_place: str = "", fetch=None) -> dict:
    """when: now | today | tomorrow | week. With no place the saved default is used; with neither, the person is asked."""
    place = (place or "").strip() or default_place
    if not place:
        return {"error": "chưa biết bác ở đâu: hỏi bác tên tỉnh hoặc thành phố. Nghe gần giống tên tỉnh nào thì hỏi lại bằng tên đó, ví dụ: Bác ở Nghệ An phải không ạ?"}
    g = geocode(place, fetch)
    if not g:
        return {"error": f"không tìm thấy địa danh '{place}'"}
    data = _get(FORECAST_URL, {
        "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 7,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,uv_index_max"}, fetch)
    if "daily" not in data:
        return {"error": data.get("reason", "không lấy được dự báo")}
    parts = [g.get("name"), g.get("admin1") if g.get("admin1") != g.get("name") else None,
             g.get("country") if g.get("country_code") != "VN" else None]
    d = data["daily"]

    def day(i):
        date = dt.date.fromisoformat(d["time"][i])
        return {"ngay": f"{DAYS[date.weekday()]} {date.day}/{date.month}", "troi": WMO.get(d["weather_code"][i], "?"),
                "nhiet_do": f"{round(d['temperature_2m_min'][i])} đến {round(d['temperature_2m_max'][i])} độ C",
                "kha_nang_mua": f"{d['precipitation_probability_max'][i]}%", "uv": d["uv_index_max"][i],
                "luu_y": _advice(d["temperature_2m_max"][i], d["temperature_2m_min"][i],
                                 d["precipitation_probability_max"][i], d["uv_index_max"][i])}

    out = {"noi": ", ".join(p for p in parts if p)}
    if when in ("now", "today"):
        c = data.get("current") or {}
        out["bay_gio"] = {"troi": WMO.get(c.get("weather_code"), "?"), "nhiet_do": f"{round(c['temperature_2m'])} độ C",
                          "cam_giac": f"{round(c['apparent_temperature'])} độ C",
                          "do_am": f"{c['relative_humidity_2m']}%", "gio": f"{round(c['wind_speed_10m'])} km/h"}
    if when == "today":
        out["hom_nay"] = day(0)
    elif when == "tomorrow":
        out["ngay_mai"] = day(1)
    elif when == "week":
        out["7_ngay"] = [day(i) for i in range(len(d["time"]))]
    return out
