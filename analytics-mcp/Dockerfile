FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 analyst
COPY analytics.py advanced.py accuracy.py purchases.py server.py report.py test_analytics.py test_advanced.py test_accuracy.py test_purchases.py purchase_gateway.py test_purchase_gateway.py test_mcp_tools.py ./
USER 10001
CMD ["python", "server.py"]
