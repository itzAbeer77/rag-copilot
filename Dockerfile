# Dockerfile
#
# Builds the image docker-compose.yml runs. Installs Python deps, copies
# the project, and exposes the Streamlit port. The actual doc corpus and
# code are copied in (not mounted as a volume), so rebuilding the image
# picks up any code changes — only the index and eval reports use volumes
# (see docker-compose.yml), since those are generated data, not source.

FROM python:3.11-slim

WORKDIR /app

# Install dependencies first (separate layer) so Docker can cache this
# step and skip re-installing everything just because a .py file changed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8501

CMD ["streamlit", "run", "dashboard.py", "--server.address=0.0.0.0"]