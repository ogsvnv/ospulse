FROM python:3.12-slim
ARG OSPULSE_VERSION=26.12.11.3
ENV OSPULSE_VERSION=${OSPULSE_VERSION}
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["sh","-c","python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application -b 0.0.0.0:8000"]
