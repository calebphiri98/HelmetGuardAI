FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 YOLO_OFFLINE=true YOLO_AUTOINSTALL=false
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-web.txt requirements-full.txt ./
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu && pip install --no-cache-dir -r requirements-full.txt
COPY . .
RUN useradd -m -u 10001 helmetguard && mkdir -p /app/data /app/models && chown -R helmetguard:helmetguard /app
USER helmetguard
EXPOSE 10000
CMD ["python", "cloud_start.py"]
