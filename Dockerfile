FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY frontend ./frontend
COPY run.py .
ENV PORT=8000 BMP_DB=/tmp/bookmypackers.db
EXPOSE 8000
CMD ["python", "run.py"]
