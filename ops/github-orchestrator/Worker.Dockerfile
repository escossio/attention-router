FROM node:22-bookworm-slim
RUN npm install --global --omit=dev @openai/codex@0.172.0 \
    && npm cache clean --force \
    && groupadd --gid 10001 worker \
    && useradd --uid 10001 --gid 10001 --no-create-home worker
USER 10001:10001
ENV HOME=/tmp CODEX_HOME=/codex
WORKDIR /work
