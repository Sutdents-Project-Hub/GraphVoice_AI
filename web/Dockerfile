# GraphVoice_AI 前端容器：Next.js production build。
FROM node:24-slim AS build
ENV PNPM_HOME=/pnpm PATH=/pnpm:$PATH NEXT_TELEMETRY_DISABLED=1
RUN corepack enable
WORKDIR /srv/web
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# 瀏覽器在主機上直接連線後端，因此使用主機 loopback 網址；建置時寫入前端。
ARG NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8100
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL GRAPHVOICE_LOCAL_DEV=1
RUN pnpm build && pnpm prune --prod

FROM node:24-slim
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 GRAPHVOICE_LOCAL_DEV=1
WORKDIR /srv/web
COPY --from=build --chown=node:node /srv/web/package.json ./
COPY --from=build --chown=node:node /srv/web/node_modules ./node_modules
COPY --from=build --chown=node:node /srv/web/.next ./.next
COPY --from=build --chown=node:node /srv/web/public ./public
COPY --from=build --chown=node:node /srv/web/next.config.ts ./
USER node
EXPOSE 3215
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD node -e "fetch('http://127.0.0.1:3215').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node_modules/.bin/next", "start", "--hostname", "0.0.0.0", "--port", "3215"]
