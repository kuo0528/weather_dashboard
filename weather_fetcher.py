import requests
import pandas as pd
import matplotlib
matplotlib.use('Agg') # Set non-interactive backend
import matplotlib.pyplot as plt
import os
from datetime import datetime

# Set font for Chinese character support (Windows: Microsoft JhengHei)
plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei']
plt.rcParams['axes.unicode_minus'] = False # Fix minus sign display issue

def fetch_weather_data(lat, lon, city_name, days=5):
    """Fetches weather forecast for a specific location using Open-Meteo API."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": "Asia/Taipei",
        "forecast_days": days
    }
    
    print(f"Fetching {days}-day forecast for {city_name}...")
    response = requests.get(url, params=params)
    
    if response.status_code == 200:
        data = response.json()
        daily = data['daily']
        
        df = pd.DataFrame({
            'Date': daily['time'],
            'Max Temp': daily['temperature_2m_max'],
            'Min Temp': daily['temperature_2m_min']
        })
        return df
    else:
        print(f"Error: Unable to fetch data for {city_name}. Status code: {response.status_code}")
        return None

def save_to_csv(df, city_name, filename=None):
    """Saves the weather data to a CSV file."""
    if filename is None:
        filename = f"{city_name.lower().replace(' ', '_')}_forecast.csv"
    df.to_csv(filename, index=False, encoding='utf-8-sig')
    print(f"Data saved to {filename}")

def plot_temperature_trend(df, city_name, filename="temperature_trend.png"):
    """Generates a temperature trend line chart."""
    plt.figure(figsize=(10, 6))
    
    plt.plot(df['Date'], df['Max Temp'], marker='o', label='Max Temp', color='#FF5733', linewidth=2)
    plt.plot(df['Date'], df['Min Temp'], marker='s', label='Min Temp', color='#33B5E5', linewidth=2)
    
    # Adding titles and labels
    plt.title(f'{city_name} {len(df)}-Day Temperature Forecast Trend', fontsize=16, pad=20)
    plt.xlabel('Date', fontsize=12)
    plt.ylabel('Temperature (°C)', fontsize=12)
    plt.grid(True, linestyle='--', alpha=0.7)
    plt.legend()
    
    # Annotate values
    for i, txt in enumerate(df['Max Temp']):
        plt.annotate(f"{txt}°C", (df['Date'][i], df['Max Temp'][i]), textcoords="offset points", xytext=(0,10), ha='center')
    for i, txt in enumerate(df['Min Temp']):
        plt.annotate(f"{txt}°C", (df['Date'][i], df['Min Temp'][i]), textcoords="offset points", xytext=(0,-15), ha='center')

    plt.tight_layout()
    plt.savefig(filename)
    plt.close() # Close to free memory and avoid overlap in Flask
    print(f"Plot saved as {filename}")

if __name__ == "__main__":
    # Default behavior if run directly
    df = fetch_weather_data(25.033, 121.5654, "Taipei", 5)
    if df is not None:
        save_to_csv(df, "Taipei")
        plot_temperature_trend(df, "Taipei")
