FROM python:3.11-slim

WORKDIR /app

# Install system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gcc g++ \
    && rm -rf /var/lib/apt/lists/*

# Copy backend
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Copy frontend
COPY ../frontend /app/frontend

# Create directories
RUN mkdir -p data models logs

# Train model on build
RUN python3 train_model.py --n-samples 5000 || echo "Training skipped (deps not fully available)"

EXPOSE 5000

CMD ["gunicorn", "--worker-class", "eventlet", "-w", "1", \
     "--bind", "0.0.0.0:5000", "--timeout", "120", "app:app"]
