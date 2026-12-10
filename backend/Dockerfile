FROM python:3.11-slim

# Code lives at /srv/backend so both `app.*` (runtime) and `backend.app.*`
# (alembic/env.py, seed.py) import paths resolve inside the container.
WORKDIR /srv/backend

COPY requirements.txt /srv/backend/requirements.txt
RUN pip install --no-cache-dir -r /srv/backend/requirements.txt

COPY . /srv/backend

ENV PYTHONPATH=/srv/backend:/srv \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
