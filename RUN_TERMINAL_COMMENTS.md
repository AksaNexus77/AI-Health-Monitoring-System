# Terminal runthrough (copy/paste)

This repo has a Flask backend (with Socket.IO), a browser dashboard (index.html + app.js), and an optional ML training script.

---

## 1) Windows: run backend (Python)

### A. Install deps
```bat
pip install -r requirements.txt
```

### B. Start the server
```bat
python app.py
```

Expected result:
- Backend starts on **http://localhost:5000**
- It also serves the frontend at **http://localhost:5000/**

Optional: in another terminal, test health:
```bat
curl http://localhost:5000/api/health
```

---

## 2) Train the ML model from terminal (optional)

### A. Synthetic training only
```bat
python train_model.py
```

### B. Train + evaluate (cross-validation)
```bat
python train_model.py --eval
```

### C. Train using labelled CSV
```bat
python train_model.py --data data.csv --eval
```

---

## 3) Docker: build and run

> If `docker-compose.yml` exists at the repo root, run these from this folder.

### A. Build
```bat
docker build -t ai-hms .
```

### B. Run via docker compose
```bat
docker-compose up --build
```

Expected result:
- Backend available at **http://localhost:5000**

### C. Stop
```bat
docker-compose down
```

---

## Notes / troubleshooting (quick)
- If the browser says it’s in **demo mode**, the backend/WebSocket isn’t reachable (server not running, wrong port, firewall, etc.).
- For hardware on Raspberry Pi: set `HARDWARE_MODE=hardware` (otherwise `simulation` is used by default).

