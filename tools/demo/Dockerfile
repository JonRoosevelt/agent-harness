FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates jq \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pexpect pyte
COPY pyproject.toml /src/pyproject.toml
COPY agent_harness /src/agent_harness
RUN pip install --no-cache-dir '/src[tui]'
COPY tools/demo/drive.py tools/demo/render.py /demo/
RUN useradd --create-home --shell /bin/bash user \
    && install -d -o user -g user /home/user/code /home/user/bots/my-bot /out
USER user
ENV HOME=/home/user TERM=xterm-256color
ENTRYPOINT ["python", "/demo/drive.py", "/out"]
