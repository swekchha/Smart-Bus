# 🚌 SmartBus — School Bus Routing & Attendance System

A full-stack web application that automates school bus routing using real-time attendance data and a greedy nearest-neighbor algorithm.

## Features

- **Authentication** — Role-based login (admin / driver)
- **Student Management** — Add, edit, delete students with address geocoding
- **Daily Attendance** — One-click attendance with mark-all shortcuts
- **Smart Bus Routing** — Greedy nearest-neighbor algorithm optimizes pickup order
- **Interactive Map** — Real-time Leaflet.js map with route visualization
- **Attendance History** — Full historical records with CSV export
- **Coordinate Cache** — SQLite-backed geocoding cache eliminates redundant API calls
- **User Management** — Admins can create and manage driver accounts

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python / Flask |
| Database | SQLite |
| Geocoding | Geopy / Nominatim |
| Maps | Leaflet.js + OpenStreetMap |
| Frontend | Vanilla JS, custom CSS |
| Deployment | Gunicorn / Render |

## Algorithm

Bus stop order is determined using a **greedy nearest-neighbor heuristic** (a common TSP approximation):

1. Start at school
2. Find the closest unvisited student by geodesic distance
3. Move there, repeat until all students are visited

This runs in O(n²) and produces near-optimal routes for typical class sizes.

## Setup

```bash
git clone https://github.com/yourusername/smart-bus
cd smart-bus
pip install -r requirements.txt
python app.py
```

Visit `http://localhost:5000` — default login: `admin / admin123`

## Deploy to Render (free)

1. Push to GitHub
2. Create new **Web Service** on [render.com](https://render.com)
3. Set build command: `pip install -r requirements.txt`
4. Set start command: `gunicorn app:app`
5. Add environment variable: `SECRET_KEY=your-random-secret`

## Project Structure

```
smart-bus/
├── app.py              # Flask routes and application logic
├── bus_logic.py        # Routing algorithm, geocoding, stop assignment
├── requirements.txt
├── Procfile            # Gunicorn deployment
├── smart_bus.db        # SQLite database (auto-created)
├── static/
│   ├── css/main.css
│   └── js/main.js
└── templates/
    ├── base.html
    ├── login.html
    ├── dashboard.html
    ├── students.html
    ├── attendance.html
    ├── attendance_history.html
    ├── map.html
    └── users.html
```

## Screenshots
<img width="975" height="520" alt="image" src="https://github.com/user-attachments/assets/552876c4-4ea6-4f1c-ad0f-c90d1f634f80" />

<img width="975" height="601" alt="image" src="https://github.com/user-attachments/assets/1fc5288d-cfbb-41ed-98f5-b4a248a367a6" />

<img width="975" height="548" alt="image" src="https://github.com/user-attachments/assets/14ac17bc-d684-48f1-9b96-3abf11f3769f" />

<img width="975" height="529" alt="image" src="https://github.com/user-attachments/assets/95426e5d-1b9a-4edb-bf7d-321dd7bb3273" />

<img width="975" height="644" alt="image" src="https://github.com/user-attachments/assets/376be54d-4640-45f6-9b72-90f1df7f144f" />

<img width="975" height="636" alt="image" src="https://github.com/user-attachments/assets/ee013167-f671-4481-8162-4be8162144eb" />










## Future Improvements

- Password hashing (bcrypt)
- Push notifications to parents
- Multiple bus support
- Historical route comparison
- Google Maps integration
