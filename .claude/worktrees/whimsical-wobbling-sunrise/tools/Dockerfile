FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    nmap \
    dirb \
    curl \
    git \
    perl \
    libnet-ssleay-perl \
    libwhisker2-perl \
    && rm -rf /var/lib/apt/lists/*

# nikto dropped from Debian trixie repos — install from upstream
RUN git clone --depth 1 https://github.com/sullo/nikto /opt/nikto && \
    printf '#!/bin/sh\nexec perl /opt/nikto/program/nikto.pl "$@"\n' > /usr/local/bin/nikto && \
    chmod +x /usr/local/bin/nikto

# ffuf — web fuzzer (no apt package in standard Debian)
RUN curl -L https://github.com/ffuf/ffuf/releases/download/v2.1.0/ffuf_2.1.0_linux_amd64.tar.gz \
    | tar xz -C /usr/local/bin ffuf

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

EXPOSE 9876
CMD ["uvicorn", "server:starlette_app", "--host", "0.0.0.0", "--port", "9876"]
