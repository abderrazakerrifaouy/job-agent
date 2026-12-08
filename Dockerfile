FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py job_agent.py storage.py cv_ai.py cv_pdf.py ./
COPY templates/ templates/
COPY static/ static/
CMD ["python", "app.py", "--host", "0.0.0.0"]
