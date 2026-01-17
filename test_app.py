import unittest
import requests
import time

class TestWeatherDashboard(unittest.TestCase):
    BASE_URL = "http://127.0.0.1:5000"

    def test_index_page(self):
        """Test if the index page is accessible."""
        response = requests.get(self.BASE_URL)
        self.assertEqual(response.status_code, 200)
        self.assertIn("台灣各縣市氣溫預報", response.text)

    def test_city_selection(self):
        """Test if selecting a city works."""
        params = {"city": "Taichung", "days": 3}
        response = requests.get(self.BASE_URL, params=params)
        self.assertEqual(response.status_code, 200)
        self.assertIn('value="Taichung" selected', response.text)
        self.assertIn('value="3"', response.text)

    def test_invalid_days_limit(self):
        """Test if days are limited between 1 and 7."""
        # Test upper limit
        params = {"city": "Taipei", "days": 10}
        response = requests.get(self.BASE_URL, params=params)
        self.assertIn('value="7"', response.text)
        
        # Test lower limit
        params = {"city": "Taipei", "days": 0}
        response = requests.get(self.BASE_URL, params=params)
        self.assertIn('value="1"', response.text)

if __name__ == "__main__":
    print("Starting Automated Tests...")
    unittest.main()
