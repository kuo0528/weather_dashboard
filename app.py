from flask import Flask, render_template, redirect, url_for, request
import os
from datetime import datetime
import weather_fetcher

app = Flask(__name__)

# Taiwan City Coordinates Mapping
CITIES = {
    "Taipei": {"lat": 25.0330, "lon": 121.5654, "name_tw": "台北市"},
    "NewTaipei": {"lat": 25.0123, "lon": 121.4657, "name_tw": "新北市"},
    "Taoyuan": {"lat": 24.9936, "lon": 121.3010, "name_tw": "桃園市"},
    "Taichung": {"lat": 24.1477, "lon": 120.6736, "name_tw": "台中市"},
    "Tainan": {"lat": 22.9997, "lon": 120.2270, "name_tw": "台南市"},
    "Kaohsiung": {"lat": 22.6273, "lon": 120.3014, "name_tw": "高雄市"},
    "Keelung": {"lat": 25.1276, "lon": 121.7392, "name_tw": "基隆市"},
    "Hsinchu": {"lat": 24.8138, "lon": 120.9675, "name_tw": "新竹市"},
    "Chiayi": {"lat": 23.4791, "lon": 120.4497, "name_tw": "嘉義市"},
    "Hualien": {"lat": 23.9769, "lon": 121.6044, "name_tw": "花蓮縣"},
    "Taitung": {"lat": 22.7583, "lon": 121.1444, "name_tw": "台東縣"},
    "Yilan": {"lat": 24.7570, "lon": 121.7530, "name_tw": "宜蘭縣"}
}

# Ensure static folder exists
STATIC_FOLDER = "static"
if not os.path.exists(STATIC_FOLDER):
    os.makedirs(STATIC_FOLDER)

def perform_update(city_key, days):
    city_info = CITIES.get(city_key, CITIES["Taipei"])
    lat = city_info["lat"]
    lon = city_info["lon"]
    name_tw = city_info["name_tw"]
    
    df = weather_fetcher.fetch_weather_data(lat, lon, name_tw, days)
    if df is not None:
        plot_path = os.path.join(STATIC_FOLDER, "current_forecast.png")
        weather_fetcher.plot_temperature_trend(df, name_tw, filename=plot_path)
        return True
    return False

@app.route('/')
def index():
    city = request.args.get('city', 'Taipei')
    days = int(request.args.get('days', 5))
    
    # Limit days to 1-7
    days = max(1, min(7, days))
    
    # Perform update for the selected city and days
    perform_update(city, days)
    
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return render_template('index.html', 
                          cities=CITIES, 
                          selected_city=city, 
                          selected_days=days, 
                          datetime=now)

if __name__ == '__main__':
    app.run(debug=True, port=5000)
